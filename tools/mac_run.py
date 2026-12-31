#!/usr/bin/env python3
"""Run the game on this Mac, and compare runs. `run` uses the Mac Catalyst runner (a test host with OpenGL ES and
Metal) unless `--runner appkit` (the AppKit app players get, Metal only) or `--runner ipad` (the iPad build as a
"Designed for iPad" app) is named; `--runner catalyst` names it (`native` is its old name).

For the iPad runner: macOS launches an iPad app only if Xcode installed it. It also kills the app
that port/ios's CMake project builds ("Code Signature Invalid"), although the
same executable runs when a plain Xcode project signs it. So `run` generates a
small wrapper project around the CMake-built VISR executable and Info.plist,
installs and launches it through Xcode with the debugger off (memory_watch.c
write-protects pages and expects their faults, which would stop a debugger),
waits for the game to quit (debug.exit_after), and copies the logs,
screenshots and shader files out of the app's container. `compare` checks two
such result folders against each other.

`run --simulator UDID` runs a simulator build (an iOS or visionOS simulator app,
tools/ios_build.py --simulator) in that simulator instead, with the same
config.toml, init.txt and result folders, so its runs compare with the Mac's.

`run --runner catalyst` runs the Mac Catalyst test host (tools/ios_build.py --mac) and `run --runner appkit` the
AppKit app (tools/macos_build.py --data-packs off): no Xcode, no device registration, started with `open` on a
persistent data folder per host (both runners share it), with the display pinned to what the iPad runner sees, so
their results compare with the iPad runner's and with each other's. Only the Catalyst runner has OpenGL ES.
"""

import argparse
import datetime
import difflib
import hashlib
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark_routes  # noqa: E402
import set_check  # noqa: E402

# a debug.gpu_stats summary (d3d8_device.c), after platform_log's prefix
STATS = re.compile(r"frame \d+: (.*)$")
# the GL call total at the end of a debug.gpu_stats summary
GL_CALLS = re.compile(r",? \d+ GL calls$")
# the immediate-draw count in a summary, which debug.immediate_merge lowers on purpose
IMMEDIATE_DRAWS = re.compile(r"\d+ immediate, ")
# what a backend reports it can do (gpu_gl.c, gpu_metal.m)
CAPABILITIES = re.compile(r"GPU capabilities: (.*)$")
# the capabilities Metal has and Apple's OpenGL ES lacks, so a GL run and a Metal run report them differently:
# they decide how the front end uploads vertex colors, indices and textures, not what is drawn
BACKEND_CAPABILITIES = re.compile(r"(?:vertex BGRA|base vertex|ASTC) \d+(?:, )?")
# the upload totals in a debug.gpu_stats summary, which follow those capabilities
UPLOAD_BYTES = re.compile(r"\d+ KB mirrored, \d+ KB streamed(?:, )?")
# a translated shader's source (.glsl or .metal) and the inputs it was translated from
SHADER_SOURCES = ("*.glsl", "*.metal")
SHADER_INPUTS = ("*.vsh", "*.key")


def coalesce_tables(lines):
    """config.toml lines with each table's repeated headers folded into its first: TOML rejects a table
    defined twice, and the game then ignores the whole file"""
    preamble, order, bodies, current = [], [], {}, None
    for line in lines:
        if line.startswith("[") and line.rstrip().endswith("]"):
            current = line.strip()
            if current not in bodies:
                order.append(current)
                bodies[current] = []
            continue
        (preamble if current is None else bodies[current]).append(line)
    # a key set twice in one table is invalid too; the first (the one merge_config updates) wins
    out = list(preamble)
    for header in order:
        out.append(header)
        keys = set()
        for line in bodies[header]:
            match = re.match(r"^([A-Za-z0-9_]+)\s*=", line)
            if match:
                if match.group(1) in keys:
                    continue
                keys.add(match.group(1))
            out.append(line)
    return out


def toml_value(text):
    """a --set value as TOML: numbers, booleans, quoted strings, arrays and tables pass through,
    anything else (metal, off, an empty value) is a bare string and gets quoted"""
    text = text.strip()
    if text in ("true", "false") or text[:1] in ('"', "'", "[", "{"):
        return text
    try:
        float(text)
        return text
    except ValueError:
        pass
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def merge_config(text, settings):
    """config.toml text with each dotted key in settings set to its raw TOML value"""
    lines = coalesce_tables(text.splitlines())
    for dotted, value in settings.items():
        section, key = dotted.split(".", 1)
        header = f"[{section}]"
        if header not in lines:
            lines += [header, f"{key} = {value}"]
            continue
        start = lines.index(header)
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
        pattern = re.compile(rf"^{re.escape(key)}\s*=")
        for index in range(start + 1, end):
            if pattern.match(lines[index]):
                lines[index] = f"{key} = {value}"
                break
        else:
            insert = end
            while insert > start + 1 and not lines[insert - 1].strip():
                insert -= 1
            lines.insert(insert, f"{key} = {value}")
    return "\n".join(lines) + "\n"


def chosen_origins(old, keys):
    """config.origins text (port/linux/src/port_config.c) with each dotted key in keys marked chosen: a value a
    run writes into config.toml is in force whatever a device profile says, including one equal to a default,
    which the game would otherwise take for a default it wrote and let the profile move"""
    kept = [line for line in old.splitlines() if line.split("\t", 1)[0] not in keys]
    return "".join(f"{line}\n" for line in kept + [f"{key}\tchosen" for key in sorted(keys)])


# what port_config.c defaults these to: a run that doesn't --set one gets
# the default, not whatever an earlier run's --set left in config.toml
DEFAULTS = {
    "debug.dynamic_resolution_shadow": "false",
    "display.allow_portrait": "false",
    "display.dynamic_resolution": "false",
    "display.dynamic_resolution_floor": "540",
    "display.screen_width": "0",
    "display.render_height": "0",
    "display.vsync": "true",
    "display.renderer": '"gl"',  # (not the default, Metal: the OpenGL records check-metal compares with)
    "display.anisotropic_filtering": "1",
    "display.interpolation": '"auto"',  # (the testing override of smooth motion, which is automatic: a --set "off" must not carry on)
    "display.shadow_map_size": "128",
    "display.dynamic_light_limit": "0",
    "display.specular_light_limit": "0",
    "display.shadow_minimum_size": "0",
    "display.effect_resolution": '"xbox"',
    "display.effect_limits": '"raised"',
    "display.scene_precision": "8",
    "display.traced_shadows": "false",
    "display.traced_lights": "0",
    "display.flashlight_shadows": "0",
    "display.hdr_capable": "false",
    "display.compressed_textures": "false",
    "debug.texture_astc": '"off"',
    "debug.texture_astc_sync": "false",
    "display.frame_pacing": '"off"',
    "display.frame_rate": '"display"',
    "display.frames_in_flight_at_30": '""',
    "display.late_start": '""',
    "display.late_start_rate": "60",
    "display.encode_thread": '"off"',
    # (a runner run sets debug.exit_after, so "auto" compiles at each first draw, as before)
    "display.async_shaders": '"auto"',
    "display.movies": '"auto"',
    "display.render_scale": "1.0",
    "display.upscaler": '"bilinear"',
    "display.native_hud": "true",
    "display.high_res_hud": "true",
    "display.high_res_text": "true",
    "display.upscaled_textures": "true",
    "display.anti_aliasing": '"off"',  # the recorded references have no smoothing pass
    "display.upscaled_textures_memory": "0",
    "display.immersive": "false",
    "display.model_lod": '"auto"',  # the recorded references were made with the original LOD
    "display.lod_scale": "1.0",
    "display.theater_width": "60.0",
    "display.theater_distance": "4.0",
    "display.theater_environment": '"passthrough"',
    "display.stereo": '"off"',
    "display.frame_repeat": "0",
    "display.film_depth_share": "0.25",
    "display.film_convergence": "1.75",
    "display.screen_depth_share": "0.3",
    "display.screen_convergence": "1.0",
    "display.screen_framing": '"band"',
    "display.stereo_vehicle_screen": "false",
    "display.hud_corner_across": "28.0",
    "display.hud_corner_up": "20.0",
    "display.hud_tracker_down": "22.0",
    "display.hud_messages_up": "12.0",
    "display.hud_scale": "1.0",
    "display.hud_distance": "2.0",
    "display.hud_depth": "true",
    "display.hud_depth_share": "0.85",
    "display.hud_depth_floor": "0.3",
    "display.hud_depth_pull_in": "0.1",
    "display.hud_depth_relax": "1.0",
    "display.hud_depth_relax_delay": "0.5",
    "display.hud_resolution": "1.0",
    "display.foveation": "true",
    "input.aim_loss_grace": "0.5",
    "display.texture_idle_seconds": "60.0",
    "display.clutter_distance": "0.0",
    "network.player_capacity": "0",
    "network.full_rate_players": "0",
    "display.render_quality": "0.6",
    "display.first_person_body": "true",
    "display.first_person_legs": "false",
    "display.first_person_legs_seat_shift": "1.0",
    "display.first_person_body_offset": "0.08",
    "display.first_person_body_seats": "true",
    "display.first_person_body_seat_offset": "0.0",
    "display.weapon_offset_down": "0.0",
    "display.weapon_offset_back": "0.0",
    "display.eye_height_offset": "0.0",
    "display.seat_look_fade": "true",
    "display.seat_look_fade_start": "5.0",
    "display.seat_look_fade_black": "45.0",
    "display.seat_look_fade_blur": "true",
    "display.pod_look_fade_start": "15.0",
    "display.pod_look_fade_end": "70.0",
    "display.pod_look_fade_dim": "0.85",
    "input.turn": '"snap"',
    "input.snap_angle": "30.0",
    "input.smooth_turn_speed": "120.0",
    "input.comfort_vignette": "false",
    "network.address": '""',
    "network.broadcast": '""',
    "network.online": "false",
    "network.online_ask": "false",
    "network.lan_broadcast": '"auto"',
    "debug.link_consent_answer": '""',
    "input.stick_dead_zone": "0.27",
    "debug.null_renderer": "false",
    "debug.gl_debug": "false",
    "debug.render_validation": '"log"',
    "debug.render_validation_allow": '""',
    "debug.render_capture": '""',
    "debug.render_capture_frames": '""',
    "debug.metal_state_cache": "true",
    "debug.metal_specialize": "true",
    "display.shader_library": "false",
    "display.turn_warp_mesh": "0",
    "display.turn_warp_rung": "0",
    "debug.metal_vertex_bgra": "true",
    "debug.metal_base_vertex": "true",
    "debug.metal_pipeline_archive": "false",
    "debug.shader_list_warm": "true",
    "debug.shader_list_record": '"shader-lists-missed"',
    "debug.fixed_timestep": "false",
    "debug.sim_digest": "false",
    "debug.side_by_side_screen": "false",
    "debug.screen_lean": "0.0",
    "debug.side_by_side_tangents": '""',
    "debug.input_record": '""',
    "debug.input_replay": '""',
    "debug.benchmark": "false",
    "debug.benchmark_lip_sync": "false",
    "debug.benchmark_suite": '""',
    "debug.gpu_stats": "false",
    "debug.gpu_trace_frame": "-1",
    "debug.gpu_trace_constants": "false",
    "debug.gpu_skip_vertex_shaders": '""',
    "debug.gpu_shader_replay_dialect": '""',
    "debug.gpu_debug_expression": '""',
    "debug.gpu_debug_texture0": "false",
    "debug.gpu_debug_flat": "false",
    "debug.texture_dump_directory": '""',
    "debug.texture_override_directory": '""',
    "debug.texture_compare_directory": '""',
    "debug.upscaled_textures_toggle": "false",
    "debug.upscaled_textures_toggle_every": "0",
    "debug.texture_override_name": '""',
    "debug.texture_compare_name": '""',
    "debug.texture_log": "false",
    "debug.texture_no_cache": "false",
    "debug.texture_replacement_stats": "false",
    "debug.terminal_on_screen": "false",
    "debug.render_scale_dpad": "false",
    "debug.render_scale_sweep": "0",
    "debug.knob_at": '""',
    "debug.sense_tuning_chord": "false",
    "debug.foveation_eye_passes": "true",
    "debug.rate_map_test": "false",
    "debug.network_test": '""',
    "debug.network_test_start": "15.0",
    "debug.network_test_players": "1",
    "debug.network_test_seed": "0",
    "debug.network_test_kill": "0.0",
    "debug.network_test_score": "0",
    "debug.network_test_shoot": "0.0",
    "debug.network_test_vehicle": "0.0",
    "debug.network_test_pickup": "0.0",
    "debug.network_test_pickup_weapon": '""',
    "debug.network_test_weapon": '""',
    "debug.coop_census": "0.0",
    "debug.network_latency": "0.0",
    "debug.network_loss": "0.0",
    # ("auto" is off in a runner run, which sets debug.exit_after)
    "game.loading_screen": '"auto"',
    "game.loading_screen_seconds": "1.5",
    "debug.telnet_console": "false",
    "debug.telnet_console_port": "2323",
    "debug.test_input": '""',
    "debug.update_answer": '""',
    "debug.hidden_window": "false",
    "debug.fixed_timestep_paced": "false",
    "debug.frame_trace": "false",
    "debug.pose_snap_whole": "false",
    "debug.camera_step_alone": "false",
    "debug.frame_counter": "false",
    "debug.test_extra_scene": "false",
    "debug.test_theater_reopen": "false",
    "debug.test_theater_first": "900",
    "debug.gpu_flush_draws": "-1",
}


