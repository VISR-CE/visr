"""build(): the one place a test compiles and links a probe.

Every probe a test builds goes through `build`, so the compiler, the warnings, `-lm` and Phase 1's Linux checks are
the same everywhere (tools/test_probe_conventions.py keeps new tests on it). The defaults:

- the compiler is `clang` (`$CC` overrides it), or `xcrun clang` with `apple=True`;
- `-std=gnu11 -Wall -Werror`, with `-Wextra` only on request: the Linux runner's clang is older than the Macs', so a
  larger default warning set would fail on one and pass on the other;
- `-lm` after the sources, always;
- on a Mac, a build that is not an Apple build runs through `tools/probekit/strict/clang`, which refuses what
  links here and not on Linux (glibc's strict ISO macros, headers Ubuntu lacks, libm without `-lm`).

`options` adds the caller's other compiler options (`-O2`, `-g`, `-iquote DIR`, `-framework Foundation`, `-fobjc-arc`,
`-pthread`, `-L DIR`) after the defaults and the structured ones, so the defaults still apply; it takes only the
shapes `OPTION_SHAPES` and `OPTIONS_WITH_VALUES` name. `available()` says whether there is a compiler to skip on, `has_package(name)` whether pkg-config knows a package, and `package(name)` turns its flags into `includes`, `defines`, `libs` and `options`. `game_unit=True` compiles a probe of the game's own code the way tools/linux_build.py does (gnu89, `__STRICT_ANSI__`). `flags` replaces every default with the caller's own options, in the caller's order: the command is the compiler,
`flags`, the sources and `-o OUTPUT`. tools/ios_test.py's probes use it, so moving them onto `build` changed no
option; they can move to the structured parameters one at a time.

`host_stubs=True` links the shared weak host stubs (tools/host_stubs.py) built for the probe's `-D` and `-std=`
options, so a probe never keeps its own copy of a host function only because production code started calling it.
`port_stubs=True` links the port's seams (`port/ios/tests/port_stubs.c`: `port_config.h`'s functions and
`platform_log`), compiled as plain C with the probe's own compiler, so it works on Linux too; `host_stubs=True`
links them as well. A probe's own definition of a seam wins; one that returns state the probe sets up carries
`/* fake: <why> */` (tools/test_probe_conventions.py, rule 2).
"""
from __future__ import annotations

import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import game_flags  # noqa: E402

STRICT_CLANG = ROOT / "tools/probekit/strict/clang"
OUTPUT_LINES = 40


class BuildError(RuntimeError):
    """A probe that did not build. Its text gives the probe's path, the command and the compiler's first lines;
    `command` and `output` (all of the compiler's output) are for tests that check why: match on `output`, never on
    the text, which also holds the command and its options."""

    def __init__(self, message: str, command: list[str], output: str):
        super().__init__(message)
        self.command, self.output = command, output


# What `build(product=...)` makes: whether it takes an output path, libraries and stubs, and the option that selects it
PRODUCTS = {
    "program": {"output": True, "libraries": True, "option": []},
    "object": {"output": True, "libraries": False, "option": ["-c"]},
    "syntax": {"output": False, "libraries": False, "option": ["-fsyntax-only"]},
    "shared": {"output": True, "libraries": True, "option": ["-shared", "-fPIC"]},
    "assembly": {"output": True, "libraries": False, "option": ["-S"]},
    "preprocess": {"output": True, "libraries": False, "option": ["-E"]},
}
# what a product or its output already says, so `flags=` may not say it again (-fPIC is an ordinary flag too)
PRODUCT_OPTIONS = {option for made in PRODUCTS.values() for option in made["option"] if option != "-fPIC"} | {"-o"}


def stub_flags(options) -> list[str]:
    """The options the shared host stub object has to match: the probe's -D and -std= options, sorted."""
    return sorted(option for option in map(str, options) if option.startswith("-D") or option.startswith("-std="))


