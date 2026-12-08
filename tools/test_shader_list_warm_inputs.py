"""Every input a map's shader list warm-up reads says what happens when it changes during the level.

The bug class: a form derived once at warm-up from a setting or state that can change while the map is played. The
warm-up builds a map's pipelines once, at its load. Whatever it reads to decide which forms to build (a setting,
the stereo mode, the host's HDR gate) either cannot change before the map ends, or is built for every value it can
take, or is a gap somebody wrote down. Entering VR in mid-level was the first one found: the HUD layer's forms
were built for the mode at the warm-up alone.

This test walks the functions the warm-up reaches in port/linux/src/d3d8_device.c and collects every setting they
read and every stereo, platform and host call they make. Each has a row in INPUTS with one of these answers:

  FIXED    cannot change while the map is played; the row says what holds it
  EVERY    built for every value it can take in play; the row names the function that says the values
  GAP      read as it is at the warm-up, and a change in play compiles at a draw; a known gap
  NO_FORM  chooses no form: whether or where a list is read, a uniform's value, or a call that does the work

A read with no row fails, so the next input is not added the old way without an answer. A row nothing reads fails
too. What the device is (device_capabilities, shader_dialect, device.gl_ready) is the same for the whole run and
is not listed.
"""
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import source as probe_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEVICE = ROOT / "port/linux/src/d3d8_device.c"
STEREO = ROOT / "port/linux/game/stereo.c"

ROOT_FUNCTION = "shader_list_warm_lists"
# where the walk stops: these take a form already chosen and parse, compile, remember or record it
BUILDERS = {
    "fragment_shader_get", "vertex_shader_compile", "shader_list_pixel", "shader_list_pixel_key", "shader_list_program",
    "shader_list_pipeline_read", "shader_list_shared_read", "shader_list_warm_remember", "shader_list_soft_mode",
    "lighting_key_fill", "hud_layer_blend_form", "hex_bytes", "hash64",
}
# a predicate handed to this function is asked for every mode the map can be played in
EVERY_MODE = "stereo_reachable_any"
GRAPHICS_MODE_READ = "config_boolean_in_graphics_mode"

FIXED, EVERY, GAP, NO_FORM = "fixed", "every", "gap", "no form"

# input -> (answer, what holds it / which function says the values / what the gap is)
INPUTS = {
    # settings a graphics mode replaces: built when any mode that can turn them on has them on
    "display.per_pixel_lighting": (EVERY, GRAPHICS_MODE_READ),
    "display.soft_particles": (EVERY, GRAPHICS_MODE_READ),
    "display.ambient_occlusion": (EVERY, GRAPHICS_MODE_READ),
    # the stereo mode: every mode the map can be played in, from the one function that says them
    "halo_stereo_modes_reachable": (EVERY, "halo_stereo_modes_reachable"),
    "halo_stereo_frame": (EVERY, "halo_stereo_modes_reachable"),
    # settings read as they are at the warm-up
    "display.traced_shadows": (GAP, "turned on in mid-level, each object shadow's traced form compiles at its first draw"),
    "display.traced_lights": (GAP, "turned on in mid-level, each dynamic light's traced form compiles at its first draw"),
    "display.point_light_highlight": (GAP, "a change in mid-level asks for lit forms with another highlight count"),
    "display.point_light_limit": (GAP, "a change in mid-level asks for lit forms with another light count"),
    "display.hdr": (GAP, "HDR light sources' forms are built for the setting at the warm-up"),
    "display.hdr_capable": (GAP, "as display.hdr"),
    "display.scene_precision": (GAP, "HDR light sources' forms are built for the scene's precision at the warm-up"),
    "debug.scene_format": (GAP, "as display.scene_precision; a developer's setting"),
    "debug.hdr_lamps": (GAP, "the knob chord turns lamps on in play; a developer's setting"),
    "host_hdr_output": (GAP, "read as it is at the warm-up; the level latches it at its first frame (hdr_gate_latch), "
                             "so a display connected between the two opens HDR with no forms built"),
    "host_traced_shadows_ready": (FIXED, "only ever turns off in a run (a failed allocation), and off needs no form"),
    "debug.traced_shadows_any_gpu": (FIXED, "a developer's setting read with the device's answer above"),
    # what chooses no form
    "debug.shader_list_warm": (NO_FORM, "whether lists are warmed at all"),
    "debug.gpu_dump_shaders": (NO_FORM, "a run that dumps its shaders warms nothing"),
    "debug.shader_list_record": (NO_FORM, "where this device's own record is read from"),
    "debug.hdr_gain": (NO_FORM, "a uniform's value"),
    "host_hdr_limit": (NO_FORM, "a uniform's value"),
    "host_ssao_apply": (NO_FORM, "prepares the ambient occlusion program"),
    "host_soft_depth_prepare": (NO_FORM, "prepares the soft particle program"),
}

