"""`host_external_screen()` is the output screen, never a test for whether that screen is external.

Bug class: a pointer-not-NULL test standing in for a property test. On iPhone and iPad
`host_external_screen()` returns the screen the game draws on, falling back to the device's own screen, so
it is never NULL there; only the tvOS and Catalyst stubs return NULL. `hdr_headroom_poll` used
`host_external_screen() != NULL` to mean "an external display is connected", which was always true on
iPhone and iPad, so the HDR gate stayed closed on every one of them. The property test is
`host_external_active()`.

A pattern list cannot see every way to turn a pointer into a truth value (assign then test, casts to
`BOOL` or `bool`, `!= (void *)0`, `!= Nil`, comments between operands), so this test is an allowlist
instead: every call to `host_external_screen(` outside `host_external.m`, which defines it, must sit at a
call site listed in `ALLOWED`, and each entry says why that site uses the screen rather than testing it.
A new call site fails until it is reviewed and listed; a listed site that no longer exists fails too.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCANNED = ("port", "tools")
SUFFIXES = (".c", ".m", ".mm", ".h")
DEFINING_FILE = "host_external.m"
CALL = re.compile(r"\bhost_external_screen\s*\(")

# (path, the call's line with surrounding whitespace removed) -> why it is not a boolean test.
ALLOWED = {
    ("port/ios/host/host_external.h", "void *host_external_screen(void);"):
        "the declaration",
    ("port/ios/tests/host_stubs.c", "__attribute__((weak)) void * host_external_screen(void)"):
        "a weak test stub that aborts if called",
    ("port/macos/host_macos_services.m", "void *host_external_screen(void) {"):
        "the native Mac definition",
    ("tools/macos_services_test.m", "assert(host_external_screen() == NULL);"):
        "asserts the native Mac contract that there is no output screen; it does not stand in for a property",
    ("port/ios/host/gpu_metal.m", "screen=(__bridge UIScreen *)host_external_screen();"):
        "takes the output screen as a UIScreen to read its properties",
    ("port/ios/host/gpu_metal.m",
     "host_main_sync(^{ screen_rate=(float)((__bridge UIScreen *)host_external_screen()).maximumFramesPerSecond; });"):
        "reads the output screen's refresh rate",
    ("port/ios/host/gpu_metal.m",
     "else screen_rate=(float)((__bridge UIScreen *)host_external_screen()).maximumFramesPerSecond;"):
        "reads the output screen's refresh rate",
    ("port/ios/host/gpu_metal.m",
     "float rate=(float)((__bridge UIScreen *)host_external_screen()).maximumFramesPerSecond;"):
        "reads the output screen's refresh rate",
}


def call_sites(text):
    """The stripped source line of every `host_external_screen(` call, once per call."""
    lines = text.splitlines()
    return [lines[text.count("\n", 0, m.start())].strip() for m in CALL.finditer(text)]


def unlisted_and_stale(sources, allowed):
    """`sources` maps a relative path to its text. Returns (unlisted call sites, stale allowlist entries)."""
    seen = set()
    unlisted = []
    for path, text in sorted(sources.items()):
        for line in call_sites(text):
            if (path, line) in allowed:
                seen.add((path, line))
            else:
                unlisted.append(f"{path}: {line}")
    stale = [f"{path}: {line}" for path, line in sorted(set(allowed) - seen)]
    return unlisted, stale


def scanned_sources():
    sources = {}
    for top in SCANNED:
        for path in sorted((ROOT / top).rglob("*")):
            if path.suffix not in SUFFIXES or path.name == DEFINING_FILE or not path.is_file():
                continue
            text = path.read_text(errors="replace")
            if "host_external_screen" in text:
                sources[path.relative_to(ROOT).as_posix()] = text
    return sources


def test_allowlist_catches_the_class():
    bad = [
        "external = host_external_screen() != NULL;",
        "if (host_external_screen()) {",
        "if (!host_external_screen()) return;",
        "x = host_external_screen() ? 1 : 0;",
        "ok = ready && host_external_screen();",
        "if (nil == host_external_screen())",
        "void *s = host_external_screen(); if (s) external = 1;",
        "external = (BOOL)host_external_screen();",
        "bool e = host_external_screen();",
        "external = host_external_screen() != (void *)0;",
        "external = host_external_screen() != Nil;",
        "external = host_external_screen() /* the output */ != NULL;",
        "external = host_external_screen\t( ) != NULL;",
    ]
    for line in bad:
        unlisted, _ = unlisted_and_stale({"port/new.m": line}, ALLOWED)
        assert unlisted, line
    for (path, line) in ALLOWED:
        unlisted, _ = unlisted_and_stale({path: f"\t{line}\n"}, {(path, line): ""})
        assert not unlisted, line
    for line in ("host_external_screen_main();", "host_external_screen_is_external();",
                 "/* host_external_screen is the output screen */"):
        unlisted, _ = unlisted_and_stale({"port/new.m": line}, ALLOWED)
        assert not unlisted, line


def test_allowlist_reports_stale_entries():
    _, stale = unlisted_and_stale({}, {("port/gone.m", "x = host_external_screen();"): "gone"})
    assert stale == ["port/gone.m: x = host_external_screen();"]


def test_every_external_screen_call_is_allowlisted():
    unlisted, stale = unlisted_and_stale(scanned_sources(), ALLOWED)
    assert not unlisted, (
        "host_external_screen() is never NULL on iPhone and iPad, so it cannot say whether the output is "
        "external; use host_external_active() for that. If the new call uses the screen itself, add it to "
        "ALLOWED with the reason: " + "; ".join(unlisted)
    )
    assert not stale, "ALLOWED lists call sites that no longer exist; remove them: " + "; ".join(stale)