def choose_compiler(apple: bool, cxx: bool = False, target: str | None = None, sdk: str | None = None) -> list[str]:
    """The compiler `build` runs: xcrun's clang (or clang++, for `sdk` when given) for apple=True; else `$CXX` or
    clang++ for C++, `$CC` or clang for another target, and for the host `$CC`, else the Linux strict wrapper on a
    Mac, else clang."""
    if apple:
        return ["xcrun", *(["--sdk", sdk] if sdk else []), "clang++" if cxx else "clang"]
    if cxx:
        return [os.environ.get("CXX") or ("clang++" if shutil.which("clang++") else "c++")]
    if os.environ.get("CC"):
        return [os.environ["CC"]]
    if not target and platform.system() == "Darwin" and os.environ.get("HALO_LINUX_STRICT") != "0":
        return [str(STRICT_CLANG)]
    return ["clang"]



def llvm_compiler() -> list[str]:
    """The Homebrew LLVM clang (tools/host_toolchain.py) as a `compiler=` argv: the guest builds' compiler, which
    targets arm64_32 and bare aarch64 where Apple's clang does not."""
    if str(ROOT / "tools") not in sys.path:
        sys.path.insert(0, str(ROOT / "tools"))
    import host_toolchain
    return [host_toolchain.llvm_tool("clang")]


# What `options` may hold: optimization, debug information, code generation and feature switches (`-f...`), threads,
# and the search paths, rpaths and frameworks no structured parameter covers, each with its value. Everything else either has a
# parameter (`-std=`, `-D`, `-I`, `-l`, `-x`, `-m32`, `-Wno-` as `relaxed`) or would undo a default or not link a probe.
OPTION_SHAPES = re.compile(r"-O[0-3sz]?|-g\w*|-pthread|-L\S+|-Wl,-rpath,\S+|-Wl,-dead_strip|-f(?!syntax-only$)[a-z][\w=,+.-]*")
OPTIONS_WITH_VALUES = {"-iquote", "-idirafter", "-include", "-framework", "-iframework"}


def refused_options(options) -> list[str]:
    """The entries of `options` that `build` does not take there."""
    options, refused, index = [str(option) for option in options], [], 0
    while index < len(options):
        option = options[index]
        if option in OPTIONS_WITH_VALUES and index + 1 < len(options):
            index += 2
            continue
        if not OPTION_SHAPES.fullmatch(option):
            refused.append(option)
        index += 1
    return refused


def has_package(name: str) -> bool:
    """Whether pkg-config is here and knows `name`, for a skip before `package`."""
    return shutil.which("pkg-config") is not None and subprocess.run(["pkg-config", "--exists", name]).returncode == 0


def package(name: str, link: bool = True) -> dict[str, list[str]]:
    """pkg-config's flags for `name` as `build` parameters: `includes`, `defines`, `libs` and `options`.

    Callers spread each list into their own (`includes=[..., *sdl["includes"]]`). A flag that fits none of them is
    refused rather than dropped, so a package whose flags `build` cannot express fails here."""
    import shlex
    query = ["pkg-config", "--cflags", *(["--libs"] if link else []), name]
    flags = shlex.split(subprocess.check_output(query, text=True))
    found: dict[str, list[str]] = {"includes": [], "defines": [], "libs": [], "options": []}
    for flag in flags:
        for prefix, key in (("-I", "includes"), ("-D", "defines"), ("-l", "libs")):
            if flag.startswith(prefix) and len(flag) > 2:
                found[key].append(flag[2:])
                break
        else:
            found["options"].append(flag)
    refused = refused_options(found["options"])
    if refused:
        raise ValueError(f"{' '.join(query)}: build() cannot take {' '.join(refused)}")
    return found


def available(apple: bool = False, cxx: bool = False) -> bool:
    """Whether `build` has a compiler here: `$CC`, else clang (xcrun's for apple=True; `$CXX` or clang++ for cxx)."""
    if apple:
        return platform.system() == "Darwin" and shutil.which("xcrun") is not None
    if cxx:
        return shutil.which((os.environ.get("CXX") or "clang++").split()[0]) is not None or shutil.which("c++") is not None
    if os.environ.get("CC"):
        return shutil.which(os.environ["CC"].split()[0]) is not None
    return shutil.which("clang") is not None


