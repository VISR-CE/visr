"""Port code asks `halo_level_name` which level it is in, never `main_get_map_name`.

Bug class: the last solo map chosen on this device taken for the map that is loaded. `main_get_map_name` is the map
solo play last chose; a network game (co-op, `network_test`) loads a campaign level without setting it, and it names
the next level before that one has loaded. The frame log, the stereo film, automatic recordings and photo mode's
framings each read it and named the wrong level. Every mention in `port/` must be a line listed in `ALLOWED` with
why it wants the last solo choice; a listed line that is gone fails too.
"""
from pathlib import Path
import re

from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
SUFFIXES = (".c", ".h", ".m", ".mm", ".cpp")
NAME = re.compile(r"\bmain_get_map_name\b")

# (path, the line with surrounding whitespace removed) -> why it wants the last solo choice, not the loaded level
ALLOWED = {}


def mentions(text):
    """The source line of every use outside comments and strings."""
    if not NAME.search(text):
        return []
    lines = text.splitlines()
    masked = probe_source.mask(text)
    return [lines[masked.count("\n", 0, match.start())].strip() for match in NAME.finditer(masked)]


def test_port_code_asks_for_the_loaded_level():
    seen = {(str(path.relative_to(ROOT)), line)
            for path in (ROOT / "port").rglob("*") if path.suffix in SUFFIXES and path.is_file()
            for line in mentions(path.read_text(encoding="latin-1"))}
    assert not seen - set(ALLOWED), f"use halo_level_name(), or list why the last solo choice is meant: {seen - set(ALLOWED)}"
    assert not set(ALLOWED) - seen, f"no longer in the source: {set(ALLOWED) - seen}"


def test_the_lint_sees_code_and_not_comments():
    code = "/* main_get_map_name */\nchar const *(*get)(void) = main_get_map_name;\n\tname = main_get_map_name();\n"
    assert mentions(code) == ["char const *(*get)(void) = main_get_map_name;", "name = main_get_map_name();"]
