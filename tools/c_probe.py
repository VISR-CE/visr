"""Builds and runs a standalone C probe for a unit test: one place for the compiler choice, the warning flags and the
include paths the host probes share."""
import pathlib
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from probekit import cc  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
HOST_INCLUDES = ("port/ios/host", "port/linux/src")
# what every host probe builds with on top of build()'s -Wall -Werror (through the Linux-strict wrapper on macOS, unless
# $CC names another compiler; probekit.cc.choose_compiler)
STANDARD = "c11"
OPTIONS = ("-O1", "-pthread")


def sanitizer_launcher():
    """What a ThreadSanitizer probe runs behind: on Linux, address randomization off, since the kernel's wider mmap
    randomization puts mappings where TSan's shadow memory goes."""
    if sys.platform == "linux" and shutil.which("setarch"):
        return ("setarch", platform.machine(), "--addr-no-randomize")
    return ()


def sanitizer_links(sanitizer: str) -> bool:
    """Whether run_probe's compiler for a probe that is not `darwin_only` can build and run a program with
    `-fsanitize=<sanitizer>` (a compiler without that runtime, or a kernel it cannot map its shadow memory on, skips
    the probe instead of failing it). The same program is built once without the sanitizer first, unguarded, so a
    broken toolchain fails the test instead of reading as a missing runtime."""
    if not cc.available():
        return False
    with tempfile.TemporaryDirectory(prefix="sanitizer-") as temp:
        source = pathlib.Path(temp) / "empty.c"
        executable = pathlib.Path(temp) / "empty"
        source.write_text("int main(void) { return 0; }\n")
        cc.build([source], output=executable)
        try:
            cc.build([source], output=executable, options=[f"-fsanitize={sanitizer}"])
        except cc.BuildError:
            return False
        return not subprocess.run([*sanitizer_launcher(), str(executable)], capture_output=True).returncode


def run_probe(test: unittest.TestCase, sources, includes=HOST_INCLUDES, sanitize=False, options=(), darwin_only=False,
              launcher=()):
    """Builds `sources` (paths relative to the repository root) with `includes` through probekit.cc.build and runs the
    result, behind `launcher` when given. `sanitize=True` is address and undefined; another sanitizer goes in `options`
    (`-fsanitize=thread`). The compiler is probekit.cc's (`$CC`, else clang; there is no `cc` fallback). Skips the test
    when no compiler is found, or off macOS when `darwin_only` is set (probes of
    code that reads the Mach clock, built with Apple's clang and the host stubs; the others link the port stubs)."""
    if darwin_only and sys.platform != "darwin":
        test.skipTest("macOS is required")
    if not cc.available(apple=darwin_only):
        test.skipTest("A C compiler is required")
    name = pathlib.Path(sources[0]).stem
    with tempfile.TemporaryDirectory(prefix=f"{name}-") as temp:
        executable = pathlib.Path(temp) / "probe"
        cc.build([ROOT / source for source in sources], output=executable, std=STANDARD, extra_warnings=True,
                 includes=[ROOT / include for include in includes], sanitize=sanitize, options=[*OPTIONS, *options],
                 apple=darwin_only, host_stubs=darwin_only, port_stubs=not darwin_only)
        subprocess.run([*launcher, str(executable)], check=True)