# How tools/linux_build.py compiles the game's own units (tools/game_flags.py): gnu89 with glibc limited to ISO C. glibc
# then hides the C99 functions (`fabsf`, `hypotf`, `vsnprintf`, ...), and the game calls them implicitly declared, as
# clang's library builtins; `game_unit=True` compiles a probe the same way, warning on everything else.
GAME_UNIT_STD = game_flags.GAME_STANDARD[0].removeprefix("-std=")
GAME_UNIT_DEFINES = game_flags.GAME_ISO_DEFINES
GAME_UNIT_RELAXED = (game_flags.UNDECLARED_CALL,)


PLAYER_TEXT = ROOT / "port/linux/src/player_text.c"
PLAYER_TEXT_HEADER = "halo_player_text.h"
# The marks a log line puts around a player's own text. Any file may start marking a value, so a probe that cuts
# functions out of it, or puts its own header in the place of errors.h or platform.h, gets the macros from here.
# The header holds macros only.
LOG_PRIVATE_HEADER = ROOT / "port/runtime/include/host_log_private.h"
COMPILED_SUFFIXES = (".c", ".m", ".cpp", ".cc", ".mm")
QUOTED_INCLUDE = re.compile(r'^[ \t]*#[ \t]*(?:include|import)[ \t]+"([^"]+)"', re.MULTILINE)


def include_folders(flags) -> list[str]:
    """The folders that a caller's own options name with `-I<folder>`."""
    return [str(flag)[2:] for flag in flags if str(flag).startswith("-I") and len(str(flag)) > 2]


def player_text_source(sources, includes=(), cwd=None) -> list[str]:
    """`[port/linux/src/player_text.c]` when one of `sources` reaches the player text header through quoted includes
    and none of them is that file: any host or guest file may start showing a catalog string, and the probes that
    build it must not each have to learn of it. An include is looked for beside its file, then in `includes`."""
    folders = [Path(cwd or ROOT, folder) for folder in includes]
    seen, waiting = set(), []
    for source in sources:
        path = Path(cwd or ROOT, source)
        if path.name == PLAYER_TEXT.name:
            return []
        waiting.append(path)
    while waiting:
        path = waiting.pop()
        if path.suffix not in (".c", ".m", ".h") or path in seen or not path.is_file():
            continue
        seen.add(path)
        for name in QUOTED_INCLUDE.findall(path.read_text(encoding="utf-8", errors="replace")):
            if name.rsplit("/", 1)[-1] == PLAYER_TEXT_HEADER:
                return [str(PLAYER_TEXT)]
            places = (Path(os.path.normpath(folder / name)) for folder in (path.parent, *folders))
            waiting += [place for place in places if place.is_file()][:1]
    return []