# debug.screenshot_clock's default: shots counted and named by presented frame (port/linux/src/screenshot_schedule.h)
SCREENSHOT_CLOCK_DEFAULT = "frames"


def reset_settings(documents, screenshot_every, dump_shaders, replay, screenshot_clock=SCREENSHOT_CLOCK_DEFAULT):
    """the settings of a run before its --set ones: requested outputs go into
    runner/, the rest are off, and everything else is at its default"""
    runner = Path(documents) / "runner"
    return {
        **DEFAULTS,
        "debug.screenshot_every": str(screenshot_every),
        "debug.screenshot_clock": f'"{screenshot_clock}"',
        "debug.screenshot_directory": f'"{runner}/shots"' if screenshot_every else '""',
        "debug.gpu_dump_shaders": f'"{runner}/shaders"' if dump_shaders else '""',
        "debug.gpu_shader_replay": f'"{runner}/replay"' if replay else '""',
    }


def find_container(root, bundle_id):
    """the Data/Documents folder of the container macOS made for bundle_id, or None"""
    for metadata in sorted(Path(root).glob("*/.com.apple.containermanagerd.metadata.plist")):
        try:
            with metadata.open("rb") as file:
                identifier = plistlib.load(file).get("MCMMetadataIdentifier")
        except (OSError, plistlib.InvalidFileException):
            continue
        if identifier == bundle_id:
            return metadata.parent / "Data/Documents"
    return None


def read_bmp(data):
    """(width, height, BGRA rows) of a 32-bit BMP as write_screenshot (d3d8_device.c) writes it"""
    if len(data) < 30 or data[:2] != b"BM":
        raise ValueError("not a BMP")
    (offset,) = struct.unpack_from("<I", data, 10)
    width, height = struct.unpack_from("<ii", data, 18)
    (bits,) = struct.unpack_from("<H", data, 28)
    if bits != 32:
        raise ValueError(f"{bits}-bit BMP; expected 32")
    height = abs(height)
    if len(data) < offset + width * height * 4:
        raise ValueError(f"truncated: {len(data)} bytes")
    return width, height, data[offset:offset + width * height * 4]


def read_png(data):
    """(width, height, BGRA rows) of an 8-bit RGB or RGBA PNG, as png_write.h writes it (alpha opaque for RGB)"""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    position, header, compressed = 8, None, []
    while position + 8 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, position)
        body = data[position + 8:position + 8 + length]
        if len(body) < length:
            raise ValueError(f"truncated: {len(data)} bytes")
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            compressed.append(body)
        elif kind == b"IEND":
            break
        position += 12 + length
    if header is None:
        raise ValueError("no IHDR")
    width, height, depth, color, _, _, interlace = header
    if depth != 8 or color not in (2, 6) or interlace:
        raise ValueError(f"depth {depth}, color type {color}, interlace {interlace}; expected 8-bit RGB or RGBA")
    try:
        raw = zlib.decompress(b"".join(compressed))
    except zlib.error as error:
        raise ValueError(f"truncated: {error}")
    channels = 3 if color == 2 else 4
    stride = width * channels
    if len(raw) < (stride + 1) * height:
        raise ValueError(f"truncated: {len(data)} bytes")
    rows, previous = [], bytearray(stride)
    for y in range(height):
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        kind = raw[y * (stride + 1)]
        if kind == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 255
        elif kind == 2:
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 255
        elif kind == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b, c = previous[i], previous[i - channels] if i >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif kind:
            raise ValueError(f"filter {kind}")
        previous = line
        out = bytearray(width * 4)
        out[0::4], out[1::4], out[2::4] = line[2::channels], line[1::channels], line[0::channels]
        out[3::4] = line[3::4] if channels == 4 else b"\xff" * width
        rows.append(bytes(out))
    return width, height, b"".join(rows)


def read_image(data):
    """(width, height, BGRA rows) of a screenshot, a PNG or a 32-bit BMP (older baselines)"""
    return read_png(data) if data[:4] == b"\x89PNG" else read_bmp(data)


def region_pixels(width, height, region):
    """the pixel box (left, top, right, bottom) of region, fractions (x0, y0, x1, y1) of a
    width x height frame from its top left; the whole frame without one"""
    if region is None:
        return 0, 0, width, height
    x0, y0, x1, y1 = region
    return (round(x0 * width), round(y0 * height), round(x1 * width), round(y1 * height))


