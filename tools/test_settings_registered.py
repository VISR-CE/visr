#!/usr/bin/env python3
"""Every setting name the code reads is a setting. A name missing from port_config.c's table reads as its type's empty
value (config_string gives ""), so a deleted entry turns a feature off without a word: on the HDR branch an edit
dropped debug.screenshot_directory and every screenshot path stopped saving frames. This test reads each literal name
passed to config_*, config_scene_* and host_config_* in the game's, the port's and the host's sources and fails on any
name the table does not define. Names of a profile's workload contexts ("variable." and "external.") are profile
keys read through the context, not settings, and are skipped."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "port/linux/src/port_config.c"
KNOBS = ROOT / "port/linux/src/knob_cycle.h"
SOURCES = ["port/linux/src/*.c", "port/linux/game/*.c", "port/ios/host/*.m", "port/ios/host/*.c", "port/runtime/*.c"]
READ = re.compile(r'\b(?:config_(?:string|boolean|integer|real)|config_scene_(?:string|boolean|integer|real)|'
                  r'host_config_(?:string|boolean|integer|real|bool|int))\s*\(\s*"([a-z_]+\.[a-z0-9_.]+)"')
CONTEXTS = ("variable.", "external.")


def defined():
    return set(types())


def types():
    """setting name -> its type in port_config.c's table (boolean, integer, real, string)"""
    return dict(re.findall(r'^\t\{ "([a-z_]+\.[a-z0-9_.]+)", _config_([a-z]+)', TABLE.read_text(), re.M))


def test_every_setting_read_is_defined():
    names = defined()
    assert len(names) > 300, "the setting table moved: update this test's pattern"
    missing = {}
    for pattern in SOURCES:
        for path in ROOT.glob(pattern):
            for name in READ.findall(path.read_text(errors="replace")):
                if name not in names and not name.startswith(CONTEXTS):
                    missing.setdefault(name, set()).add(path.relative_to(ROOT).as_posix())
    assert not missing, "settings read but not defined in port_config.c: " + "; ".join(
        f"{name} ({', '.join(sorted(files))})" for name, files in sorted(missing.items()))


def test_every_live_knob_is_a_setting_of_its_type():
    """the knob chord's table (knob_cycle.h) applies a value to a setting by name: a knob naming a deleted setting, or
    one of another type, changes nothing while the label says it did"""
    kinds = {"KNOB_INTEGER": "integer", "KNOB_BOOLEAN": "boolean", "KNOB_REAL": "real", "KNOB_STRING": "string"}
    knobs = re.findall(r'\{ "[^"]*", "([a-z_]+\.[a-z0-9_.]+)", (KNOB_[A-Z]+),', KNOBS.read_text())
    assert len(knobs) >= 10, "the knob table moved: update this test's pattern"
    settings = types()
    wrong = {name: (kinds[kind], settings.get(name)) for name, kind in knobs if settings.get(name) != kinds[kind]}
    assert not wrong, f"knobs whose setting is missing or of another type (knob, setting): {wrong}"


if __name__ == "__main__":
    test_every_setting_read_is_defined()
    test_every_live_knob_is_a_setting_of_its_type()
    print("PASS: every setting name the code reads is defined")
