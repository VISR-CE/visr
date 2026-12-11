#!/usr/bin/env python3
"""tools/profile_check.py refuses what a device profile must not hold. Run by tools/ios_test.py (plain asserts:
python3 tools/test_profile_check.py)."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import profile_check  # noqa: E402

KEYS = profile_check.profile_keys()
GOOD = '''schema = 1
name = "Box"
kind = "model"
[match]
platform = "tvos"
models = ["Box1,1"]
[display]
render_height = 540
[evidence."display.render_height"]
basis = "measured"
why = "At 1080 the beach ran 12 frames a second."
source = "Box runs of b30, 2026-10-12"
'''


def problems(text, name="box.toml"):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_text(text)
        return profile_check.check_profile(path, KEYS, drop_in=name == "device-profile.toml")


def refused(text, word, name="box.toml"):
    found, _ = problems(text, name)
    assert any(word in problem for problem in found), (word, found)


assert problems(GOOD)[0] == []
SHADOW = GOOD + '''[debug]
dynamic_resolution_shadow = true
[evidence."debug.dynamic_resolution_shadow"]
basis = "assumed"
why = "Collect virtual planner decisions during a fixed-resolution validation run."
'''
assert problems(SHADOW)[0] == []

# settings that are the player's, and values outside what a setting accepts
refused(GOOD + "[network]\nonline = true\n", "network.online is not a setting a profile may set")
refused(GOOD + "[debug]\nexit_after = 1.0\n", "debug.exit_after is not a setting")
refused(GOOD.replace("render_height = 540", 'render_height = 540\nstereo = "head"'), "display.stereo is not a setting")
refused(GOOD.replace("render_height = 540", "render_height = 99999"), "must be from 0 to 4320")
refused(GOOD.replace("render_height = 540", 'render_height = "540"'), "must be a whole number")
refused(GOOD.replace("render_height = 540", "render_height = true"), "must be a whole number")
for line, word in (('frame_rate = "5"', "must be one of"), ('renderer = "vulkan"', "must be one of"),
                   ("shadow_map_size = 2048", "must be from 128 to 1024"), ("render_quality = 0.0", "must be from 0.1 to 1"),
                   ("render_scale = nan", "must be")):
    refused(GOOD.replace("[display]", "[display]\n" + line), word)
# The multiplayer full-rate threshold is optional and cannot exceed an explicit capacity.
def network_profile(full_rate, capacity=None):
    text = GOOD + f"[network]\nfull_rate_players = {full_rate}\n"
    if capacity is not None:
        text += f"player_capacity = {capacity}\n"
    for name in (["full_rate_players", "player_capacity"] if capacity is not None else ["full_rate_players"]):
        text += (f'[evidence."network.{name}"]\nbasis = "assumed"\n'
                 'why = "A conservative player threshold pending device measurements."\n')
    return text


for value in (0, 2, 32, 128):
    assert problems(network_profile(value))[0] == []
for value in (-1, 1, 129, '2.0', 'true', '"32"'):
    refused(network_profile(value), "must be")
assert problems(network_profile(32, 32))[0] == []
assert problems(network_profile(0, 16))[0] == []
refused(network_profile(64, 32), "must not exceed network.player_capacity")
refused(network_profile(16).replace("[network]", "[variable.network]"), "holds only [variable.display]")

# HDR light sources need the 16-bit scene in the same workload context
def hdr_profile(display, variable=""):
    text = GOOD.replace("[display]", "[display]\n" + display)
    if variable:
        text += "[variable.display]\n" + variable + "\n"
    for name in ["display." + line.split(" =")[0] for line in display.splitlines()] + \
            ["variable.display." + line.split(" =")[0] for line in variable.splitlines()]:
        text += f'[evidence."{name}"]\nbasis = "assumed"\nwhy = "A value for the HDR light sources rule test."\n'
    return text


assert problems(hdr_profile("scene_precision = 16\nhdr_capable = true", "hdr_capable = false"))[0] == []
assert problems(hdr_profile("scene_precision = 16\nhdr_capable = true"))[0] == []
assert problems(hdr_profile("scene_precision = 16\nhdr_capable = true", "scene_precision = 8\nhdr_capable = false"))[0] == []
refused(hdr_profile("hdr_capable = true", "hdr_capable = false"), "needs display.scene_precision = 16")
refused(hdr_profile("scene_precision = 8\nhdr_capable = true", "hdr_capable = false"), "needs display.scene_precision = 16")
refused(hdr_profile("scene_precision = 16\nhdr_capable = true", "scene_precision = 8"), "set [variable.display] hdr_capable = false")

# every value says why; a measured one says where; evidence for nothing is a slip
refused(GOOD.replace("[display]", "[display]\nshadow_map_size = 256"), 'display.shadow_map_size needs an [evidence."display.shadow_map_size"]')
refused(GOOD.replace('source = "Box runs of b30, 2026-10-12"\n', ""), "a measured value needs source")
refused(GOOD.replace('basis = "measured"', 'basis = "certain"'), "basis must be one of")
refused(GOOD.replace("At 1080 the beach ran 12 frames a second.", "faster"), "why must say")
refused(GOOD + '[evidence."display.renderer"]\nbasis = "assumed"\nwhy = "A value this file does not set."\n', "which this profile does not set")
# the heading
refused(GOOD.replace("schema = 1", "schema = 2"), "schema must be 1")
refused(GOOD.replace('kind = "model"', 'kind = "everything"'), 'kind must be "class" or "model"')
refused(GOOD.replace('platform = "tvos"', 'platform = "android"'), "match.platform must be one of")
refused(GOOD.replace('models = ["Box1,1"]\n', ""), "needs match.models or match.chips")
refused(GOOD.replace('kind = "model"', 'kind = "class"'), "a class needs match.gpu_family")
refused(GOOD.replace('name = "Box"', 'name = "Box\nkind'), "does not parse")
refused(GOOD + "[quality.performance]\nrender_height = 480\n", "quality.performance is not a setting")
assert problems(GOOD.replace('models = ["Box1,1"]\n', ""), "device-profile.toml")[0] == []
# scene classes: the classes a build reads, and only the settings that can change while the game runs
SCENE = GOOD + '''[scene.menu.display]
render_scale = 0.75
[evidence."scene.menu.display.render_scale"]
basis = "assumed"
why = "The menu's GPU time leaves room for more pixels."
'''
assert problems(SCENE)[0] == []
refused(SCENE.replace("render_scale = 0.75", "render_scale = 0.75\nshadow_map_size = 128"), "cannot change by scene class")
refused(SCENE.replace("[scene.menu.display]", '[scene."cutscene@a10".display]'), 'scene class "cutscene@a10"')
# the variable workload context: PROFILE_VARIABLE settings in [variable.display] only, with their own evidence
VARIABLE = GOOD + '''[variable.display]
dynamic_resolution = true
dynamic_resolution_floor = 540
shadow_map_size = 128
[evidence."variable.display.dynamic_resolution"]
basis = "assumed"
why = "Multiplayer load varies with the players; a wide window absorbs it."
[evidence."variable.display.dynamic_resolution_floor"]
basis = "assumed"
why = "Half the ceiling: the planner's lowest, for the busiest games."
[evidence."variable.display.shadow_map_size"]
basis = "assumed"
why = "Shadows cost the most for the least at 16 players and more."
'''
assert problems(VARIABLE)[0] == [], problems(VARIABLE)[0]
refused(VARIABLE.replace("shadow_map_size = 128\n", "shadow_map_size = 128\nanisotropic_filtering = 4\n", 1), "variable.display.anisotropic_filtering: display.anisotropic_filtering cannot change by workload")
refused(VARIABLE.replace("[variable.display]", "[variable.network]"), "[variable.network]: the variable workload context holds only [variable.display]")
refused(VARIABLE.replace('[evidence."variable.display.shadow_map_size"]', '[evidence."display.shadow_map_size"]'),
        'variable.display.shadow_map_size needs an [evidence."variable.display.shadow_map_size"]')
refused(SCENE.replace("[scene.menu.display]", "[scene.variable.display]"), 'scene class "variable"')
# a setting of the variable workload alone (display.effect_limits): accepted in [variable.display] and refused as the
# profile's own (predictable) value, in a scene class and by output
LIMITS = '[evidence."variable.display.effect_limits"]\nbasis = "assumed"\nwhy = "Big games overload this device; the Xbox set is cheaper."\n'
assert problems(VARIABLE.replace("shadow_map_size = 128\n", 'shadow_map_size = 128\neffect_limits = "xbox"\n', 1) + LIMITS)[0] == []
refused(GOOD.replace("[display]\n", '[display]\neffect_limits = "xbox"\n', 1), "display.effect_limits is valid only in [variable.display]")
refused(SCENE.replace("render_scale = 0.75", 'render_scale = 0.75\neffect_limits = "xbox"'), "valid only in [variable.display]")
refused(VARIABLE.replace("shadow_map_size = 128\n", 'shadow_map_size = 128\neffect_limits = "half"\n', 1) + LIMITS, "effect_limits")
# the extended late start only where one frame is in flight: frames_in_flight_at_30 = "1" beside it and a frame
# rate of 30 or lower in force (the pacer's exemption for a frame behind the GPU has no limit with two)
LATE = GOOD.replace("render_height = 540", 'render_height = 540\nframe_rate = "30"') + '''[variable.display]
frames_in_flight_at_30 = "1"
late_start = "extended"
late_start_rate = 30
[evidence."variable.display.late_start_rate"]
basis = "assumed"
why = "Two frames are in flight above 30 on this device."
[evidence."display.frame_rate"]
basis = "assumed"
why = "The floor rate is the one this device holds."
[evidence."variable.display.frames_in_flight_at_30"]
basis = "assumed"
why = "One frame in flight shows input sooner at 30."
[evidence."variable.display.late_start"]
basis = "assumed"
why = "Starting late shows input sooner at 30."
'''
assert problems(LATE)[0] == []
assert problems(LATE.replace('late_start = "extended"', 'late_start = "true"'))[0] == []
assert problems(LATE.replace('frame_rate = "30"', 'frame_rate = "60"').replace(
    '[variable.display]', '[variable.display]\nframe_rate = "30"').replace(
    '[evidence."variable.display.late_start"]', '[evidence."variable.display.frame_rate"]\nbasis = "assumed"\n'
    'why = "Big games hold 30 on this device."\n[evidence."variable.display.late_start"]'))[0] == []
for value in ("extended", "extended_all"):
    refused(LATE.replace('frames_in_flight_at_30 = "1"', 'frames_in_flight_at_30 = "2"').replace("extended", value),
            f"variable.display.late_start = '{value}': needs frames_in_flight_at_30")
refused(LATE.replace('frame_rate = "30"', 'frame_rate = "60"'), "needs a frame rate of 30 or lower")
# (the frame rate is the player's to change, so the late start's own rate is held to 30 too)
refused(LATE.replace("late_start_rate = 30", "late_start_rate = 60"), "needs late_start_rate = 30")
refused(LATE.replace("late_start_rate = 30\n", "").replace(
    '[evidence."variable.display.late_start_rate"]\nbasis = "assumed"\nwhy = "Two frames are in flight above 30 on this device."\n', ""),
    "needs late_start_rate = 30")
refused(LATE.replace('render_height = 540\nframe_rate = "30"', "render_height = 540").split('[evidence."display.frame_rate"]')[0]
        + '[evidence."variable.display.frames_in_flight_at_30"]' + LATE.split('[evidence."variable.display.frames_in_flight_at_30"]')[1],
        "needs a frame rate of 30 or lower")
# (every such setting is a variable-context setting; the app's validators read the same list: profile_probe.c and
# config_origins_probe.c test what they do with it)
assert profile_check.variable_only_keys() == {"display.effect_limits", "display.encode_thread"} <= profile_check.variable_keys()
assert profile_check.variable_only_keys('PROFILE_VARIABLE("a.b")\nPROFILE_VARIABLE_ONLY("c.d")\n') == {"c.d"}
assert profile_check.variable_keys('PROFILE_VARIABLE("a.b")\nPROFILE_VARIABLE_ONLY("c.d")\n') == {"a.b", "c.d"}
refused(GOOD + "[split.2.display]\nrender_scale = 0.5\n", "split.2 is not a setting")

refused(SCENE.replace("[scene.menu.display]", "[scene.gameplay.display]"), 'scene class "gameplay"')
refused(SCENE.replace('[evidence."scene.menu.display.render_scale"]', '[evidence."display.render_scale"]'),
        'scene.menu.display.render_scale needs an [evidence."scene.menu.display.render_scale"]')
refused(SCENE.replace("render_scale = 0.75", "render_scale = 0.1"), "must be from 0.25 to 1")

# External contexts admit only live output settings and keep distinct evidence.
EXTERNAL = GOOD + '''[external.display]
output_height = 1080
render_height = 720
[external.scene.cutscene.display]
render_scale = 0.75
[evidence."external.display.output_height"]
basis = "assumed"
why = "A conservative output cap before measuring the device."
[evidence."external.display.render_height"]
basis = "assumed"
why = "A conservative render height before measuring the device."
[evidence."external.scene.cutscene.display.render_scale"]
basis = "assumed"
why = "Cutscenes leave room for this external render scale."
'''
assert problems(EXTERNAL)[0] == []
refused(EXTERNAL.replace("output_height = 1080", 'output_height = 1080\nrenderer = "metal"'), "cannot change by output")
# a tvOS profile's own [display] may cap the built-in output; no other platform's, and no scene class's
BUILTIN_CAP = GOOD.replace("render_height = 540", "render_height = 540\noutput_height = 720") + '''[evidence."display.output_height"]
basis = "assumed"
why = "A cap at the render height leaves no upscale pass in the frame."
'''
assert problems(BUILTIN_CAP)[0] == []
refused(BUILTIN_CAP.replace('platform = "tvos"', 'platform = "ios"'), "only in an external section")
refused(BUILTIN_CAP.replace('platform = "tvos"', 'platform = "visionos"'), "only in an external section")
refused(BUILTIN_CAP + "[scene.menu.display]\noutput_height = 720\n", "only in an external section")
refused(EXTERNAL.replace("[external.scene.cutscene.display]", "[external.scene.loading.display]"), 'scene class "loading"')
refused(EXTERNAL.replace("render_scale = 0.75", 'anti_aliasing = "fxaa"'), "cannot change by scene class")

EXTERNAL_MEASURED = EXTERNAL.replace('basis = "assumed"', 'basis = "measured"\nsource = "Wired output report, a10, 2026-10-15"\noutput = "external"')
assert problems(EXTERNAL_MEASURED)[0] == []
refused(EXTERNAL_MEASURED.replace('output = "external"', 'output = "builtin"'), 'output = "external"')
refused(EXTERNAL_MEASURED.replace('output = "external"\n', ''), 'output = "external"')

# across the folder: one profile a model, and each platform's classes covering every GPU family once
def model(names):
    return {"kind": "model", "match": {"platform": "tvos", "models": names}}


def family_class(platform, low, high):
    return {"kind": "class", "match": {"platform": platform, "gpu_family": [low, high]}}


whole = {f"{platform}.toml": family_class(platform, 1, 0) for platform in profile_check.PLATFORMS}
assert profile_check.check_set(whole) == []
assert any("Box1,1 is already named by a.toml" in problem
           for problem in profile_check.check_set({**whole, "a.toml": model(["Box1,1"]), "b.toml": model(["Box1,1"])}))
assert any("platform tvos, GPU family Apple3: no class profile covers it" in problem
           for problem in profile_check.check_set({**whole, "tvos.toml": family_class("tvos", 1, 2)}))
assert any("GPU family Apple2: covered by" in problem
           for problem in profile_check.check_set({**whole, "tvos.toml": family_class("tvos", 1, 2),
                                                   "tvos-new.toml": family_class("tvos", 2, 0)}))
assert any("no class profile for platform mac" in problem
           for problem in profile_check.check_set({name: table for name, table in whole.items() if name != "mac.toml"}))

# Catalog tiers, rather than model generation numbers or GPU families, order each product line.
def threshold_profile(platform, field, identity, limit):
    return {"kind": "model", "match": {"platform": platform, field: [identity]},
            "network": {"full_rate_players": limit}}


catalog = {"hardware": [
    {"platform": "ios", "models": ["iPad8,1"], "tier": 1091},
    {"platform": "ios", "models": ["iPad13,1"], "tier": 1090},
    {"platform": "ios", "models": ["iPhone18,1"], "tier": 190},
    {"platform": "mac", "chips": ["Apple M4"], "tier": 40},
    {"platform": "mac", "chips": ["Apple M3 Max"], "tier": 50},
]}
ordered = {
    "air.toml": threshold_profile("ios", "models", "iPad13,1", 32),
    "pro.toml": threshold_profile("ios", "models", "iPad8,1", 16),
    "phone.toml": threshold_profile("ios", "models", "iPhone18,1", 8),
}
errors = profile_check.check_full_rate_order(ordered, catalog)
assert len(errors) == 1 and "pro.toml" in errors[0] and "air.toml" in errors[0], errors
assert profile_check.check_set({**whole, **ordered}, catalog) == errors
ordered["pro.toml"]["network"]["full_rate_players"] = 32
assert profile_check.check_full_rate_order(ordered, catalog) == []
# A zero threshold is unlimited, not weaker than a positive threshold.
ordered["pro.toml"]["network"]["full_rate_players"] = 0
assert profile_check.check_full_rate_order(ordered, catalog) == []
ordered["air.toml"]["network"]["full_rate_players"] = 0
ordered["pro.toml"]["network"]["full_rate_players"] = 64
assert len(profile_check.check_full_rate_order(ordered, catalog)) == 1
# Equal tiers, absent limits and unordered hardware do not invent an ordering.
catalog["hardware"][0]["tier"] = 1090
assert profile_check.check_full_rate_order(ordered, catalog) == []
del catalog["hardware"][0]["tier"]
assert profile_check.check_full_rate_order(ordered, catalog) == []
macs = {"m4.toml": threshold_profile("mac", "chips", "Apple M4", 64),
        "max.toml": threshold_profile("mac", "chips", "Apple M3 Max", 32)}
assert len(profile_check.check_full_rate_order(macs, catalog)) == 1
macs["max.toml"]["network"].clear()
assert profile_check.check_full_rate_order(macs, catalog) == []

# An exact model without a threshold keeps the class value; catalog inheritance does not rescue it.
fallback_catalog = {"hardware": [
    {"platform": "ios", "models": ["iPad13,9"], "tier": 1100, "gpu_family": 7},
    {"platform": "ios", "models": ["iPad16,3"], "tier": 1130, "gpu_family": 9},
]}
fallback = {
    "m1.toml": threshold_profile("ios", "models", "iPad13,9", 64),
    "m4.toml": threshold_profile("ios", "models", "iPad16,3", 64),
    "class.toml": {"kind": "class", "match": {"platform": "ios", "gpu_family": [1, 0]},
                   "network": {"full_rate_players": 16}},
}
fallback["m4.toml"]["network"].clear()
assert len(profile_check.check_full_rate_order(fallback, fallback_catalog)) == 1
# Omitting the entire network table has the same fallback behavior.
del fallback["m4.toml"]["network"]
assert len(profile_check.check_full_rate_order(fallback, fallback_catalog)) == 1
fallback["class.toml"]["network"]["full_rate_players"] = 64
assert profile_check.check_full_rate_order(fallback, fallback_catalog) == []
fallback["class.toml"]["network"]["full_rate_players"] = 16
for explicit in (64, 0):
    fallback["m4.toml"]["network"] = {"full_rate_players": explicit}
    assert profile_check.check_full_rate_order(fallback, fallback_catalog) == []
# Select the class for this GPU, rather than borrowing the lower family's threshold.
del fallback["m4.toml"]["network"]
fallback["class.toml"]["match"]["gpu_family"] = [1, 7]
fallback["new-class.toml"] = {"kind": "class", "match": {"platform": "ios", "gpu_family": [8, 0]},
                             "network": {"full_rate_players": 64}}
assert profile_check.check_full_rate_order(fallback, fallback_catalog) == []
fallback["new-class.toml"]["network"]["full_rate_players"] = 16
assert len(profile_check.check_full_rate_order(fallback, fallback_catalog)) == 1

# Malformed catalog fields remain the catalog validator's errors, rather than crashing this rule.
for malformed in ({"hardware": {}}, {"hardware": [None]},
                  {"hardware": [{"tier": 1, "platform": "ios", "models": None}]},
                  {"hardware": [{"tier": 1, "platform": "ios", "models": [42]}]}):
    assert profile_check.check_full_rate_order(fallback, malformed) == []

# the encode thread reaches profiles only as display.encode_thread, whose "thread" leaves frames in flight to the
# adaptive rule; debug.encode_thread is a measurement override, and with it a fixed one frame in flight once held an
# iPad Air 4 at 30 frames a second where two showed 60 (frame_pacer_adapt.h)
assert "debug.encode_thread" not in KEYS, "debug.encode_thread must not be a profile key: use display.encode_thread"

# The shader library follows the same catalog order rule as the full-rate threshold, through the shared check.
def library_profile(identity, value):
    return {"kind": "model", "match": {"platform": "ios", "models": [identity]}, "display": {"shader_library": value}}


library_catalog = {"hardware": [
    {"platform": "ios", "models": ["iPhone12,1"], "tier": 120, "gpu_family": 6},
    {"platform": "ios", "models": ["iPhone13,1"], "tier": 130, "gpu_family": 7},
    {"platform": "ios", "models": ["iPad8,1"], "tier": 1080, "gpu_family": 5},
]}
library = {"a13.toml": library_profile("iPhone12,1", True), "a14.toml": library_profile("iPhone13,1", False),
           "a12x.toml": library_profile("iPad8,1", True)}
errors = profile_check.check_shader_library_order(library, library_catalog)
assert len(errors) == 1 and "a14.toml" in errors[0] and "a13.toml" in errors[0], errors
assert errors[0] in profile_check.check_set({**whole, **library}, library_catalog)
library["a14.toml"]["display"]["shader_library"] = True
assert profile_check.check_shader_library_order(library, library_catalog) == []
# Off below on in one line is the intended shape; the iPad line is ordered separately from the iPhone line.
library["a13.toml"]["display"]["shader_library"] = False
assert profile_check.check_shader_library_order(library, library_catalog) == []
# A model without the key takes its class's value for the entry's GPU family.
del library["a14.toml"]["display"]
library["a13.toml"]["display"]["shader_library"] = True
library["old.toml"] = {"kind": "class", "match": {"platform": "ios", "gpu_family": [1, 6]},
                       "display": {"shader_library": True}}
library["new.toml"] = {"kind": "class", "match": {"platform": "ios", "gpu_family": [7, 0]},
                       "display": {"shader_library": False}}
assert len(profile_check.check_shader_library_order(library, library_catalog)) == 1
library["new.toml"]["display"]["shader_library"] = True
assert profile_check.check_shader_library_order(library, library_catalog) == []
# The line and class helpers behind both rules.
assert profile_check.catalog_lines({"platform": "ios", "models": ["iPad8,1", "iPhone12,1"]}) == {
    ("ios", "iPad"), ("ios", "iPhone")}
assert profile_check.catalog_lines({"platform": "mac", "chips": ["Apple M4"]}) == {("mac", "Mac")}
assert profile_check.class_for(library, "ios", 9) is library["new.toml"]
assert profile_check.class_for(library, "tvos", 9) is None

# Every device resolves display.shader_library from the shipped profiles rather than the built-in default: each class
# sets it, so any model or catalog-inherited source lands on an explicit value. The A14 (Apple7) and newer take it;
# the A10X, measured slower with it, stays off. check_set already enforces that no line turns it off again.
LIBRARY_GPU_FAMILY = 7  # Apple7 is the A14
LIBRARY_MEASURED_SLOWER = ("ipad-pro-12-9-2nd", "apple-tv-4k-1st")  # the A10X in an iPad and an Apple TV


def shipped_shader_library():
    """{catalog id: resolved value}, walking each product line in tier order.

    An entry without its own profile takes the nearest profiled source at or below its tier in the same line, as
    inheritance does, or else its class; envelopes are not checked here (profile_check's set checks cover them).
    """
    tables = {path.name: profile_check.load_toml(path) for path in profile_check.PROFILES.glob("*.toml")
              if path.stem != "TEMPLATE"}
    for file, table in tables.items():
        if table["kind"] == "class":
            assert "shader_library" in table.get("display", {}), f"{file}: display.shader_library is not set"
    hardware = profile_check.load_toml(profile_check.PROFILES / "hardware/catalog.toml")["hardware"]
    resolved = {}
    for line in sorted({line for entry in hardware for line in profile_check.catalog_lines(entry)}):
        source = None
        for entry in sorted((entry for entry in hardware if type(entry.get("tier")) is int
                             and line in profile_check.catalog_lines(entry)), key=lambda entry: entry["tier"]):
            own = set(profile_check.profiled_setting(tables, entry, "display", "shader_library").values())
            assert len(own) <= 1, f"{entry['id']}: its models resolve display.shader_library differently"
            if own:
                source = own.pop()
            elif source is None:
                source = profile_check.class_for(tables, entry["platform"], entry.get("gpu_family"))["display"][
                    "shader_library"]
            resolved[entry["id"]] = (entry, source)
    return resolved


resolved = shipped_shader_library()
for identity, (entry, value) in resolved.items():
    if entry.get("gpu_family", 0) >= LIBRARY_GPU_FAMILY:
        assert value, f"{identity} (Apple{entry['gpu_family']}) resolves display.shader_library off; A14 and newer take it"
for identity in LIBRARY_MEASURED_SLOWER:
    assert not resolved[identity][1], f"{identity}: the A10X measured slower with the library"

print("PASS: profile_check.py validates settings, evidence, scene coverage and catalog order")