def command(sources, *, output=None, std=None, includes=(), defines=(), libs=(), language=None, extra_warnings=False,
            relaxed=(), warnings=(), sanitize=False, bits=64, apple=False, options=(), flags=None, game_unit=False,
            product="program", quiet=False, cxx=False, target=None, sdk=None, compiler=None) -> list[str]:
    """The compiler command `build` runs, without the host stub object. A linked product whose sources show catalog
    text gets `player_text.c` as well (player_text_source). `warnings` turns on `-W<name>` on top of the
    defaults, as `relaxed` turns them off; `quiet=True` builds frozen or vendored code with `-w` in place of
    `-Wall -Werror`. `product` is a "program" (linked, with `-lm`), an "object" (`-c`) or a "syntax" check
    (`-fsyntax-only`, no `output`) or a "shared" library (`-shared -fPIC`); see PRODUCTS. `cxx=True` compiles and
    links as C++ (clang++, else c++; `std` gnu++14 by default, gnu11 for C; it only picks the compiler, so `flags=`
    takes it too; build C units as objects first, since clang++ warns on a .c input); `target` builds for another target
    (`--target=`); `sdk` names the Apple SDK (`xcrun --sdk`), with apple=True only. `compiler` is an explicit compiler
    argv (the guest builds' LLVM clang) in place of the choice above, with no apple, sdk or cxx. `flags=` replaces every
    default except `product`, `sdk` and `compiler`, and emits `compiler, *flags, *product option, *sources, -o output`
    (no `-o` for a "syntax" check); a target goes inside `flags`. `flags` may not repeat the product's option or `-o`."""
    sources = [str(source) for source in sources]
    if not sources:
        raise ValueError("build() needs at least one source")
    if product not in PRODUCTS:
        raise ValueError(f"build(product=...) is one of {sorted(PRODUCTS)}, not {product!r}")
    made = PRODUCTS[product]
    if made["output"] != (output is not None):
        raise ValueError(f"build(product={product!r}) " + ("needs an output" if made["output"] else "takes no output"))
    if made["libraries"] and not cxx:
        sources += player_text_source(sources, [*includes, *include_folders(flags or ())])
    if libs and not made["libraries"]:
        raise ValueError(f"build(product={product!r}) links no libraries")
    if sdk and not apple:
        raise ValueError("build(sdk=...) names an Apple SDK; it needs apple=True")
    if isinstance(compiler, (str, os.PathLike)) or compiler is not None and not list(compiler):
        raise ValueError("build(compiler=[...]) is a compiler argv: a non-empty list, such as [path]")
    if compiler is not None and (apple or sdk or cxx):
        raise ValueError("build(compiler=[...]) is the whole compiler choice; it takes no apple, sdk or cxx")
    chosen = [str(part) for part in compiler] if compiler is not None else None
    if cxx and game_unit:
        raise ValueError("build(game_unit=True) compiles the game's C units; it takes no cxx=True")
    if quiet and (extra_warnings or warnings or relaxed or game_unit):
        raise ValueError("build(quiet=True) turns every warning off; it takes no warning parameters")
    refused = refused_options(options)
    if refused:
        raise ValueError(f"build(options=...) adds options to the defaults; these belong elsewhere: {refused}")
    if flags is not None:
        structured = (std, tuple(includes), tuple(defines), tuple(libs), language, extra_warnings, tuple(relaxed),
                      tuple(warnings), sanitize, bits, tuple(options), game_unit, quiet, target)
        if structured != (None, (), (), (), None, False, (), (), False, 64, (), False, False, None):
            raise ValueError("build(flags=...) replaces every default but product, sdk and compiler; pass the other "
                             "options (a target too) inside flags")
        flags = [str(flag) for flag in flags]
        repeated = sorted(PRODUCT_OPTIONS & set(flags))
        if repeated:
            raise ValueError(f"build(flags=...) may not hold what product= and output= say: {repeated}")
        written = ["-o", str(output)] if made["output"] else []
        return [*(chosen or choose_compiler(apple, cxx, None, sdk)), *flags, *made["option"], *sources, *written]
    if game_unit:
        if std not in (None, GAME_UNIT_STD):
            raise ValueError(f"build(game_unit=True) compiles as {GAME_UNIT_STD}, not {std}")
        std, defines, relaxed = GAME_UNIT_STD, [*GAME_UNIT_DEFINES, *defines], [*GAME_UNIT_RELAXED, *relaxed]
    std = std or ("gnu++14" if cxx else "gnu11")
    arguments = [*([f"--target={target}"] if target else []), f"-std={std}", *(["-w"] if quiet else ["-Wall", "-Werror"])]
    if extra_warnings:
        arguments.append("-Wextra")
    arguments += [f"-W{warning}" for warning in warnings]
    arguments += [f"-Wno-{warning}" for warning in relaxed]
    if bits == 32:
        arguments.append("-m32")
    elif bits != 64:
        raise ValueError(f"bits must be 32 or 64, not {bits}")
    if sanitize:
        arguments += ["-fsanitize=address,undefined", "-fno-sanitize-recover=undefined"]
    arguments += [f"-D{define}" for define in defines]
    arguments += [f"-I{include}" for include in includes]
    arguments += [str(option) for option in options]
    # no closing `-x none`: clang rejects one after the last input under -Werror; build() adds one before the stubs
    inputs = ["-x", language, *sources] if language else sources
    written = ["-o", str(output)] if made["output"] else []
    linked = [*(f"-l{lib}" for lib in libs), "-lm"] if made["libraries"] else []
    return [*(chosen or choose_compiler(apple, cxx, target, sdk)), *arguments, *made["option"], *inputs, *written, *linked]


