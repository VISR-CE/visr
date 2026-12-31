"""The language and warning flags every build compiles the game's own units with: one list for the Apple guest
(tools/ios_guest_build.py), Linux (tools/linux_build.py), Windows (tools/windows_build.py) and the tests' probes
(tools/probekit/cc.py).

The game is 2001 C, so its warnings are off. On the Apple guest the kinds that are always a wrong call or a wrong
pointer, and that the tree has none of, are errors. A kind the tree still has a few of (GAME_COUNTED_WARNINGS)
compiles, and tools/guest_signatures.py holds each file to its count. When a kind's count reaches none, move it to
GAME_WARNING_ERRORS.
"""
from __future__ import annotations

from collections.abc import Sequence

# glibc and musl then declare ISO C only, so that POSIX names (random, strnlen, ...) cannot collide with the game's
# own declarations. Windows' headers have no such switch.
GAME_STANDARD = ("-std=gnu89",)
GAME_ISO_DEFINES = ("__STRICT_ANSI__",)

UNDECLARED_CALL = "implicit-function-declaration"
GAME_WARNING_ERRORS = (UNDECLARED_CALL, "int-conversion", "implicit-int", "return-type")
# and what the host's C and Objective-C (tools/host_syntax_check.py) may not do
HOST_WARNING_ERRORS = (UNDECLARED_CALL, "implicit-int")
# errors by default that the game still has some of, so every build permits them
GAME_TOLERATED = ("incompatible-pointer-types", "incompatible-function-pointer-types")
GAME_COUNTED_WARNINGS = (*GAME_TOLERATED, "incompatible-pointer-types-discards-qualifiers")

# libtiff is K&R C as its authors wrote it: functions without a return type, which return nothing
KNR_SOURCES = ("source/bitmaps/libtiff/",)
KNR_WARNINGS = ("implicit-int", "return-type")


def game_flags(warnings: Sequence[str] | None = None, *, iso_headers: bool = True) -> list[str]:
    """The flags of a game unit. The Apple guest gives its `warnings` (tools/ios_guest_build.py, GAME_WARNING_FLAGS).
    The Linux and Windows builds give none, which permits every kind above: under GAME_ISO_DEFINES glibc hides the C99
    functions the game calls (`fabsf`, `vsnprintf`, ...), which it then calls undeclared, as clang's builtins."""
    if warnings is None:
        warnings = ("-w", *(f"-Wno-error={kind}" for kind in (*GAME_TOLERATED, *GAME_WARNING_ERRORS)))
    return [*GAME_STANDARD, *(f"-D{name}" for name in GAME_ISO_DEFINES if iso_headers), *warnings]


def source_flags(source) -> list[str]:
    """What one source adds after the guest's game flags"""
    if str(source).replace("\\", "/").startswith(KNR_SOURCES):
        return [f"-Wno-{kind}" for kind in KNR_WARNINGS]
    return []