SETTING = re.compile(r'\b(config_\w+)\(\s*"([^"]+)"')
STATE = re.compile(r"\b(halo_stereo_\w+|halo_host_\w+|host_\w+)\s*\(")


def reached():
    """name -> body of every function the warm-up reaches, builders left out; predicates handed to EVERY_MODE too"""
    text = probe_source.read(DEVICE)
    found, frontier = {}, [ROOT_FUNCTION]
    while frontier:
        name = frontier.pop()
        if name in found or name in BUILDERS or not probe_source.defined_in(text, name):
            continue
        found[name] = probe_source.reach_in(text, name, depth=0)[name]
        frontier += probe_source.called_names(found[name])
        frontier += re.findall(EVERY_MODE + r"\((\w+)\)", found[name])
    return found


def reads(bodies):
    """input -> [(function that reads it, how)]"""
    result = {}
    for name, body in bodies.items():
        for how, key in SETTING.findall(body):
            result.setdefault(key, []).append((name, how))
        for call in STATE.findall(body):
            result.setdefault(call, []).append((name, call))
    return result


def test_every_input_the_warm_up_reads_has_an_answer():
    found = reads(reached())
    unlisted = sorted(set(found) - set(INPUTS))
    assert not unlisted, (
        "the shader list warm-up reads inputs with no row in INPUTS (say what happens when each changes during the "
        "level): " + ", ".join(f"{key} in {found[key][0][0]}" for key in unlisted))
    stale = sorted(set(INPUTS) - set(found))
    assert not stale, "INPUTS lists what the warm-up no longer reads: " + ", ".join(stale)


def test_what_is_built_for_every_value_asks_the_function_that_says_the_values():
    bodies = reached()
    found = reads(bodies)
    for key, (answer, how) in INPUTS.items():
        if answer != EVERY:
            continue
        if how == GRAPHICS_MODE_READ:
            # every read of the setting names the graphics mode it asks about: never the live value
            wrong = [name for name, read in found[key] if read != GRAPHICS_MODE_READ]
            assert not wrong, f"{key} is read as it is now in {wrong}; ask {GRAPHICS_MODE_READ} for each mode"
        else:
            assert any(how in body for body in bodies.values()), f"{key}: nothing the warm-up reaches asks {how}"


def test_the_warm_up_never_reads_the_last_frames_stereo_mode():
    # the frame's mode is the last frame's, and "off" before any frame: the warm-up's rules take the mode as an
    # argument from the modes the map can be played in, and read only the frame's eyes from the frame itself
    for name, body in reached().items():
        assert not re.search(r"->\s*mode\b|\bhalo_stereo_mode_expected\b|\bhalo_host_visionos\b", body), (
            f"{name} is reached by the shader list warm-up and reads the stereo mode or the platform itself; ask "
            f"halo_stereo_modes_reachable through {EVERY_MODE}")
    # and the modes come from stereo.c, where the entered state and the platform's rule are
    reachable = probe_source.body(STEREO, "halo_stereo_modes_reachable")
    assert "stereo_can_enter" in probe_source.called_names(reachable)
    assert "halo_host_visionos" in probe_source.called_names(probe_source.body(STEREO, "stereo_can_enter"))
    assert "halo_stereo_mode_entered" in probe_source.called_names(reachable)


def test_a_rule_about_the_mode_is_the_draws_own():
    # one predicate per rule, asked with the frame's mode at a draw and with each reachable mode at the warm-up
    text = probe_source.read(DEVICE)
    for possible, at_draw, at_warm_up in (("soft_particles_possible", "soft_particles_enabled", "soft_particles_expected"),
                                          ("traced_shadows_possible", "traced_shadows_wanted", "traced_shadows_expected")):
        assert possible in probe_source.called_names(probe_source.body_in(text, at_draw)), at_draw
        assert re.search(EVERY_MODE + r"\(" + possible + r"\)", probe_source.body_in(text, at_warm_up)), at_warm_up


def test_a_new_read_fails():
    # the test's own check: a setting read the old way in the warm-up is caught
    text = probe_source.read(DEVICE)
    marker = "\tBOOL traced = traced_shadows_expected();\n"
    changed = probe_source.mutated(text, marker, marker + '\tBOOL bloom = config_boolean("display.bloom_forms");\n')
    body = probe_source.reach_in(changed, "shader_list_warm_role_forms", depth=0)["shader_list_warm_role_forms"]
    assert "display.bloom_forms" in reads({"shader_list_warm_role_forms": body})
    assert "display.bloom_forms" not in INPUTS