def bmp_difference(a, b, channel_tolerance=0, region=None):
    """(pixels whose color differs by more than channel_tolerance in some channel,
    largest channel difference, (x, y) of the first pixel that difference is at, or
    None); alpha is ignored, since write_screenshot forces it opaque. With region
    (fractions x0, y0, x1, y1 from the top left: write_screenshot's rows are top
    down), only the pixels inside it count"""
    width_a, height_a, pixels_a = read_image(a)
    width_b, height_b, pixels_b = read_image(b)
    if (width_a, height_a) != (width_b, height_b):
        return max(width_a * height_a, width_b * height_b), 255, None
    if pixels_a == pixels_b:
        return 0, 0, None
    left, top, right, bottom = region_pixels(width_a, height_a, region)
    differing = largest = 0
    where = None
    row = width_a * 4
    for start in range(top * row, bottom * row, row):
        line_a, line_b = pixels_a[start:start + row], pixels_b[start:start + row]
        if line_a == line_b:
            continue
        for pixel in range(left * 4, right * 4, 4):
            delta = max(abs(line_a[pixel + channel] - line_b[pixel + channel]) for channel in range(3))
            if delta > channel_tolerance:
                differing += 1
            if delta > largest:
                largest, where = delta, (pixel // 4, start // row)
    return differing, largest, where


def bmp_pixels(data, region=None):
    """the pixel count of a BMP, or of region in it (region_pixels)"""
    width, height, _ = read_image(data)
    left, top, right, bottom = region_pixels(width, height, region)
    return max(right - left, 0) * max(bottom - top, 0)


def parse_region(text):
    """--region's X0,Y0,X1,Y1: fractions of a frame from its top left, with X0 < X1 and Y0 < Y1"""
    try:
        values = tuple(float(part) for part in text.split(","))
    except ValueError:
        values = ()
    if len(values) != 4 or not all(0.0 <= value <= 1.0 for value in values) or \
            values[0] >= values[2] or values[1] >= values[3]:
        raise argparse.ArgumentTypeError(f"{text!r} is not X0,Y0,X1,Y1 with 0 <= X0 < X1 <= 1 and 0 <= Y0 < Y1 <= 1")
    return values


def stats_lines(log):
    """the debug.gpu_stats summaries in a log, without their frame numbers"""
    return [match.group(1) for match in map(STATS.search, log.splitlines()) if match]


def _files(folder, pattern):
    return {path.name: path for path in folder.glob(pattern)} if folder.is_dir() else {}


def _shots(folder):
    """a folder's screenshots by stem, so a PNG compares with an older run's BMP of the same frame"""
    shots = {path.stem: path for path in _files(folder, "*.bmp").values()}
    shots.update({path.stem: path for path in _files(folder, "*.png").values()})
    return shots


def _shader_files(folder, patterns):
    files = {}
    for pattern in patterns:
        files.update(_files(folder, pattern))
    return files


def _compare_files(problems, folder, a, b, files_a, files_b, contents):
    for name in sorted(files_a.keys() ^ files_b.keys()):
        problems.append(f"{folder}/{name} only in {a if name in files_a else b}")
    if contents:
        for name in sorted(files_a.keys() & files_b.keys()):
            if files_a[name].read_bytes() != files_b[name].read_bytes():
                problems.append(f"{folder}/{name} differs")


def capability_lines(log):
    """the GPU capability lines in a log"""
    return [match.group(1) for match in map(CAPABILITIES.search, log.splitlines()) if match]


# The log lines that name a run's inputs and environment, which the iPad and native runners must print
# identically (the native runner's parity runs): the guest image, the display the guest is told, the
# render size, the GL implementation and the entry points it lacks, the
# capabilities, the audio device, and a shader replay's verdict. "display pinned" is the native runner's
# own and is not compared.
INPUT_LINES = re.compile(
    r"(guest image sha256 [0-9a-f]{64}"
    r"|guest display: .*"
    r"|screen: .* drawn at .*"
    r"|OpenGL ES \d+\.\d+: .*"
    r"|OpenGL function \S+ is unavailable"
    r"|OpenGL .* on .*"
    r"|Metal on .*"
    r"|GPU capabilities: .*"
    r"|audio device: .*"
    r"|audio output active: .*"
    r"|shader replay: .*)$")
# the lines every game run's log must have, under either runner and either renderer: a pair of logs that
# both lack one would otherwise compare equal on that point
REQUIRED_INPUTS = {
    "the guest's SHA-256": re.compile(r"^guest image sha256 "),
    "the guest's display": re.compile(r"^guest display: "),
    "the renderer": re.compile(r"^(OpenGL .* on |Metal on )"),
    "the GPU capabilities": re.compile(r"^GPU capabilities: "),
    "the audio device": re.compile(r"^audio device: "),
}
# a path into a run's own data folder in config.toml, which differs between the runners
RUNNER_PATH = re.compile(r'^"[^"]*/runner(/|")')


def input_lines(log):
    """the lines of a log that name the run's inputs (INPUT_LINES), in order"""
    return [match.group(1) for match in map(INPUT_LINES.search, log.splitlines()) if match]


def config_settings(text):
    """{"section.key": raw value} of a config.toml as prepare writes it, with paths into the run's
    data folder written as $DATA, so two runners' files compare by their settings"""
    settings, section = {}, ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        key, _, value = line.partition("=")
        settings[f"{section}.{key.strip()}"] = RUNNER_PATH.sub(r'"$DATA/runner\1', value.strip())
    return settings


def compare_inputs(a, b):
    """the differences between what two result folders' runs were given (empty: none): the
    INPUT_LINES of their logs, in order, and their config.toml settings"""
    a, b = Path(a), Path(b)
    problems = [f"{folder / name} missing" for folder in (a, b) for name in ("stderr.log", "config.toml")
                if not (folder / name).is_file()]
    if problems:
        return problems
    lines_a, lines_b = (input_lines((folder / "stderr.log").read_text(errors="replace")) for folder in (a, b))
    for folder, lines in ((a, lines_a), (b, lines_b)):
        for what, pattern in REQUIRED_INPUTS.items():
            if not any(pattern.search(line) for line in lines):
                problems.append(f"{folder}/stderr.log does not name {what}")
    if not lines_a and not lines_b:
        problems.append(f"{a}/stderr.log and {b}/stderr.log name none of the run's inputs")
    elif lines_a != lines_b:
        diff = difflib.unified_diff(lines_a, lines_b, str(a), str(b), lineterm="", n=0)
        problems.append("log lines differ:\n  " + "\n  ".join(list(diff)[2:]))
    config_a, config_b = (config_settings((folder / "config.toml").read_text()) for folder in (a, b))
    for key in sorted(config_a.keys() | config_b.keys()):
        if config_a.get(key) != config_b.get(key):
            problems.append(f"config.toml {key}: {config_a.get(key)} against {config_b.get(key)}")
    return problems


def compare(a, b, tolerance=0, ignore_gl_calls=False, channel_tolerance=0, fraction=0.0, across_backends=False,
            region=None, ignore_immediate_draws=False):
    """the differences between two result folders (empty: they match). A pixel
    differs when a channel differs by more than channel_tolerance, and a frame
    matches when no more than tolerance pixels, or fraction of its pixels,
    differ. With region (fractions x0, y0, x1, y1 of each frame from its top
    left) only the pixels inside it are compared, and fraction is of those. With ignore_gl_calls the gpu_stats lines are compared without their
    GL call totals. across_backends compares a GL run with a Metal run: the
    shaders' inputs (.vsh, .key) must be the same files and their sources the
    same names, whatever their language; GL calls and the upload totals
    (mirrored, streamed) are ignored; and the two backends must report the
    same capabilities, apart from vertex BGRA and base vertex, which Metal has
    and Apple's OpenGL ES lacks."""
    a, b = Path(a), Path(b)
    problems = []
    for folder in ("runner/shaders", "runner/replay/replay"):
        if across_backends:
            stems_a = {Path(name).stem: path for name, path in _shader_files(a / folder, SHADER_SOURCES).items()}
            stems_b = {Path(name).stem: path for name, path in _shader_files(b / folder, SHADER_SOURCES).items()}
            _compare_files(problems, folder, a, b, stems_a, stems_b, contents=False)
            _compare_files(problems, folder, a, b, _shader_files(a / folder, SHADER_INPUTS),
                           _shader_files(b / folder, SHADER_INPUTS), contents=True)
        else:
            _compare_files(problems, folder, a, b, _shader_files(a / folder, SHADER_SOURCES),
                           _shader_files(b / folder, SHADER_SOURCES), contents=True)
    shots_a, shots_b = _shots(a / "runner/shots"), _shots(b / "runner/shots")
    for name in sorted(shots_a.keys() ^ shots_b.keys()):
        problems.append(f"{(shots_a.get(name) or shots_b[name]).name} only in {a if name in shots_a else b}")
    for name in sorted(shots_a.keys() & shots_b.keys()):
        label = shots_a[name].name
        try:
            data_a = shots_a[name].read_bytes()
            differing, largest, where = bmp_difference(data_a, shots_b[name].read_bytes(), channel_tolerance, region)
            allowed = max(tolerance, int(fraction * bmp_pixels(data_a, region)))
        except ValueError as error:
            problems.append(f"{label}: unreadable ({error})")
            continue
        if differing > allowed:
            at = f" at {where[0]},{where[1]}" if where else ""
            problems.append(f"{label}: {differing} pixels differ, by up to {largest}{at}")
    logs = [folder / "stderr.log" for folder in (a, b)]
    missing = [str(log) for log in logs if not log.is_file()]
    if missing:
        problems += [f"{log} missing" for log in missing]
    else:
        texts = [log.read_text(errors="replace") for log in logs]
        stats_a, stats_b = (stats_lines(text) for text in texts)
        if across_backends:
            capabilities_a, capabilities_b = (capability_lines(text) for text in texts)
            if not capabilities_a or [BACKEND_CAPABILITIES.sub("", line) for line in capabilities_a] != \
                    [BACKEND_CAPABILITIES.sub("", line) for line in capabilities_b]:
                problems.append(f"capabilities differ:\n  {a}: {capabilities_a}\n  {b}: {capabilities_b}")
        if ignore_gl_calls or across_backends:
            stats_a, stats_b = ([GL_CALLS.sub("", line) for line in lines] for lines in (stats_a, stats_b))
        if across_backends:
            stats_a, stats_b = ([UPLOAD_BYTES.sub("", line) for line in lines] for lines in (stats_a, stats_b))
        if ignore_immediate_draws:
            stats_a, stats_b = ([IMMEDIATE_DRAWS.sub("", line) for line in lines] for lines in (stats_a, stats_b))
        if stats_a != stats_b:
            problems.append(f"gpu_stats differ:\n  {a}: {stats_a}\n  {b}: {stats_b}")
    return problems


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "build/mac-runner"
TARGET = "HaloRunner"
CONTAINERS = Path.home() / "Library/Containers"
DESTINATION = "platform=macOS,arch=arm64,variant=Designed for iPad"

# The run scheme turns off Xcode's GPU validation and frame capture. A scheme
# that doesn't say leaves Metal's API validation on, even with the debugger off:
# every Metal run got an MTLDebugDevice, whose checks cost most of a frame's CPU.
# --metal-validation turns validation on through the environment instead.
PROJECT = """name: {target}
options:
  bundleIdPrefix: org.steverice.visr
targets:
  {target}:
    type: application
    platform: iOS
    deploymentTarget: "16.0"
    sources: [stub.c]
    settings:
      DEVELOPMENT_TEAM: {team}
      PRODUCT_BUNDLE_IDENTIFIER: {bundle_id}
      GENERATE_INFOPLIST_FILE: YES
      CURRENT_PROJECT_VERSION: "1"
      MARKETING_VERSION: "1.0"
      ENABLE_DEBUG_DYLIB: NO
    postBuildScripts:
      - name: Use the CMake-built app
        basedOnDependencyAnalysis: false
        script: |
          cp "{app}/{executable}" "$TARGET_BUILD_DIR/$EXECUTABLE_PATH"
          cp "{app}/Info.plist" "$TARGET_BUILD_DIR/$INFOPLIST_PATH"
          plutil -replace CFBundleExecutable -string "$EXECUTABLE_NAME" "$TARGET_BUILD_DIR/$INFOPLIST_PATH"
          plutil -replace CFBundleIdentifier -string "$PRODUCT_BUNDLE_IDENTIFIER" "$TARGET_BUILD_DIR/$INFOPLIST_PATH"
schemes:
  {target}:
    build:
      targets:
        {target}: all
    run:
      config: Debug
      debugEnabled: false
      enableGPUValidationMode: disabled
      enableGPUFrameCaptureMode: disabled
{environment}"""

# Metal's API validation (gpu_metal.m), reported to the logs rather than
# stopping the app, so a run still reaches its screenshots
METAL_VALIDATION = {
    "MTL_DEBUG_LAYER": "1",
    "MTL_DEBUG_LAYER_ERROR_MODE": "nslog",
    "MTL_DEBUG_LAYER_WARNING_MODE": "nslog",
}
# shader validation on top: it checks every memory access the shaders make,
# which slows a10 past the run's time limit, and it reports the game's own
# NaN texture coordinates, which GL passes on silently
METAL_SHADER_VALIDATION = {
    "MTL_SHADER_VALIDATION": "1",
    "MTL_SHADER_VALIDATION_REPORT_TO_STDERR": "1",
}


def validation_environment(metal_validation, metal_shader_validation):
    """the scheme's environment for the validation a run asks for"""
    environment = {}
    if metal_validation or metal_shader_validation:
        environment.update(METAL_VALIDATION)
    if metal_shader_validation:
        environment.update(METAL_SHADER_VALIDATION)
    return environment


def scheme_environment(variables):
    """the run scheme's environmentVariables block for PROJECT ("" for none)"""
    if not variables:
        return ""
    return "      environmentVariables:\n" + "".join(f'        {name}: "{value}"\n' for name, value in variables.items())

# open -a returns before a cold Xcode has the project open, and a freshly
# loaded project lists its run destinations a little later still
# Xcode keeps one project of a name open: another checkout's runner project would
# block this one from opening, and be driven in its place. Match by path, not
# name: Xcode can list another runner project as ".../HaloRunner.xcodeproj/
# project.xcworkspace", named "project.xcworkspace", and one whose worktree was
# deleted stays open that way, leaving this project's run "not yet started" for
# good. Close each on its own, since such a stale one can fail to answer.
CLOSE_OTHERS = """tell application "{xcode}"
	repeat with other in (every workspace document whose path contains "/{target}.xcodeproj" and path does not start with "{project}")
		try
			close other saving no
		end try
	end repeat
end tell
"""

# xcodegen rewrites HaloRunner.xcodeproj whenever its inputs change (regenerate_project).
# With the project open, Xcode reloads it, and sometimes answers with a modal "changed
# on disk" alert instead, which no one is there to click: every later run then fails
# with "Build operations are disabled: 'project.xcworkspace' has changed and is
# reloading" or stays "not yet started" (an M4 build host, 2026-10-05), and Xcode later aborted
# in that same handler (an M6 build host, 2026-10-06). So every runner project is closed before
# xcodegen runs, and LAUNCH opens this one again. An Xcode held by such an alert does
# not answer: give up in seconds, with the reason (osascript_failure)
CLOSE_RUNNER_PROJECTS = """with timeout of 30 seconds
	tell application "{xcode}"
		repeat with runner in (every workspace document whose path contains "/{target}.xcodeproj")
			try
				close runner saving no
			end try
		end repeat
		-- a close can fail quietly (inside the try): report what is still open
		return count of (every workspace document whose path contains "/{target}.xcodeproj")
	end tell
end timeout
"""

LAUNCH = """tell application "{xcode}"
	repeat 120 times
		if exists (first workspace document whose path is "{project}") then exit repeat
		delay 1
	end repeat
	set doc to first workspace document whose path is "{project}"
	repeat 120 times
		if loaded of doc then exit repeat
		delay 1
	end repeat
	repeat 60 times
		try
			set active run destination of doc to (first run destination of doc whose name is "My Mac (Designed for iPad)")
			exit repeat
		end try
		delay 1
	end repeat
	-- unguarded: a destination that never appeared fails here, not later
	set active run destination of doc to (first run destination of doc whose name is "My Mac (Designed for iPad)")
	-- right after opening or reloading the project Xcode sometimes answers "Cannot
	-- run", or is still loading it: wait for it, and try again
	set last_error to "Xcode did not report a run"
	set started_run to false
	repeat 3 times
		repeat 120 times
			if loaded of doc then exit repeat
			delay 1
		end repeat
		try
			set result_of_run to run doc
			repeat 120 times
				if (status of result_of_run as text) is not "not yet started" then exit repeat
				delay 1
			end repeat
			set run_status to (status of result_of_run as text)
			-- xcodegen rewrites the open project before each run; when Xcode reloads it
			-- only after the run was asked for, the reload cancels the run before it
			-- launches anything (seen on an M4 Mac mini): ask again
			if run_status is "cancelled" then
				set last_error to "Xcode cancelled the run"
			-- still pending after two minutes (a cold Xcode can still be building or
			-- indexing): don't ask again over a pending run; mac_run.py keeps waiting for the
			-- game and checks Xcode for a modal alert meanwhile
			else if run_status is not "error occurred" then
				set started_run to true
				exit repeat
			else
				set last_error to (error message of result_of_run as text)
			end if
		on error message_of_error
			set last_error to message_of_error
		end try
		delay 5
	end repeat
	if not started_run then error "run failed after 3 attempts: " & last_error
end tell
"""


def run_command(*args, **options):
    print("+", " ".join(str(arg) for arg in args), flush=True)
    return subprocess.run([str(arg) for arg in args], check=True, **options)


def xcode_app():
    developer = subprocess.check_output(["xcode-select", "--print-path"], text=True).strip()
    return str(Path(developer).parents[1])


def xcode_pid(xcode):
    pids = subprocess.run(["pgrep", "-f", f"{xcode}/Contents/MacOS/Xcode"], capture_output=True, text=True).stdout.split()
    return int(pids[0]) if pids else None


def xcode_running(xcode):
    return xcode_pid(xcode) is not None


def modal_alert(sample_text):
    """what holds Xcode's main thread in a modal alert, from `sample`'s output; None when nothing does.
    Neither AppleScript nor the window list (no titles without Screen Recording) tells an alert apart,
    but the main thread's stack does"""
    lines = sample_text.splitlines()
    start = next((i for i, line in enumerate(lines) if "com.apple.main-thread" in line), None)
    if start is None:
        return None
    main = []
    for line in lines[start + 1:]:
        if re.match(r"^\s*\d+ Thread_", line) or not line.strip():
            break
        main.append(line)
    main = "\n".join(main)
    if "runModal" not in main and "_doModalLoop" not in main:
        return None
    if "responseToExternalChangesToBackingFileForContainer" in main:
        return "a project file that changed on disk"
    if "presentError" in main:
        return "an error"
    return "something unknown"


def xcode_alert(xcode):
    """the modal alert holding Xcode, if any: a 1-second `sample` of its main thread (about 2 s)"""
    pid = xcode_pid(xcode)
    if pid is None:
        return None
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "sample.txt"
        subprocess.run(["sample", str(pid), "1", "-file", report], capture_output=True)
        return modal_alert(report.read_text(errors="replace")) if report.exists() else None


def osascript_failure(xcode, doing, error):
    """why an osascript call to Xcode failed, from its error number: a denied Automation permission,
    an Xcode that stopped answering (held by an alert, or busy), or the script's own error"""
    message = (error.stderr or "").strip()
    if "(-1743)" in message:
        return (f"this Mac does not let the process running mac_run.py (Terminal, or sshd-keygen-wrapper over ssh) "
                f"control Xcode, so it failed while {doing}: allow it under System Settings > Privacy & Security > "
                f"Automation on this Mac's screen ({message})")
    if "(-1712)" in message:
        alert = xcode_alert(xcode)
        if alert:
            return (f"Xcode ({xcode}) did not answer while {doing}: it is held by a modal alert about {alert} "
                    "on this Mac's screen; answer the alert (or quit Xcode), then run again")
        return f"Xcode ({xcode}) did not answer in time while {doing}, with no alert open: it may be busy ({message})"
    return f"osascript failed while {doing}: {message or f'exit status {error.returncode}'}"


def exit_if_xcode_alert(xcode):
    alert = xcode_alert(xcode)
    if alert:
        sys.exit(f"Xcode ({xcode}) is held by a modal alert about {alert} on this Mac's screen, so it can't "
                 f"load or run {TARGET}: answer the alert (or quit Xcode), then run again")


def close_runner_projects():
    """close every runner project in Xcode before xcodegen rewrites this one (see CLOSE_RUNNER_PROJECTS)"""
    xcode = xcode_app()
    if not xcode_running(xcode):
        return
    try:
        closed = run_command("osascript", input=CLOSE_RUNNER_PROJECTS.format(xcode=xcode, target=TARGET), text=True,
                             capture_output=True)
    except subprocess.CalledProcessError as error:
        sys.exit(osascript_failure(xcode, f"closing its {TARGET} projects", error))
    still_open = closed.stdout.strip()
    if still_open != "0":
        sys.exit(f"Xcode ({xcode}) still has {still_open or 'an unknown number of'} {TARGET} projects open after "
                 f"closing them, and xcodegen would rewrite one under it; close them in Xcode, then run again")


def running():
    return subprocess.run(["pgrep", "-x", TARGET], capture_output=True).returncode == 0


def started(documents, is_running):
    """whether the launched game is running or has run: a short run (debug.fixed_timestep
    makes one take seconds) can start and quit between two polls, leaving only its log"""
    return is_running() or (documents is not None and (documents / "ios-runtime.log").exists())


def wait_for(condition, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(2)
    return False


def app_executable(app):
    """the CMake-built device app's executable name, from its Info.plist: VISR, or HaloCE in an app built before
    the VISR rename (VISR when the plist can't be read)"""
    try:
        with (Path(app) / "Info.plist").open("rb") as file:
            return plistlib.load(file).get("CFBundleExecutable") or "VISR"
    except (OSError, plistlib.InvalidFileException):
        return "VISR"


def build_wrapper(args):
    RUNNER.mkdir(parents=True, exist_ok=True)
    (RUNNER / "stub.c").write_text("int main(void) { return 0; }\n")
    (RUNNER / "project.yml").write_text(PROJECT.format(
        target=TARGET, team=args.team, bundle_id=args.bundle_id, app=args.app.resolve(),
        executable=app_executable(args.app),
        environment=scheme_environment(validation_environment(getattr(args, "metal_validation", False),
                                                             getattr(args, "metal_shader_validation", False)))))
    regenerate_project()
    run_command("xcodebuild", "-project", RUNNER / f"{TARGET}.xcodeproj", "-scheme", TARGET,
                "-destination", DESTINATION, "-allowProvisioningUpdates", "build",
                stdout=subprocess.DEVNULL)


def project_inputs_hash():
    """what xcodegen makes HaloRunner.xcodeproj from: the spec, the stub and the xcodegen it runs"""
    xcodegen = shutil.which("xcodegen")
    digest = hashlib.sha256()
    for part in ((RUNNER / "project.yml").read_bytes(), (RUNNER / "stub.c").read_bytes(),
                 str(Path(xcodegen).resolve() if xcodegen else "").encode()):
        digest.update(hashlib.sha256(part).digest())
    return digest.hexdigest()


def regenerate_project():
    """run xcodegen only when its inputs changed since the last run, so an unchanged project stays as
    Xcode has it open; when they did, close the runner projects first (CLOSE_RUNNER_PROJECTS)"""
    stamp = RUNNER / "project.yml.sha256"
    inputs = project_inputs_hash()
    project = RUNNER / f"{TARGET}.xcodeproj/project.pbxproj"
    if project.is_file() and stamp.is_file() and stamp.read_text().strip() == inputs:
        print(f"{TARGET}.xcodeproj is up to date: not regenerating it", flush=True)
        return
    stamp.unlink(missing_ok=True)
    close_runner_projects()
    run_command("xcodegen", "generate", "--spec", RUNNER / "project.yml", "--project", RUNNER, "--quiet")
    stamp.write_text(inputs + "\n")


def launch(documents=None):
    """install and start the wrapper through Xcode (the only way macOS accepts); documents
    is the container's Documents folder, once one exists"""
    xcode = xcode_app()
    project = RUNNER / f"{TARGET}.xcodeproj"
    run_command("osascript", input=CLOSE_OTHERS.format(xcode=xcode, target=TARGET, project=project), text=True)
    run_command("open", "-a", xcode, project)
    exit_if_xcode_alert(xcode)
    try:
        run_command("osascript", input=LAUNCH.format(xcode=xcode, target=TARGET, project=project), text=True,
                    stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as error:
        sys.exit(osascript_failure(xcode, f"running {TARGET}", error))
    if not wait_for_start(lambda: started(documents, running), lambda: exit_if_xcode_alert(xcode), 300):
        sys.exit(f"{TARGET} did not start within 300 seconds; see Xcode's report navigator")


def wait_for_start(has_started, check_xcode, seconds, every=30):
    """wait_for, checking Xcode for a modal alert every so often, so a held Xcode fails the run in
    seconds rather than at the deadline"""
    deadline = time.monotonic() + seconds
    next_check = time.monotonic() + every
    while time.monotonic() < deadline:
        if has_started():
            return True
        if time.monotonic() >= next_check:
            check_xcode()
            next_check = time.monotonic() + every
        time.sleep(2)
    return False


def container_documents(args):
    documents = find_container(CONTAINERS, args.bundle_id)
    if documents:
        return documents
    print("first run of this bundle id: launching once so macOS creates its container", flush=True)
    launch()
    if not wait_for(lambda: find_container(CONTAINERS, args.bundle_id), 120):
        sys.exit(f"no container appeared for {args.bundle_id}")
    subprocess.run(["pkill", "-x", TARGET])
    wait_for(lambda: not running(), 30)
    return find_container(CONTAINERS, args.bundle_id)


def prepare(args, documents, rewrite=False):
    documents.mkdir(parents=True, exist_ok=True)
    if args.xiso and not (documents / "maps").is_dir():
        run_command("cp", "-c", args.xiso, documents / args.xiso.name)
    runner = documents / "runner"
    shutil.rmtree(runner, ignore_errors=True)
    runner.mkdir()
    # the game writes into these folders but does not create them
    if args.screenshot_every:
        (runner / "shots").mkdir()
    if args.dump_shaders:
        (runner / "shaders").mkdir()
    if getattr(args, "record_shader_lists", False):
        (runner / "shader-lists").mkdir()
    if args.replay:
        shutil.copytree(args.replay, runner / "replay",
                        ignore=lambda folder, names: [n for n in names if not n.endswith((".vsh", ".key"))])
    settings = reset_settings(documents, args.screenshot_every, args.dump_shaders, bool(args.replay),
                              getattr(args, "screenshot_clock", SCREENSHOT_CLOCK_DEFAULT))
    if getattr(args, "record_shader_lists", False):
        settings["debug.shader_list_record"] = f'"{runner}/shader-lists"'
    settings["debug.exit_after"] = f"{float(args.exit_after)}"
    if getattr(args, "benchmark_suite", None):
        # the device benchmark's suite ends the game itself when its last run is over
        settings["debug.benchmark_suite"] = f'"{args.benchmark_suite}"'
        settings["debug.exit_after"] = "0.0"
        clear_benchmark_folder(documents / "benchmark")
    for assignment in args.set:
        key, value = assignment.split("=", 1)
        settings[key.strip()] = toml_value(value)
    # Explicit controller replays opt into the benchmark takes' simulated mouths. Shader replay is unrelated.
    if settings["debug.input_replay"].strip('"'):
        if not any(item.split("=", 1)[0].strip() == "debug.benchmark_lip_sync" for item in args.set):
            settings["debug.benchmark_lip_sync"] = "true"
    config = documents / "config.toml"
    # rewrite: from DEFAULTS and this run's settings only (the native runner's persistent data
    # folder); otherwise merged into the container's file, as the iPad runner always has
    old = "" if rewrite or not config.is_file() else config.read_text()
    config.write_text(merge_config(old, settings))
    # every value this run wrote is the run's, not a default for the device's profile to move
    origins = documents / "config.origins"
    origins.write_text(chosen_origins("" if rewrite or not origins.is_file() else origins.read_text(), set(settings)))
    init = documents / "init.txt"
    if args.init:
        init.write_text("\n".join(args.init) + "\n")
    elif init.exists():
        init.unlink()
    for name in ("stderr.log", "debug.txt", "ios-runtime.log", "sim-digest.txt"):
        (documents / name).unlink(missing_ok=True)
    (documents / "stderr.log").touch()


# a benchmark suite without --time-limit: an hour and a half of wall time, then it is killed
SUITE_LIMIT = 5400


def collect(documents, out):
    out.mkdir(parents=True, exist_ok=True)
    for name in ("ios-runtime.log", "stderr.log", "debug.txt", "config.toml", "config.origins", "sim-digest.txt"):
        if (documents / name).is_file():
            shutil.copy2(documents / name, out / name)
    if (documents / "runner").is_dir():
        shutil.copytree(documents / "runner", out / "runner", dirs_exist_ok=True)
    # a profiling build's CPU recordings (tools/ios_build.py --profile; docs/profiling.md)
    if (documents / "profiles").is_dir():
        shutil.copytree(documents / "profiles", out / "profiles", dirs_exist_ok=True)
    # automatic takes (debug.input_record = "auto"), newest last
    if (documents / "recordings").is_dir():
        shutil.copytree(documents / "recordings", out / "recordings", dirs_exist_ok=True)
    # the device benchmark's journal, runs and report (--benchmark-suite), without the recordings it replayed
    # (a reused --out keeps nothing of an earlier suite: benchmark_suite_check reads only this run's)
    shutil.rmtree(out / "benchmark", ignore_errors=True)
    if (documents / "benchmark").is_dir():
        (out / "benchmark").mkdir(exist_ok=True)
        for file in sorted((documents / "benchmark").iterdir()):
            if file.is_file():
                shutil.copy2(file, out / "benchmark" / file.name)


def benchmark_suite_check(args):
    """exits with the reason when a --benchmark-suite run measured nothing"""
    if not getattr(args, "benchmark_suite", None):
        return
    problem = benchmark_routes.suite_problem(Path(args.out) / "benchmark")
    if problem:
        sys.exit(f"{problem}; logs are in {args.out}")


SCRIPT_FPS = 30        # debug.exit_after counts frames at this rate once a scripted input's clock has begun (halo_virtual_clock.h)
SCRIPT_MIN_FPS = 5.0   # a host slower than this does not finish a scripted run


def default_time_limit(args):
    """seconds after launch before a run is killed when --time-limit is not given: --exit-after plus 120, and for a run with a
    scripted press input (`debug.test_input` starting with `press:`), which runs --exit-after * 30 script frames however slowly the
    host draws them, the time those frames take at SCRIPT_MIN_FPS after a 120 second load"""
    limit = args.exit_after + 120
    if any(str(item).replace(" ", "").startswith(("debug.test_input='press:", 'debug.test_input="press:')) for item in args.set):
        limit = max(limit, 120 + args.exit_after * SCRIPT_FPS / SCRIPT_MIN_FPS)
    return limit


# A forced touch glyph family draws the touch legends, but the game counts the pointer as a finger only once one has
# touched the window (`ui_pointer_is_finger`), and the BACK chevron, slider and dropdown paths wait for that. A run with
# no finger (a simulator, the native app under a script) that forces the touch family therefore gets one on menu frame
# EARLY_POINTER_FRAME: a sequence shot lands on frame 30, so a later one misses the shots before it. The finger drags
# sideways off the picture from its left margin: a tap or click is the A button wherever no row is under it, and some
# screens have a list there, while a level drag past the slop is no click, no list step, and (leftward) no BACK swipe.
# A mouse only has to move to be the input in use. The menu capture sweep imports these constants for its own pointer
# scripts. A run that sets its own HALO_MENU_POINTER_SCRIPT keeps it.
EARLY_POINTER_FRAME = 8
FINGER_WITHOUT_ACTION = "drag 0.060 0.700 -0.060 0.700"
MOUSE_WITHOUT_ACTION = "move 0.500 0.040"
TOUCH_FAMILY_SCRIPT = f"{EARLY_POINTER_FRAME} {FINGER_WITHOUT_ACTION}"
POINTER_SCRIPT_VARIABLE = "HALO_MENU_POINTER_SCRIPT"
SIMULATOR_POINTER_SCRIPT_VARIABLE = "SIMCTL_CHILD_" + POINTER_SCRIPT_VARIABLE
SIMULATOR_RUNNER_VARIABLE = "SIMCTL_CHILD_HALO_RUNNER"


def set_value(settings, key, default=None):
    """the value a run's --set items leave in force for key, quotes stripped (default without one)"""
    value = default
    for assignment in settings:
        name, _, text = str(assignment).partition("=")
        if name.strip() == key:
            value = text.strip()
    return value.strip('"\'') if isinstance(value, str) else value


def forces_touch_family(settings):
    """True when the --set items force the touch glyph family"""
    return set_value(settings, "debug.controller_glyph_family") == "touch"


def pointer_script_environment(settings, environment, variable):
    """environment, plus the touch-family finger under variable when the run forces the touch family and sets no pointer
    script of its own"""
    launch = dict(environment)
    if forces_touch_family(settings) and variable not in launch:
        launch[variable] = TOUCH_FAMILY_SCRIPT
    return launch


def simulator_launch_environment(settings, environment):
    """the environment `simctl launch` runs with (simctl passes SIMCTL_CHILD_ variables to the game): HALO_RUNNER
    marks the launch as a scripted run, as `native_command` does for the Mac app"""
    launch = pointer_script_environment(settings, environment, SIMULATOR_POINTER_SCRIPT_VARIABLE)
    launch[SIMULATOR_RUNNER_VARIABLE] = "1"
    return launch


def native_launch_environment(settings, inherited, environment):
    """the game variables `open` passes the native app: environment, the caller's own pointer script (an app open
    starts does not inherit the caller's environment) and otherwise the touch-family tap"""
    launch = dict(environment)
    if POINTER_SCRIPT_VARIABLE in inherited:
        launch.setdefault(POINTER_SCRIPT_VARIABLE, inherited[POINTER_SCRIPT_VARIABLE])
    return pointer_script_environment(settings, launch, POINTER_SCRIPT_VARIABLE)


def simulator_pattern(udid):
    """a pgrep -f pattern matching the game's executable in simulator udid"""
    # (a simulator in a custom device set, `simctl --set`, runs from that set's folder: .../<set>/<udid>/data/..., not CoreSimulator/Devices;
    # the capture sweeps' scratch sets did, so the 60 second start check never saw their game and ended every run at 60 s)
    return f"/{udid}/data/Containers/Bundle/Application/.*/VISR.app/VISR"


def simulator_running(udid):
    """the game is running in simulator udid"""
    return subprocess.run(["pgrep", "-f", simulator_pattern(udid)], capture_output=True).returncode == 0


def run_simulator(args):
    udid = args.simulator
    app = args.app or ROOT / "build/visionos/app-simulator/Release-xrsimulator/VISR.app"
    if not (app / "VISR").is_file():
        sys.exit(f"no simulator app at {app}; run tools/ios_build.py --simulator (--visionos) first")
    with (app / "Info.plist").open("rb") as file:
        info = plistlib.load(file)
    bundle_id = info["CFBundleIdentifier"]
    # boots the simulator if it isn't, and waits until it has
    run_command("xcrun", "simctl", "bootstatus", udid, "-b", stdout=subprocess.DEVNULL)
    subprocess.run(["xcrun", "simctl", "terminate", udid, bundle_id], capture_output=True)
    run_command("xcrun", "simctl", "install", udid, app)
    container = subprocess.run(["xcrun", "simctl", "get_app_container", udid, bundle_id, "data"],
                               capture_output=True, text=True, check=True).stdout.strip()
    # an Apple TV app may write only to Caches, and keeps everything in Caches/Halo (host_main.m)
    documents = Path(container) / ("Library/Caches/Halo" if info.get("DTPlatformName") == "appletvsimulator" else "Documents")
    if args.maps and not (documents / "maps").is_dir():
        documents.mkdir(parents=True, exist_ok=True)
        run_command("cp", "-c", "-R", args.maps, documents / "maps")
    prepare(args, documents)
    run_command("xcrun", "simctl", "launch", udid, bundle_id, stdout=subprocess.DEVNULL,
                env=simulator_launch_environment(args.set, os.environ))
    if not wait_for(lambda: simulator_running(udid), 60):
        collect(documents, args.out)
        sys.exit(f"the game did not start in simulator {udid} within 60 seconds; logs are in {args.out}")
    limit = args.time_limit or (SUITE_LIMIT if getattr(args, "benchmark_suite", None) else default_time_limit(args))
    finished = wait_for(lambda: not simulator_running(udid), limit)
    if not finished:
        subprocess.run(["xcrun", "simctl", "terminate", udid, bundle_id], capture_output=True)
    collect(documents, args.out)
    if not finished:
        sys.exit(f"the game was still running {limit} seconds after launch and was stopped; logs are in {args.out}")
    benchmark_suite_check(args)
    print(f"results: {args.out}")


def clear_benchmark_folder(folder):
    """a suite's earlier journal, runs and report gone, and its snapshot; benchmark/local-routes stays, the drop-in
    routes and unsigned catalog a build that carries routes runs (tools/replay_check.py writes them)"""
    if not folder.is_dir():
        return
    for entry in folder.iterdir():
        if entry.name == "local-routes":
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()


# the AppKit app tools/macos_build.py builds (an ad hoc signed development build)
APPKIT_APP = ROOT / "build/macos/app-native/host/Release/VISR.app"
# the two open-launched runners; "native" is the Catalyst runner's name from before the AppKit runner
OPEN_RUNNERS = ("appkit", "catalyst", "native")
# Info.plist keys a build with signed data-pack downloads fills in (port/macos/Info.plist): a runner's runs must
# not change with a download
DATA_PACK_KEYS = ("HaloProfileFeedURL", "HaloRecordingFeedURL", "HaloShaderFeedURL")


def native_app_default(environment=None):
    """the Catalyst test host tools/ios_build.py --mac built: in the checkout, or under $HALO_MAC_BUILD (a host
    that runs developer-built apps only from one folder)"""
    environment = os.environ if environment is None else environment
    if environment.get("HALO_MAC_BUILD"):
        return Path(environment["HALO_MAC_BUILD"]) / ROOT.name / "app/Release-maccatalyst/VISR.app"
    return ROOT / "build/mac/app/Release-maccatalyst/VISR.app"


NATIVE_EXECUTABLE = "Contents/MacOS/VISR"
# what the iPad runner's SDL reports on a 2x screen, pinned for the native app (host_main.m)
NATIVE_DISPLAY = "1366x1024@2"
# the game's exit (host_exit, host_main.m) in ios-runtime.log: open --wait-apps returns 0 whatever it was
GAME_EXIT = re.compile(r"game exit (-?\d+)$")
# characters a pgrep pattern (extended regular expression) treats specially
ERE_SPECIAL = re.compile(r"([.^$*+?()\[\]{}|\\])")


def native_data_folder(bundle_id, environment=None, home=None, runner=None):
    """the native runner's data folder (one per host, kept between runs): for the Catalyst runner
    $HALO_CATALYST_DATA when set (a host whose $HALO_NATIVE_DATA is on a removable volume: an unsandboxed
    Catalyst app reading it asks for removable-volume access, a prompt nobody answers on a job host, and a
    request left waiting there stalls every other launch), else $HALO_NATIVE_DATA (a remote host's, set by
    its job runner), else ~/Library/Application Support/BUNDLE_ID/runner-data"""
    environment = os.environ if environment is None else environment
    if runner == "catalyst" and environment.get("HALO_CATALYST_DATA"):
        return Path(environment["HALO_CATALYST_DATA"])
    if environment.get("HALO_NATIVE_DATA"):
        return Path(environment["HALO_NATIVE_DATA"])
    return (home or Path.home()) / "Library/Application Support" / bundle_id / "runner-data"


def native_command(app, data, out, environment):
    """the open command that starts the native app on data, pinned, with environment for the game"""
    variables = {"HALO_DATA_ROOT": str(data), "HALO_HOST_DISPLAY": NATIVE_DISPLAY, "HALO_RUNNER": "1",
                 **environment}
    command = ["open", "--new", "--wait-apps"]
    for name, value in variables.items():
        command += ["--env", f"{name}={value}"]
    # open's own stdout and stderr go to files in the data folder, not to out: launchd opens them, and
    # macOS's TCC denies its helper (xpcproxy) access to removable volumes, so a path on one (a
    # baselines symlink to an external drive) fails the launch with -10810 before the app starts. The
    # data folder is on the internal disk, or on a removable volume only for an app granted access to it
    # (native_data_folder); launch_native copies the logs into out afterward
    # (-ApplePersistenceIgnoreState: after a run that crashed, AppKit would otherwise ask, before the app
    # starts, whether to reopen its windows, and the next run would wait on that question until killed)
    return command + ["--stdout", str(data / "open-stdout.log"), "--stderr", str(data / "open-stderr.log"),
                      str(app), "--args", "-ApplePersistenceIgnoreState", "YES"]


def native_pattern(app):
    """a pgrep -f pattern matching the native app's executable"""
    return ERE_SPECIAL.sub(r"\\\1", f"{Path(app).resolve()}/{NATIVE_EXECUTABLE}")


def native_pids(app):
    """the processes running the native app's executable"""
    result = subprocess.run(["pgrep", "-f", native_pattern(app)], capture_output=True, text=True)
    return [int(pid) for pid in result.stdout.split()]


def game_exit(log):
    """the status the game exited with, from its log, or None if it never got to exit"""
    for line in reversed(log.splitlines()):
        match = GAME_EXIT.search(line)
        if match:
            return int(match.group(1))
    return None


OPEN_LOGS = ("open-stdout.log", "open-stderr.log")


def launch_native(app, data, out, environment, limit):
    """start the native app with open and wait for it to quit: True when it did within limit
    seconds, False when it was still running and was killed"""
    out.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    for name in OPEN_LOGS:
        (data / name).unlink(missing_ok=True)
    try:
        return _launch_native(app, data, out, environment, limit)
    finally:
        for name in OPEN_LOGS:
            if (data / name).is_file():
                shutil.copy2(data / name, out / name)


# how long a native app is given to end after TERM before it is killed outright
TERM_GRACE = 15


def end_native(app, opener, grace=TERM_GRACE, run=subprocess.run, sleep=time.sleep):
    """ends a native app that outlived its time limit: TERM, then KILL if it is still there after grace seconds.
    A game spinning in its own code has ignored TERM (a level change under debug.fixed_timestep, 2026-10-13: the
    run then held its host's line for an hour), so TERM alone is not an end"""
    pattern = native_pattern(app)
    run(["pkill", "-f", pattern])
    for _ in range(grace):
        if run(["pgrep", "-f", pattern], capture_output=True).returncode != 0:
            break
        sleep(1)
    else:
        print(f"the native app ignored TERM for {grace} s: killing it", flush=True)
        run(["pkill", "-KILL", "-f", pattern])
    try:
        opener.wait(timeout=30)
    except subprocess.TimeoutExpired:
        opener.kill()


# how long a new launch waits for the previous instance of the same app to finish exiting: open --new
# right after a kill can race the old process's teardown and fail with a launchd error
PREVIOUS_EXIT_WAIT = 20


def wait_for_previous_instance(app, limit=PREVIOUS_EXIT_WAIT, pids=None, sleep=time.sleep):
    """waits up to limit seconds for earlier instances of app to exit; logs what it waited for"""
    pids = native_pids if pids is None else pids
    waited = 0
    found = pids(app)
    if found:
        print(f"waiting up to {limit} s for the previous {Path(app).name} (pid "
              f"{', '.join(map(str, found))}) to exit", flush=True)
    while found and waited < limit:
        sleep(1)
        waited += 1
        found = pids(app)
    if waited:
        outcome = f"still running (pid {', '.join(map(str, found))})" if found else "gone"
        print(f"previous {Path(app).name}: {outcome} after {waited} s", flush=True)


def console_user():
    """the user logged in at this Mac's screen ('root' or 'loginwindow' when nobody is)"""
    import pwd
    try:
        return pwd.getpwuid(os.stat("/dev/console").st_uid).pw_name
    except (OSError, KeyError):
        return ""


RBS_ERROR = re.compile(r"(RBSRequestError|launchd|Launch Services|_LSOpenURLs|POSIX|NSOSStatusError|"
                       r"error[: ])", re.IGNORECASE)


def open_failure_message(app, status, data, out, user=None):
    """why open failed: its real stderr, the launchd/RBS error lines it holds, and the logged-in-user
    hint only when no user is at the console"""
    user = console_user() if user is None else user
    stderr_path = data / "open-stderr.log"
    stderr = stderr_path.read_text(errors="replace").strip() if stderr_path.is_file() else ""
    lines = [f"open could not start {app} (exit {status})"]
    if stderr:
        lines.append("open stderr:\n" + stderr)
        details = [line.strip() for line in stderr.splitlines() if RBS_ERROR.search(line)]
        if details and details != [line.strip() for line in stderr.splitlines()]:
            lines.append("RBS/launchd error text:\n" + "\n".join(details))
    else:
        lines.append("open wrote nothing to stderr")
    if user in ("root", "loginwindow"):
        lines.append(f"nobody is logged in at this Mac's screen (console user: {user}); a user must be "
                     "logged in for open to start a GUI app")
    try:
        free = shutil.disk_usage(data if Path(data).exists() else Path(data).parent).free
        lines.append(f"free space on the data volume: {free / 2**30:.1f} GiB")
    except OSError:
        pass
    lines.append(f"see {out}/open-stderr.log")
    return "\n".join(lines)


def _launch_native(app, data, out, environment, limit):
    wait_for_previous_instance(app)
    command = native_command(app, data, out, environment)
    print("+", " ".join(command), flush=True)
    opener = subprocess.Popen(command)
    try:
        status = opener.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        end_native(app, opener)
        return False
    if status != 0:
        sys.exit(open_failure_message(app, status, data, out))
    return True


SEED_MARKER = "seeded"


def seeding_run(args, data, label, out, init, exit_after, unseed=True):
    """play one throwaway run of a data folder's seed: the menu or a10, fixed timestep, no
    screenshots. When open fails or the game does not exit cleanly, exit naming the logs. For a
    folder this runner cloned (unseed), first rename maps back to maps.partial so the next run
    clones again rather than trusting the folder; maps that were already there are left alone. No
    marker is written either way, so the next run seeds again."""
    settings = argparse.Namespace(xiso=None, screenshot_every=0, dump_shaders=False, replay=None,
                                  exit_after=exit_after, set=["debug.fixed_timestep=true"], init=init)
    prepare(settings, data, rewrite=True)
    try:
        finished = launch_native(args.app, data, out, {}, 600)
    except SystemExit:
        # open itself failed: unseed here too, or the next run would trust the folder
        if unseed:
            (data / "maps").rename(data / "maps.partial")
        raise
    collect(data, out)
    log = out / "ios-runtime.log"
    if not finished or (game_exit(log.read_text(errors="replace")) if log.is_file() else None) != 0:
        if unseed:
            (data / "maps").rename(data / "maps.partial")
        sys.exit(f"the throwaway {label} run in the data folder {data} failed; its logs are in {out}")


def seed_native_data(args, data):
    """seed a data folder that has no `seeded` marker: play two throwaway runs, then write the marker.
    The a10 run comes first: a host's first a10 GL run in a newly seeded folder has fallen behind on
    two of the build hosts. The menu run comes second: the first menu run in a new folder
    writes last_language.dat and precaches the ui map once more, so it differs from
    every later menu run, and the iPad runner's container is always past that state. A folder without
    maps is cloned from --maps first (into maps.partial, renamed when complete, so an interrupted
    clone is redone); a failed throwaway run then unseeds it. A folder that already has maps (made some
    other way, such as by an earlier Catalyst spike) is not cloned into and its maps are never renamed
    or removed, so --maps is not needed; a failed throwaway run just exits. The marker is written only
    after both runs succeed."""
    cloned = not (data / "maps").is_dir()
    if cloned:
        if not args.maps or not Path(args.maps).is_dir():
            sys.exit(f"no maps in {data}: pass --maps with a folder of extracted maps to seed it from")
        data.mkdir(parents=True, exist_ok=True)
        partial = data / "maps.partial"
        shutil.rmtree(partial, ignore_errors=True)
        run_command("cp", "-c", "-R", Path(args.maps), partial)
        partial.rename(data / "maps")
        print(f"seeded {data}: cloned the maps, then a throwaway a10 run and a throwaway menu run (the "
              f"first menu run in a new folder writes the language and savegame files and precaches ui "
              f"once more)", flush=True)
    else:
        print(f"seeded {data}: it has maps but no {SEED_MARKER} marker, so no clone; a throwaway a10 run "
              f"and a throwaway menu run (the first a10 run in such a folder would precache a10, and the "
              f"first menu run writes the language and savegame files and precaches ui once more)",
              flush=True)
    seeding_run(args, data, "a10", args.out.parent / f"{args.out.name}-seed", ["map_name a10"], 40.0, cloned)
    seeding_run(args, data, "menu", args.out.parent / f"{args.out.name}-seed-menu", [], 20.0, cloned)
    note = f"{datetime.date.today().isoformat()}: throwaway a10 run, then throwaway menu run"
    (data / SEED_MARKER).write_text(note + "\n")


def seed_native_movies(args, data):
    """clone the intro and credits movies into the data folder when --maps has a bink folder beside it
    (an import's Documents) and the data folder has none; display.movies "auto" still skips them in
    a timed run"""
    movies = Path(args.maps).parent / "bink" if args.maps else None
    if movies and movies.is_dir() and not (data / "bink").exists():
        run_command("cp", "-c", "-R", movies, data / "bink")


# where macOS's crash reporter writes a user's app crash reports
DIAGNOSTIC_REPORTS = Path.home() / "Library/Logs/DiagnosticReports"


# the app's process ID in ios-runtime.log (host_crash.c), which a crash report names too
CRASH_PID = re.compile(r"crash reports: \d+ guest symbols, pid (\d+)")


def report_pid(path):
    """the process ID an .ips crash report is of, or None"""
    try:
        _, _, body = path.read_text(errors="replace").partition("\n")
        return json.loads(body).get("pid")
    except (OSError, ValueError):
        return None


def collect_crash_reports(app, since, out, reports=DIAGNOSTIC_REPORTS, wait=30):
    """copy the crash report of the run whose logs are in out to out/crash-reports: the report of the pid its
    ios-runtime.log names (else, for a build from before host_crash.c, of app's executable since the launch, a
    time.time()), waiting up to wait seconds for the crash reporter to write it; the copies. Their guest
    frames are named by tools/guest_symbolicate.py --symbols build/ios/embedded/guest-symbols.txt"""
    name = app_executable(app) if (app / "Info.plist").is_file() else Path(NATIVE_EXECUTABLE).name
    log = out / "ios-runtime.log"
    match = CRASH_PID.search(log.read_text(errors="replace")) if log.is_file() else None
    pid = int(match.group(1)) if match else None
    found = []
    for attempt in range(wait + 1):
        candidates = [path for path in reports.glob(f"{name}-*.ips") if path.stat().st_mtime >= since - 1] \
            if reports.is_dir() else []
        found = [path for path in candidates if pid is None or report_pid(path) == pid]
        if found or attempt == wait:
            break
        time.sleep(1)
    copies = []
    for path in sorted(found, key=lambda path: path.stat().st_mtime):
        (out / "crash-reports").mkdir(parents=True, exist_ok=True)
        copies.append(out / "crash-reports" / path.name)
        shutil.copy2(path, copies[-1])
    return copies


def build_hint(runner):
    return "tools/macos_build.py --data-packs off" if runner == "appkit" else "tools/ios_build.py --mac"


def sandboxed_app(app):
    """whether app is signed with the App Sandbox entitlement (a sandboxed app cannot use a runner's data folder)"""
    result = subprocess.run(["codesign", "--display", "--entitlements", "-", "--xml", str(app)],
                            capture_output=True)
    return b"com.apple.security.app-sandbox" in result.stdout


def check_appkit_app(app, info):
    """an AppKit app the runner can use: no data-pack downloads, no App Sandbox"""
    feeds = [key for key in DATA_PACK_KEYS if info.get(key)]
    if feeds:
        sys.exit(f"{app} downloads signed data packs ({', '.join(feeds)}), which would change a runner's runs; "
                 f"build it with {build_hint('appkit')}")
    if sandboxed_app(app):
        sys.exit(f"{app} is sandboxed and cannot use the runner's data folder; build it without --sandbox on or --team")


def catalyst_bundle_ids(environment=None):
    """the bundle IDs the Catalyst runner's app may have: the active family's ($HALO_MAC_BUNDLE_ID, or
    $HALO_BUNDLE_ID.mac), then both families' defaults"""
    environment = os.environ if environment is None else environment
    candidates = [environment.get("HALO_MAC_BUNDLE_ID"),
                  environment["HALO_BUNDLE_ID"] + ".mac" if environment.get("HALO_BUNDLE_ID") else None,
                  "org.steverice.visr.mac", "org.steverice.haloce.mac"]
    return list(dict.fromkeys(candidate for candidate in candidates if candidate))


def seed_maps_source(args, runner, bundle_id, environment=None):
    """where a new data folder's maps come from: --maps, else for the Catalyst runner with a folder of its own
    ($HALO_CATALYST_DATA) the shared folder's maps ($HALO_NATIVE_DATA, copied by this script, which needs no
    removable-volume access), else (the AppKit runner on a host whose data folder is its own, such as this Mac)
    the first seeded Catalyst runner data folder of the active bundle family"""
    environment = os.environ if environment is None else environment
    if args.maps:
        return args.maps
    if runner != "appkit":
        shared = environment.get("HALO_NATIVE_DATA")
        own = native_data_folder(bundle_id, environment, runner=runner)
        if shared and Path(shared) != own and (Path(shared) / "maps").is_dir():
            return Path(shared) / "maps"
        return None
    own = native_data_folder(bundle_id, environment)
    for catalyst_id in catalyst_bundle_ids(environment):
        catalyst = native_data_folder(catalyst_id, environment)
        if catalyst != own and (catalyst / SEED_MARKER).is_file():
            return catalyst / "maps"
    return None


# LC_BUILD_VERSION and its platforms (mach-o/loader.h): which kind of app an executable was built as
LC_BUILD_VERSION = 0x32
BUILD_PLATFORMS = {1: "appkit", 6: "catalyst"}


def app_kind(app, info):
    """"appkit" or "catalyst" for an open-launched app: its executable's LC_BUILD_VERSION platform (macOS or Mac
    Catalyst), else, for an executable that is not a thin 64-bit Mach-O, its Info.plist (a Catalyst app's names
    UIDeviceFamily, which Xcode writes for iOS targets only)"""
    try:
        data = (Path(app) / NATIVE_EXECUTABLE).read_bytes()
    except OSError:
        data = b""
    if len(data) >= 32 and struct.unpack_from("<I", data, 0)[0] == 0xFEEDFACF:
        count = struct.unpack_from("<I", data, 16)[0]
        offset = 32
        for _ in range(count):
            if offset + 8 > len(data):
                break
            command, size = struct.unpack_from("<II", data, offset)
            if command == LC_BUILD_VERSION and offset + 12 <= len(data):
                platform = struct.unpack_from("<I", data, offset + 8)[0]
                if platform in BUILD_PLATFORMS:
                    return BUILD_PLATFORMS[platform]
            if size < 8:
                break
            offset += size
    return "catalyst" if "UIDeviceFamily" in info or "LSRequiresIPhoneOS" in info else "appkit"


def run_native(args):
    runner = "appkit" if args.runner == "appkit" else "catalyst"
    args.app = args.app or (APPKIT_APP if runner == "appkit" else native_app_default())
    if not (args.app / NATIVE_EXECUTABLE).is_file():
        sys.exit(f"no {runner} app at {args.app}; run {build_hint(runner)} first")
    with (args.app / "Contents/Info.plist").open("rb") as file:
        info = plistlib.load(file)
    bundle_id = info["CFBundleIdentifier"]
    if args.bundle_id and args.bundle_id != bundle_id:
        sys.exit(f"{args.app} was built for {bundle_id}, not {args.bundle_id}; "
                 f"rebuild it with {build_hint(runner)} --bundle-id {args.bundle_id}")
    kind = app_kind(args.app, info)
    if kind != runner:
        sys.exit(f"{args.app} is the {kind} app, not the {runner} app: --runner {runner} needs "
                 f"{build_hint(runner)}'s app (an A/B would compare one app with itself)")
    if runner == "appkit":
        check_appkit_app(args.app, info)
    print(f"runner: {runner} ({args.app})", flush=True)
    data = native_data_folder(bundle_id, runner=runner)
    # the two runners share a host's data folder: neither may start while the other's app runs on it
    for app in dict.fromkeys([args.app, APPKIT_APP, native_app_default()]):
        pids = native_pids(app)
        if pids:
            sys.exit(f"{app} is already running (pid {', '.join(map(str, pids))}); a second copy would "
                     f"share its data folder. Stop it, or wait for it to finish")
    args.maps = seed_maps_source(args, runner, bundle_id)
    if not (data / SEED_MARKER).is_file():
        seed_native_data(args, data)
    seed_native_movies(args, data)
    prepare(args, data, rewrite=True)
    limit = args.time_limit or (SUITE_LIMIT if getattr(args, "benchmark_suite", None) else default_time_limit(args))
    environment = validation_environment(args.metal_validation, args.metal_shader_validation)
    for assignment in getattr(args, "app_env", None) or []:
        name, _, value = assignment.partition("=")
        environment[name] = value
    environment = native_launch_environment(args.set, os.environ, environment)
    if "MTL_DEBUG_LAYER_WARNING_MODE" in environment:
        # an open-launched app's NSLog lands in stderr.log, which check-metal greps for validation errors,
        # while the Xcode-launched iPad runner's goes to the unified log. Both runners get the same warnings
        # (unused bindings, redundant sets), so ignore them here (Metal's default): any validation line
        # left in the native stderr.log is then an error
        environment["MTL_DEBUG_LAYER_WARNING_MODE"] = "ignore"
    launched = time.time()
    finished = launch_native(args.app, data, args.out, environment, limit)
    collect(data, args.out)
    (args.out / "runner.txt").write_text(f"{runner} {args.app}\n")
    if not finished:
        sys.exit(f"the native app was still running {limit} seconds after launch and was killed; "
                 f"logs are in {args.out}")
    log = args.out / "ios-runtime.log"
    status = game_exit(log.read_text(errors="replace")) if log.is_file() else None
    if status != 0:
        reports = collect_crash_reports(args.app, launched, args.out)
        crashed = f"; crash report: {', '.join(str(path) for path in reports)}" if reports else ""
        sys.exit(f"the game did not exit cleanly (game exit {status}); logs are in {args.out}{crashed}")
    benchmark_suite_check(args)
    print(f"results: {args.out}")


def renderer_setting(settings):
    """the display.renderer a run's --set leaves in force (DEFAULTS' "gl" without one)"""
    return set_value(settings, "display.renderer", DEFAULTS["display.renderer"]).lower()


def run(args):
    if args.simulator:
        if args.runner in OPEN_RUNNERS:
            sys.exit(f"--simulator runs the simulator app; drop --runner {args.runner}")
        if args.runner is None:
            args.runner = "ipad"
        run_simulator(args)
        return
    if args.runner is None:
        args.runner = "catalyst"
        print("runner: catalyst (the default); --runner appkit runs Metal runs on the AppKit app", flush=True)
    if args.runner in OPEN_RUNNERS:
        if args.team or args.xiso:
            sys.exit(f"--runner {args.runner} needs no --team, and seeds its data folder from --maps, not --xiso")
        if args.runner == "appkit" and renderer_setting(args.set) != "metal":
            sys.exit("--runner appkit has no OpenGL ES: set display.renderer=\"metal\", or use --runner catalyst")
        run_native(args)
        return
    args.bundle_id = args.bundle_id or "org.steverice.visr.macrunner"
    if not args.team:
        sys.exit("--runner ipad needs --team")
    args.app = args.app or ROOT / "build/ios/app-device/Release-iphoneos/VISR.app"
    if not (args.app / app_executable(args.app)).is_file():
        sys.exit(f"no CMake-built app at {args.app}; run tools/ios_build.py --team ... first")
    build_wrapper(args)
    documents = container_documents(args)
    prepare(args, documents, rewrite=args.fresh_config)
    launch(documents)
    limit = args.time_limit or (SUITE_LIMIT if getattr(args, "benchmark_suite", None) else default_time_limit(args))
    finished = wait_for(lambda: not running(), limit)
    if not finished:
        subprocess.run(["pkill", "-x", TARGET])
    collect(documents, args.out)
    if not finished:
        sys.exit(f"{TARGET} was still running {limit} seconds after launch and was killed; "
                 f"logs are in {args.out}")
    benchmark_suite_check(args)
    print(f"results: {args.out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="run the game once and collect its results")
    run_parser.add_argument("--team", help="Apple development team ID (--runner ipad only)")
    run_parser.add_argument("--runner", choices=("appkit", "catalyst", "native", "ipad"), default=None,
                            help="appkit: the AppKit app (tools/macos_build.py --data-packs off), Metal only; "
                                 "catalyst (or its old name native): the Mac Catalyst test host (tools/ios_build.py "
                                 "--mac), OpenGL ES and Metal; both started with open on the host's shared data "
                                 "folder. Without --runner (and --simulator) the run uses catalyst; "
                                 'ipad: the "Designed for iPad" app, installed and started by Xcode, which needs --team')
    run_parser.add_argument("--bundle-id",
                            help="ipad: the runner's bundle ID (default org.steverice.visr.macrunner); "
                                 "appkit, catalyst: checked against the app's own")
    run_parser.add_argument("--app", type=Path,
                            help="the CMake-built device app (tools/ios_build.py --team ...; the default), or "
                                 "with --simulator the simulator app (default: the visionOS one; an Apple TV "
                                 "simulator takes build/tvos/app-simulator/Release-appletvsimulator/VISR.app)")
    run_parser.add_argument("--simulator", metavar="UDID",
                            help="run the simulator app in this simulator (xcrun simctl list devices)")
    run_parser.add_argument("--maps", type=Path,
                            help="a folder of extracted maps: with --simulator, copied into a new container; "
                                 "with --runner appkit or catalyst, cloned into a new data folder, in place of importing "
                                 "--xiso (appkit falls back to the Catalyst runner's seeded folder)")
    run_parser.add_argument("--out", type=Path, required=True, help="folder to copy the results to")
    run_parser.add_argument("--xiso", type=Path, help="the player's XISO, imported on the first run")
    run_parser.add_argument("--exit-after", type=float, default=60.0,
                            help="seconds before the game quits; of game time (30 frames each) "
                                 "with debug.fixed_timestep, and once a scripted debug.test_input has begun (counted from "
                                 "the frame its first screen came up)")
    run_parser.add_argument("--time-limit", type=float, default=0.0,
                            help="seconds after launch before the run is killed (default --exit-after + 120, longer for a scripted press "
                                 "input: its --exit-after * 30 frames take that long at 5 frames a second); "
                                 "with debug.fixed_timestep --exit-after counts seconds of game time, 30 frames each "
                                 "(600 = 18,000 frames), which validation slows")
    run_parser.add_argument("--set", action="append", default=[], metavar="SECTION.KEY=VALUE",
                            help="a config.toml setting, value in TOML syntax (repeatable)")
    run_parser.add_argument("--app-env", action="append", default=[], metavar="NAME=VALUE",
                            help="native runner: a variable for the app's own environment (not a setting)")
    run_parser.add_argument("--benchmark-suite", metavar="MODE",
                            help="run the device benchmark's suite (debug.benchmark_suite) in place of a timed run: "
                                 "the game quits when the suite is over (--exit-after is ignored; --time-limit bounds "
                                 "it, 90 minutes by default) and its journal, runs and report.json land in OUT/benchmark")
    run_parser.add_argument("--init", action="append", default=[], metavar="COMMAND",
                            help="a console command for init.txt, e.g. 'map_name a10' (repeatable)")
    run_parser.add_argument("--screenshot-every", type=int, default=0, metavar="N")
    run_parser.add_argument("--screenshot-clock", choices=(SCREENSHOT_CLOCK_DEFAULT, "ticks"), default=SCREENSHOT_CLOCK_DEFAULT,
                            help="what --screenshot-every counts (debug.screenshot_clock): presented frames from launch "
                                 "(frameNNNNN, the default) or game ticks (tickNNNNN). Use ticks to compare launches of one "
                                 "replay: the frames before the game starts vary between launches, the ticks do not")
    run_parser.add_argument("--dump-shaders", action="store_true")
    run_parser.add_argument("--record-shader-lists", action="store_true",
                            help="append the shaders and pipelines made while drawing to runner/shader-lists/MAP.txt "
                                 "(tools/shader_lists.py merges them into port/shader-lists)")
    run_parser.add_argument("--replay", type=Path, help="a folder of recorded .vsh/.key shader inputs")
    run_parser.add_argument("--metal-validation", action="store_true",
                            help="turn on Metal's API validation (for display.renderer=\"metal\" runs)")
    run_parser.add_argument("--metal-shader-validation", action="store_true",
                            help="turn on Metal's shader validation too (slow: a10 needs a longer --time-limit)")
    run_parser.add_argument("--fresh-config", action="store_true", default=os.environ.get("HALO_FRESH_CONFIG") == "1",
                            help="iPad runner: write config.toml from the defaults and this run's settings instead of "
                                 "merging into the container's file (parity: a container shared with other branches "
                                 "carries their settings); the native runner always does. "
                                 "HALO_FRESH_CONFIG=1 turns it on")
    compare_parser = commands.add_parser("compare", help="compare two result folders")
    compare_parser.add_argument("a", type=Path)
    compare_parser.add_argument("b", type=Path)
    compare_parser.add_argument("--tolerance", type=int, default=0, help="pixels a frame may differ by")
    compare_parser.add_argument("--channel-tolerance", type=int, default=0, metavar="LEVELS",
                                help="channel difference a pixel may have and still match (0-255)")
    compare_parser.add_argument("--fraction", type=float, default=0.0,
                                help="fraction of a frame's pixels that may differ (overrides a smaller --tolerance)")
    compare_parser.add_argument("--ignore-gl-calls", action="store_true",
                                help="compare gpu_stats without the GL call totals")
    compare_parser.add_argument("--ignore-immediate-draws", action="store_true",
                                help="compare gpu_stats without the immediate-draw counts (debug.immediate_merge lowers them "
                                     "on purpose; everything else, screenshots and shaders included, is compared)")
    compare_parser.add_argument("--across-backends", action="store_true",
                                help="a GL run against a Metal run: shader inputs, not sources; capabilities; no GL calls")
    compare_parser.add_argument("--region", type=parse_region, metavar="X0,Y0,X1,Y1",
                                help="compare only this part of each frame, as fractions from its top left")
    inputs_parser = commands.add_parser("compare-inputs",
                                        help="compare what two runs were given: the log lines that name their "
                                             "inputs, and config.toml (the native runner's parity runs)")
    inputs_parser.add_argument("a", type=Path)
    inputs_parser.add_argument("b", type=Path)
    args = parser.parse_args()
    if args.command == "run" and args.set:
        # a value the game does not accept runs as its default, so the run would not be the one asked for
        refused = set_check.problems(args.set, bare_strings=True)
        if refused:
            sys.exit("\n".join(f"--set: {text}" for text in refused))
    if args.command == "run":
        run(args)
    elif args.command == "compare-inputs":
        problems = compare_inputs(args.a, args.b)
        print("\n".join(problems) if problems else "match")
        sys.exit(1 if problems else 0)
    else:
        problems = compare(args.a, args.b, args.tolerance, args.ignore_gl_calls, args.channel_tolerance,
                           args.fraction, args.across_backends, args.region, args.ignore_immediate_draws)
        print("\n".join(problems) if problems else "match")
        sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
