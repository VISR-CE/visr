"""Asset-free regression tests: the engine's real code compiled against a fake world (README.md)."""

import functools
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from probekit import source as probe_source  # noqa: E402  (the one implementation of the extractors)
from probekit.cc import LOG_PRIVATE_HEADER  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
HARNESS = Path(__file__).resolve().parent


def read(relative):
    """A source file of the repository, as the compiler reads it (latin-1; tools/probekit/source.py)."""
    return probe_source.read(relative)


def function(text, name, which=None):
    """A function's definition (static, inline or not), found by name; LookupError if not found."""
    return probe_source.function_in(text, name, which=which)


def inline(text, name, which=None):
    """An __inline header function, as a static one."""
    return probe_source.inline_in(text, name, which=which)


def enum_with(source, member):
    """The whole enum that declares a member, through its semicolon."""
    return probe_source.enumeration_in(source, member)


def structure(text, name):
    """An actual named structure's definition, including nested unions/structures."""
    return probe_source.structure_in(text, name)


def constant(source, name):
    """An enum constant's or #define's numeric value (int, or float for a decimal literal), following a name it is set
    to (as the port's capacities are)."""
    value = probe_source.constant_in(source, name)
    if re.fullmatch(r"0x[0-9A-Fa-f]+|\d+", value):
        return int(value, 0)
    if re.fullmatch(r"\d+\.\d*", value):
        return float(value)
    return constant(source + read("port/linux/include/halo_port_capacity.h"), value)


mutated = probe_source.mutated


_directory = tempfile.TemporaryDirectory(prefix="halo-harness-")


CHECK_FAILED = 1  # a case's exit status when a CHECK fails (harness.h)


# A probe's fake world declares what the code under test reads or writes, so a name the probe itself never reads is not a
# mistake. Newer clang extends that to globals; older clang has no such warning and, without -Wno-unknown-warning-option
# before it, would stop at the flag.
WARNING_FLAGS = ("-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
                 "-Wno-unknown-warning-option", "-Wno-unused-but-set-global")


def compiler():
    return os.environ.get("CC", "clang")


@functools.lru_cache(maxsize=None)
def links_32_bit():
    """Whether this host has the libraries of a 32-bit program. macOS compiles for the ABI and cannot link for it."""
    source = Path(_directory.name) / "links-32-bit.c"
    source.write_text("#include <stdio.h>\nint main(void) { return puts(\"\") < 0; }\n")
    command = [compiler(), "-m32", str(source), "-o", str(source.with_suffix("")), "-lm"]
    return subprocess.run(command, capture_output=True).returncode == 0


@functools.lru_cache(maxsize=None)
def build(test, generated):
    """tests/<test>.c compiled with the generated includes ((name, text), ...) for the game's 32-bit ABI.

    A host that cannot link for that ABI still compiles the probe, so a mistake in it or in the code it includes fails
    there too, and then the test is skipped. CI refuses that skip (tests/conftest.py)."""
    work = Path(_directory.name) / f"{test}-{abs(hash(generated)):x}"
    work.mkdir(parents=True, exist_ok=True)
    for name, text in generated:
        (work / name).write_text(text)
    executable = work / test
    links = links_32_bit()
    command = [compiler(), *([] if links else ["-c"]), "-m32", *WARNING_FLAGS, "-std=gnu99", "-O2",
               "-I", str(HARNESS / "include"), "-I", str(work),
               "-include", str(LOG_PRIVATE_HEADER), str(HARNESS / "tests" / f"{test}.c"), "-o", str(executable), *(["-lm"] if links else [])]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"{test}.c does not compile:\n{result.stderr}")
    if not links:
        raise unittest.SkipTest(f"{test}.c compiles, but this host has no 32-bit libraries to run it with")
    return executable


def run(executable, case):
    """Run one case: (exit status, output)."""
    result = subprocess.run([str(executable), case], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    return result.returncode, (result.stdout + result.stderr).strip()
