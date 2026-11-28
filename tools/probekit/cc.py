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
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STRICT_CLANG = ROOT / "tools/probekit/strict/clang"
OUTPUT_LINES = 40


class BuildError(RuntimeError):
    """A probe that did not build: the command, the first lines of the compiler's output and the probe's path."""


def stub_flags(options) -> list[str]:
    """The options the shared host stub object has to match: the probe's -D and -std= options, sorted."""
    return sorted(option for option in map(str, options) if option.startswith("-D") or option.startswith("-std="))


def compiler(apple: bool) -> list[str]:
    if apple:
        return ["xcrun", "clang"]
    if os.environ.get("CC"):
        return [os.environ["CC"]]
    if platform.system() == "Darwin" and os.environ.get("HALO_LINUX_STRICT") != "0":
        return [str(STRICT_CLANG)]
    return ["clang"]


# What `options` may hold: optimization, debug information, code generation and feature switches (`-f...`), threads,
# and the search paths, rpaths and frameworks no structured parameter covers, each with its value. Everything else either has a
# parameter (`-std=`, `-D`, `-I`, `-l`, `-x`, `-m32`, `-Wno-` as `relaxed`) or would undo a default or not link a probe.
OPTION_SHAPES = re.compile(r"-O[0-3sz]?|-g\w*|-pthread|-L\S+|-Wl,-rpath,\S+|-f(?!syntax-only$)[a-z][\w=,+.-]*")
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


def available(apple: bool = False) -> bool:
    """Whether `build` has a compiler here: `$CC`, else clang (xcrun's for apple=True)."""
    if apple:
        return platform.system() == "Darwin" and shutil.which("xcrun") is not None
    if os.environ.get("CC"):
        return shutil.which(os.environ["CC"].split()[0]) is not None
    return shutil.which("clang") is not None


# How tools/linux_build.py compiles the game's own units (`GAME_FLAGS`): gnu89 with glibc limited to ISO C. glibc
# then hides the C99 functions (`fabsf`, `hypotf`, `vsnprintf`, ...), and the game calls them implicitly declared, as
# clang's library builtins; `game_unit=True` compiles a probe the same way, warning on everything else.
GAME_UNIT_STD = "gnu89"
GAME_UNIT_DEFINES = ("__STRICT_ANSI__",)
GAME_UNIT_RELAXED = ("implicit-function-declaration",)


def command(sources, *, output=None, std="gnu11", includes=(), defines=(), libs=(), language=None, extra_warnings=False,
            relaxed=(), warnings=(), sanitize=False, bits=64, apple=False, options=(), flags=None, game_unit=False,
            link=True, syntax_only=False) -> list[str]:
    """The compiler command `build` runs, without the host stub object. `warnings` turns on `-W<name>` on top of the
    defaults, as `relaxed` turns them off; `link=False` compiles `sources` to an object (`-c`, no libraries);
    `syntax_only=True` only checks them (`-fsyntax-only`) and takes no `output`."""
    sources = [str(source) for source in sources]
    if not sources:
        raise ValueError("build() needs at least one source")
    if syntax_only != (output is None):
        raise ValueError("build(syntax_only=True) writes nothing and takes no output; every other build needs one")
    if syntax_only and (not link or libs):
        raise ValueError("build(syntax_only=True) neither compiles an object nor links libraries")
    refused = refused_options(options)
    if refused:
        raise ValueError(f"build(options=...) adds options to the defaults; these belong elsewhere: {refused}")
    if flags is not None:
        structured = (std, tuple(includes), tuple(defines), tuple(libs), language, extra_warnings, tuple(relaxed),
                      tuple(warnings), sanitize, bits, tuple(options), game_unit, link, syntax_only)
        if structured != ("gnu11", (), (), (), None, False, (), (), False, 64, (), False, True, False):
            raise ValueError("build(flags=...) replaces every default; pass the other options inside flags")
        return [*compiler(apple), *map(str, flags), *sources, "-o", str(output)]
    if game_unit:
        if std not in ("gnu11", GAME_UNIT_STD):
            raise ValueError(f"build(game_unit=True) compiles as {GAME_UNIT_STD}, not {std}")
        std, defines, relaxed = GAME_UNIT_STD, [*GAME_UNIT_DEFINES, *defines], [*GAME_UNIT_RELAXED, *relaxed]
    arguments = [f"-std={std}", "-Wall", "-Werror"]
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
    if syntax_only:
        return [*compiler(apple), *arguments, "-fsyntax-only", *inputs]
    if not link:
        if libs:
            raise ValueError("build(link=False) compiles an object; it links no libraries")
        return [*compiler(apple), *arguments, "-c", *inputs, "-o", str(output)]
    return [*compiler(apple), *arguments, *inputs, "-o", str(output), *(f"-l{lib}" for lib in libs), "-lm"]


def build(sources, *, output=None, host_stubs=False, port_stubs=False, stub_directory=None, cwd=None, **options) -> Path | None:
    """Compile and link `sources` to `output` and return its path (`link=False`: compile only; `syntax_only=True`:
    check only, no output, returns None). `options` are `command`'s. A failed build raises
    BuildError. `cwd` is where relative sources and options are read from (the repository root by default);
    `stub_directory` holds the host stub objects (the output's folder by default)."""
    output = None if output is None else Path(output)
    arguments = command(sources, output=output, **options)
    if (not options.get("link", True) or options.get("syntax_only")) and (host_stubs or port_stubs):
        raise ValueError("build(link=False) compiles an object; the stubs are linked into programs only")
    if host_stubs and not options.get("apple"):
        raise ValueError("host_stubs=True needs apple=True: the stubs are Objective-C (port/ios/tests/host_stubs.c)")
    if host_stubs or port_stubs:
        if str(ROOT / "tools") not in sys.path:
            sys.path.insert(0, str(ROOT / "tools"))
        import host_stubs as stubs
        flags = options.get("flags")
        given = arguments if flags is None else flags
        directory = Path(stub_directory or output.parent)
        objects = [stubs.stub_object(directory, stub_flags(given))] if host_stubs else []
        objects.append(stubs.port_stub_object(directory, compiler(bool(options.get("apple"))),
                                              stubs.port_stub_flags(given)))
        at = next(i for i in range(len(arguments) - 1) if arguments[i] == "-o" and arguments[i + 1] == str(output))
        arguments[at:at] = ["-x", "none", *map(str, objects)]   # with the inputs: libraries (-lm) come after them
    result = subprocess.run(arguments, cwd=cwd or ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace")
    if result.returncode != 0:
        shown = result.stdout.splitlines()
        more = f"\n... {len(shown) - OUTPUT_LINES} more lines" if len(shown) > OUTPUT_LINES else ""
        raise BuildError(f"probe {output or sources[0]} did not build (exit {result.returncode}): {' '.join(arguments)}\n"
                         + "\n".join(shown[:OUTPUT_LINES]) + more)
    if result.stdout:
        print(result.stdout, end="", flush=True)
    return output