def build(sources, *, output=None, host_stubs=False, port_stubs=False, stub_directory=None, cwd=None, **options) -> Path | None:
    """Build `sources` into `output` (a program by default; `product=` in `command`) and return its path, or None for
    a syntax check. `options` are `command`'s. A failed build raises
    BuildError. `cwd` is where relative sources and options are read from (the repository root by default);
    `stub_directory` holds the host stub objects (the output's folder by default). An Apple build (`apple=True`)
    on a machine without xcrun raises unittest.SkipTest, which skips the calling test."""
    try:
        return _build(sources, output, host_stubs, port_stubs, stub_directory, cwd, options)
    except FileNotFoundError as error:
        # An Apple build where there is no xcrun (the Linux runner): the test is skipped, as its own guard would
        # have done, so a test without one cannot fail there. Any other missing program is a broken environment.
        if options.get("apple") and error.filename == "xcrun":
            raise unittest.SkipTest("an Apple build (apple=True) needs xcrun, which is not here") from error
        raise


def _build(sources, output, host_stubs, port_stubs, stub_directory, cwd, options) -> Path | None:
    output = None if output is None else Path(output)
    arguments = command(sources, output=output, **options)
    if options.get("language") or any(str(source).endswith(COMPILED_SUFFIXES) for source in sources):
        arguments += ["-include", str(LOG_PRIVATE_HEADER)]
    product = options.get("product", "program")
    if (host_stubs or port_stubs) and product != "program":
        raise ValueError(f"build(product={product!r}): the stubs are linked into programs only")
    if host_stubs and not options.get("apple"):
        raise ValueError("host_stubs=True needs apple=True: the stubs are Objective-C (port/ios/tests/host_stubs.c)")
    if (host_stubs or port_stubs) and options.get("compiler") is not None:
        raise ValueError("build(compiler=[...]) links no stubs: they build with build()'s own compiler choice")
    if host_stubs and (options.get("target") or options.get("sdk")):
        raise ValueError("host_stubs=True builds a macOS object; it takes no target= or sdk= (keep the probe's own "
                         "copies, or use port_stubs=True)")
    if host_stubs or port_stubs:
        if str(ROOT / "tools") not in sys.path:
            sys.path.insert(0, str(ROOT / "tools"))
        import host_stubs as stubs
        flags = options.get("flags")
        # the stubs are C or Objective-C: a C++ probe's standard does not apply to them
        given = [option for option in (arguments if flags is None else flags)
                 if not (str(option).startswith("-std=") and "++" in str(option))]
        directory = Path(stub_directory or output.parent)
        objects = [stubs.stub_object(directory, stub_flags(given))] if host_stubs else []
        # the port stubs build for the probe's own target and SDK (port_stub_flags keeps its --target=)
        objects.append(stubs.port_stub_object(directory, choose_compiler(bool(options.get("apple")), False,
                                                                  options.get("target"), options.get("sdk")),
                                              stubs.port_stub_flags(given)))
        at = next(i for i in range(len(arguments) - 1) if arguments[i] == "-o" and arguments[i + 1] == str(output))
        arguments[at:at] = ["-x", "none", *map(str, objects)]   # with the inputs: libraries (-lm) come after them
    result = subprocess.run(arguments, cwd=cwd or ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace")
    if result.returncode != 0:
        shown = result.stdout.splitlines()
        more = f"\n... {len(shown) - OUTPUT_LINES} more lines" if len(shown) > OUTPUT_LINES else ""
        raise BuildError(f"probe {output or sources[0]} did not build (exit {result.returncode}): {' '.join(arguments)}\n"
                         + "\n".join(shown[:OUTPUT_LINES]) + more, arguments, result.stdout)
    if result.stdout:
        print(result.stdout, end="", flush=True)
    return output


def runner_build(runner: str, sources, *, echo=False, **options) -> list[str]:
    """A test runner's build (tools/ios_test.py, tools/macos_test.py): `build` with `options`, echoed first as
    `+ command` when `echo` (the command without the stub objects `build` adds), a failure printed whole and turned
    into SystemExit("<runner>: failed: <command>"). Returns the command, for the runner's ledger."""
    arguments = command(sources, **{key: value for key, value in options.items()
                                    if key not in ("host_stubs", "port_stubs", "stub_directory", "cwd")})
    if echo:
        print("+ " + shlex.join(arguments), flush=True)
    try:
        build(sources, **options)
    except BuildError as error:
        print(error.output, end="", flush=True)
        raise SystemExit(f"{runner}: failed: " + shlex.join(error.command))
    return arguments
