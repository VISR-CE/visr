"""`host_external_screen()` is the output screen, never a test for whether that screen is external.

Bug class: a pointer-not-NULL test standing in for a property test. On iPhone and iPad
`host_external_screen()` returns the screen the game draws on, falling back to the device's own screen, so
it is never NULL there; only the tvOS and Catalyst stubs return NULL. `hdr_headroom_poll` used
`host_external_screen() != NULL` to mean "an external display is connected", which was always true on
iPhone and iPad, so the HDR gate stayed closed on every one of them. The property test is
`host_external_active()`.

This test fails on any use of `host_external_screen()` as a truth value in port sources: compared with
NULL, nil or 0, negated, used as an `if`/`while` condition or a `?:` condition, or joined with && or ||.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CALL = r"host_external_screen\s*\(\s*\)"
NULLISH = r"(NULL|nil|0|nullptr)"
BOOLEAN_USE = re.compile(
    "|".join((
        rf"{CALL}\s*[!=]=\s*{NULLISH}\b",
        rf"\b{NULLISH}\s*[!=]=\s*{CALL}",
        rf"!\s*\(?\s*{CALL}",
        rf"\b(if|while)\s*\(\s*\(?\s*{CALL}\s*\)?\s*\)",
        rf"{CALL}\s*\)?\s*\?",
        rf"{CALL}\s*\)?\s*(&&|\|\|)",
        rf"(&&|\|\|)\s*\(?\s*{CALL}",
    ))
)


def boolean_uses(text):
    return [text.count("\n", 0, m.start()) + 1 for m in BOOLEAN_USE.finditer(text)]


def test_pattern_catches_the_class():
    bad = [
        "external = host_external_screen() != NULL;",
        "if (host_external_screen()) {",
        "if (!host_external_screen()) return;",
        "x = host_external_screen() ? 1 : 0;",
        "ok = ready && host_external_screen();",
        "if (nil == host_external_screen())",
    ]
    good = [
        "external = host_external_active();",
        "screen = (__bridge UIScreen *)host_external_screen();",
        "rate = ((__bridge UIScreen *)host_external_screen()).maximumFramesPerSecond;",
    ]
    for line in bad:
        assert boolean_uses(line), line
    for line in good:
        assert not boolean_uses(line), line


def test_no_boolean_use_of_external_screen():
    found = []
    for path in sorted((ROOT / "port").rglob("*")):
        if path.suffix not in (".c", ".m", ".mm", ".h") or not path.is_file():
            continue
        text = path.read_text(errors="replace")
        if "host_external_screen" not in text:
            continue
        found += [f"{path.relative_to(ROOT)}:{line}" for line in boolean_uses(text)]
    assert not found, (
        "host_external_screen() is never NULL on iPhone and iPad; use host_external_active() to ask whether "
        "the output is external: " + ", ".join(found)
    )
