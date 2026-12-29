"""tools/render_replay.py and tools/gpu_interface_hash.py: a capture's header, staleness and frame comparison"""
import gzip
import struct

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import gpu_interface_hash, render_replay  # noqa: E402


def capture_bytes(interface_hash=0x11, front_end_hash=0x22, shader_language=1, first=600, count=30, label=b"metal a10",
                  text=b"validation=0\nrecords=end,texture_create,draw\nincomplete=unsupported-call,output-changed\n", format=4):
    capabilities = struct.pack("<8BH6BI4x", 1, 1, 0, 0, 0, 0, 1, 1, shader_language, 0, 0, 0, 0, 0, 0, 4096)
    return render_replay.pack_header(capabilities, text, format, interface_hash, front_end_hash, 0x1002, first, count, b"ab12",
                                     label)


def end_record(frames=30, draws=900, incomplete=(0, 0)):
    layout = render_replay.end_struct(len(incomplete))
    return struct.pack("<II", render_replay.END_RECORD, layout.size) + layout.pack(
        frames, draws, 5, 7, 1 << 20, 2 << 20, 0x1234, *incomplete, 0)


def test_stream_counts_and_refusals(tmp_path):
    path = tmp_path / "s.capture"
    draw = struct.pack("<II", 3, 8) + b"\0" * 8
    # as gpu_capture.c joins a file: the header, then the sections, each a gzip member of its own
    path.write_bytes(gzip.compress(capture_bytes()) + gzip.compress(draw * 2) + gzip.compress(draw + end_record()))
    header, counts, end = render_replay.read_stream(path)
    assert counts == {"draw": (3, 24)} and end["frames"] == 30 and end["stream"] == "0000000000001234"
    assert render_replay.refusal(header, end) is None
    path.write_bytes(gzip.compress(capture_bytes() + draw + end_record(incomplete=(2, 0))))
    header, _, end = render_replay.read_stream(path)
    assert end["incomplete"] == {"unsupported-call": 2} and "unsupported-call x2" in render_replay.refusal(header, end)
    path.write_bytes(gzip.compress(capture_bytes() + draw))
    header, _, end = render_replay.read_stream(path)
    assert end is None and "no end record" in render_replay.refusal(header, end)
    path.write_bytes(gzip.compress(capture_bytes(text=b"validation=1\nrecords=end\nincomplete=a,b\n") + end_record()))
    assert "render validation build" in render_replay.refusal(*render_replay.read_stream(path)[::2])


def test_end_record_is_sized_by_the_header_reasons(tmp_path):
    # bug class: a reader with its own idea of how many incomplete reasons a build has
    assert render_replay.end_struct(8).size == 80 and render_replay.end_struct(9).size == 88
    path = tmp_path / "s.capture"
    path.write_bytes(gzip.compress(capture_bytes() + end_record(incomplete=(0, 0, 0))))
    try:
        render_replay.read_stream(path)
    except ValueError as error:
        assert "2 incomplete reasons" in str(error)
    else:
        raise AssertionError("an end record of another size was read")


def test_every_measuring_command_refuses(tmp_path):
    # bug class: a rule that keeps a stream out of benchmarks, applied by one command and not the others
    import argparse
    assert render_replay.result_refusal({"frames": 300, "validation": 0, "incomplete": 0}) is None
    assert "render validation build" in render_replay.result_refusal({"validation": 1})
    assert "incomplete 2" in render_replay.result_refusal({"incomplete": 2})
    replay, shots = tmp_path / "replay", tmp_path / "shots"
    replay.mkdir()
    shots.mkdir()
    (replay / "result.txt").write_text("status 0\nmode serial\npasses 1\nvalidation 1\n")
    (replay / "timing.csv").write_text("pass,frame,began_ns,present_called_ns,ended_ns,cpu_ns,draws\n")
    (replay / "cbgpu.bin").write_bytes(render_replay.HOOK_MAGIC + b"\0" * 56)
    summary = tmp_path / "a.json"
    summary.write_text('{"method": "x", "per_frame": [], "problems": {"validation": 1}}')
    for command, arguments in ((render_replay.command_pixels, dict(replay=replay, shots=shots, out=None)),
                               (render_replay.command_gpu, dict(folder=replay, out=tmp_path / "out.json")),
                               (render_replay.command_paired, dict(a=summary, b=summary, out=None, from_frame=0,
                                                                   percent=2.0))):
        try:
            command(argparse.Namespace(force=False, **arguments))
        except SystemExit as stop:
            assert "not for benchmarks or picture checks" in str(stop.code), command.__name__
        else:
            raise AssertionError(f"{command.__name__} used a render validation build's stream")


def test_pixels_pairs_frames_by_number(tmp_path):
    import argparse
    replay, shots = tmp_path / "replay", tmp_path / "shots"
    replay.mkdir()
    shots.mkdir()
    (replay / "frame00600.png").write_bytes(b"x")
    (shots / "frame00601.png").write_bytes(b"x")
    try:
        render_replay.command_pixels(argparse.Namespace(force=False, replay=replay, shots=shots, out=None))
    except SystemExit as stop:
        assert "no screenshot of 1 of the 1 replayed frames" in str(stop.code)
    else:
        raise AssertionError("a replayed frame was compared with another frame's screenshot")


def capture_settings_table(directory):
    """capture_settings.h's table, as a program built with the header prints it: {name: (kind, fallback)}. The
    program also holds the fallbacks the backend names by a constant against those constants"""
    import subprocess
    sys.path.insert(0, str(mac_run_root() / "tools"))
    from probekit import cc
    c_file, binary = Path(directory) / "table.c", Path(directory) / "table"
    c_file.write_text(r"""
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "capture_settings.h"
#include "frame_pacer.h"
#include "hdr_light.h"
int main(void) {
    static const char *const kinds[] = { "TEXT", "BOOLEAN", "REAL", "INTEGER" };
    size_t index;
    assert(atof(capture_setting_named("debug.hdr_ceiling")->fallback) == HDR_CEILING);
    assert(atol(capture_setting_named("display.late_start_rate")->fallback) == FRAME_PACER_EXTENDED_RATE);
    for (index = 0; index < CAPTURE_SETTINGS; index++)
        printf("%s %s %s\n", capture_backend_settings[index].name, kinds[capture_backend_settings[index].kind],
            capture_backend_settings[index].fallback[0] ? capture_backend_settings[index].fallback : "-");
    return 0;
}
""")
    cc.build([c_file], output=binary, apple=True, sanitize=True, options=["-O1"],
             includes=[mac_run_root() / "port/ios/host", mac_run_root() / "port/linux/src"])
    lines = subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout.splitlines()
    return {name: (kind, "" if fallback == "-" else fallback) for name, kind, fallback in (line.split() for line in lines)}


# the files whose own reads of config.toml decide what the Metal backend draws or when: the backend and its pacer
BACKEND_SOURCES = ("gpu_metal.m", "host_frame_pacer.c")


def backend_reads():
    """[(kind, name, fallback text)] of every host_config_* read in BACKEND_SOURCES"""
    import re
    text = "".join((mac_run_root() / "port/ios/host" / name).read_text() for name in BACKEND_SOURCES)
    return re.findall(r'host_config_([a-z_]+)\("([a-z_.0-9]+)",\s*([^,)]+)', text)


def test_capture_lists_every_setting_the_metal_backend_reads(tmp_path):
    # bug class: a setting the backend or its pacer reads itself that a capture does not record, so a replay may read
    # another value
    listed = set(capture_settings_table(tmp_path))
    read = {name for _, name, _ in backend_reads()}
    # read and not part of what is drawn or when: logs, statistics, timing lines and where screenshots go
    exempt = {"debug.frame_log", "debug.gpu_stats", "debug.screenshot_directory", "debug.screenshot_raw", "debug.present_times"}
    assert read - listed - exempt == set(), "add to capture_backend_settings (capture_settings.h), or exempt here"
    assert not exempt & listed and exempt <= read


def test_capture_settings_fall_back_as_the_backend_does(tmp_path):
    # bug class: a replay counted a key the game wrote as its default ("0") against an absent key ("") as a different
    # setting (iPad Air 4, Dec 6). The comparison resolves each key's fallback, so the table's kind and fallback must
    # be the ones the backend's own read uses
    table = capture_settings_table(tmp_path)
    kinds = {"string": "TEXT", "boolean": "BOOLEAN", "real": "REAL", "integer": "INTEGER"}
    checked = 0
    for kind, name, fallback in backend_reads():
        if name not in table:
            continue
        assert table[name][0] == kinds[kind], f"{name} is read as {kind}"
        fallback = fallback.strip()
        if fallback.isidentifier():
            continue    # a constant: the table's program holds it against the constant itself
        if kind == "string":
            expected = fallback.strip('"')
        elif kind == "boolean":
            expected = {"0": "false", "false": "false", "NO": "false"}.get(fallback, "true")
        elif kind == "integer":
            expected = str(int(float(fallback)))
        else:
            expected = repr(float(fallback)).removesuffix(".0")
        assert table[name][1] == expected, f"{name} falls back on {expected} in the backend, {table[name][1]} in the table"
        checked += 1
    assert checked >= 17


def build_and_run(tmp_path, name, program, includes):
    import subprocess
    sys.path.insert(0, str(mac_run_root() / "tools"))
    from probekit import cc
    c_file, binary = tmp_path / f"{name}.c", tmp_path / name
    c_file.write_text(program)
    cc.build([c_file], output=binary, apple=True, sanitize=True, options=["-O1"], includes=includes)
    subprocess.run([str(binary)], check=True)


def test_a_hold_waits_the_game_s_blanks_on_the_vertical_blank_clock(tmp_path):
    # bug class: a replay that does not hold where the game held for its frame rate (an A10X iPad at 30 frames a
    # second, Dec 6). The game's blank and the replay's hold are one 60 Hz clock (vertical_blank_clock.h)
    build_and_run(tmp_path, "clock", r"""
#include <assert.h>
#include <time.h>
/* a clock of the test's own: no real sleeps, so a busy host cannot move the counts */
static struct timespec fake_now;
static int sleeps;
static void fake_read(struct timespec *now) { *now = fake_now; }
static void fake_sleep(const struct timespec *at) {
    sleeps++;
    if (at->tv_sec > fake_now.tv_sec || (at->tv_sec == fake_now.tv_sec && at->tv_nsec > fake_now.tv_nsec)) fake_now = *at;
}
static void work(long nanoseconds) {
    fake_now.tv_nsec += nanoseconds;
    while (fake_now.tv_nsec >= 1000000000L) { fake_now.tv_nsec -= 1000000000L; fake_now.tv_sec++; }
}
#define VERTICAL_BLANK_NOW(now) fake_read(now)
#define VERTICAL_BLANK_SLEEP_UNTIL(at) fake_sleep(at)
#include "vertical_blank_clock.h"
#define BLANK VERTICAL_BLANK_NANOSECONDS
int main(void) {
    struct vertical_blank_clock clock = { { 0, 0 }, 0 };
    struct vertical_blank_hold hold = { { { 0, 0 }, 0 }, 0, 1 };
    unsigned long since;
    fake_now.tv_sec = 1000;
    vertical_blank_clock_start(&clock);
    /* two blanks from the start: two sleeps, to the second blank */
    since = vertical_blank_clock_hold(&clock, clock.count, 2);
    assert(since == 2 && sleeps == 2);
    /* a frame that works three and a half blanks past a hold of two waits for nothing and counts the three blanks it
    worked through */
    sleeps = 0;
    work(3 * BLANK + BLANK / 2);
    since = vertical_blank_clock_hold(&clock, since, 2);
    assert(since == 5 && sleeps == 0);
    /* the next hold of two sleeps twice, to the seventh blank */
    since = vertical_blank_clock_hold(&clock, since, 2);
    assert(since == 7 && sleeps == 2);
    /* a frame that worked one blank: the hold sleeps once more */
    sleeps = 0;
    work(BLANK + 1000);
    since = vertical_blank_clock_hold(&clock, since, 2);
    assert(since == 9 && sleeps == 1);
    /* a replay's holds: a pass's first record starts the clock and waits for nothing */
    vertical_blank_hold_reset(&hold);
    sleeps = 0;
    assert(vertical_blank_hold_record(&hold, 9) == 0 && sleeps == 0);
    /* the next waits its blanks, and the one after counts from there */
    assert(vertical_blank_hold_record(&hold, 2) == 2 && sleeps == 2);
    assert(vertical_blank_hold_record(&hold, 2) == 2 && sleeps == 4);
    /* a new pass starts again */
    vertical_blank_hold_reset(&hold);
    assert(vertical_blank_hold_record(&hold, 2) == 0 && sleeps == 4);
    return 0;
}
""", [mac_run_root() / "port/linux/src"])


def test_the_vertical_blank_sleep_reaches_its_time(tmp_path):
    # the one real sleep under the clock: it ends at or after the time asked (lower bound only: a busy host may run over)
    build_and_run(tmp_path, "sleep", r"""
#include <assert.h>
#include "vertical_blank_clock.h"
int main(void) {
    struct timespec at, now;
    clock_gettime(CLOCK_MONOTONIC, &at);
    at.tv_nsec += 20000000L;
    if (at.tv_nsec >= 1000000000L) { at.tv_nsec -= 1000000000L; at.tv_sec++; }
    vertical_blank_sleep_until(&at);
    clock_gettime(CLOCK_MONOTONIC, &now);
    assert(now.tv_sec > at.tv_sec || (now.tv_sec == at.tv_sec && now.tv_nsec >= at.tv_nsec));
    return 0;
}
""", [mac_run_root() / "port/linux/src"])


def test_the_game_s_blank_hold_and_its_blanks(tmp_path):
    # bug classes: a hold flag that never clears turns every fixed-timestep sleep into a real one; one that is never
    # set spins the core in the blank hold; a hold record of the count, not the blanks since the hold before
    build_and_run(tmp_path, "frame_hold", r"""
#include <assert.h>
#include "frame_hold.h"
int main(void) {
    struct frame_hold hold = { 0, 0, 0 };
    assert(!frame_hold_sleeps(&hold));
    /* a hold not on the blank (the 33 ms Sleep with the throttle off): no real sleep, no record */
    assert(frame_hold_ended(&hold, 100) == -1 && !frame_hold_sleeps(&hold));
    /* the blank hold: sleeps for real while on, records 0 the first time, then the blanks since the one before */
    frame_hold_on_blank(&hold);
    assert(frame_hold_sleeps(&hold));
    assert(frame_hold_ended(&hold, 120) == 0 && !frame_hold_sleeps(&hold));
    frame_hold_on_blank(&hold);
    assert(frame_hold_ended(&hold, 122) == 2);
    /* a hold off the blank between them changes nothing */
    assert(frame_hold_ended(&hold, 123) == -1);
    frame_hold_on_blank(&hold);
    assert(frame_hold_ended(&hold, 125) == 3 && !frame_hold_sleeps(&hold));
    return 0;
}
""", [mac_run_root() / "port/linux/src"])
    # only the rasterizer throttle's hold waits on the blank; the 33 ms Sleep's (throttle off) keeps the virtual sleep
    sys.path.insert(0, str(mac_run_root() / "tools"))
    from probekit import source as probe_source
    main = mac_run_root() / "source/main/main.c"
    probe_source.assert_reaches(main, "main_rasterizer_throttle", "halo_frame_hold_on_blank", depth=1)
    assert "halo_frame_hold_on_blank" not in probe_source.function(main, "main_update_time")


def test_which_replays_wait_at_holds(tmp_path):
    # bug class: the hold decision read the header's text "fixed_timestep=true", so a launch that asked for the fixed
    # timestep as 1, on or TRUE, or an offscreen benchmark's launch (debug.benchmark_offscreen), replayed without its
    # holds. The decision is the capture's own initialize flags, whatever the launch wrote
    build_and_run(tmp_path, "holds", r"""
#include <assert.h>
#include "capture_settings.h"
int main(void) {
    const uint32_t fixed = GPU_INITIALIZE_FIXED_TIMESTEP | GPU_INITIALIZE_METAL, real = GPU_INITIALIZE_METAL;
    assert(capture_replay_holds(fixed, CAPTURE_REPLAY_SERIAL));
    assert(!capture_replay_holds(fixed, CAPTURE_REPLAY_STEP) && !capture_replay_holds(fixed, CAPTURE_REPLAY_PACED));
    assert(!capture_replay_holds(real, CAPTURE_REPLAY_SERIAL));
    return 0;
}
""", [mac_run_root() / "port/ios/host"])
    # the flags come from the capture's header struct, not its text: the replay passes header.initialize_flags
    sys.path.insert(0, str(mac_run_root() / "tools"))
    from probekit import source as probe_source
    probe_source.assert_reaches(mac_run_root() / "port/ios/host/host_render_replay.c", "host_render_replay",
                                "initialize_flags, replay.mode", depth=1)


def test_capture_header_value(tmp_path):
    build_and_run(tmp_path, "header", r"""
#include <assert.h>
#include <string.h>
#include "capture_settings.h"
int main(void) {
    const char *header = "validation=1\nframe_rate_extra=9\nframe_rate=30\nset.debug.texture_astc=auto\nlast=end";
    char value[64];
    assert(capture_header_value(header, "frame_rate", value, sizeof(value)) && !strcmp(value, "30"));
    assert(capture_header_value(header, "validation", value, sizeof(value)) && !strcmp(value, "1"));
    assert(capture_header_value(header, "set.debug.texture_astc", value, sizeof(value)) && !strcmp(value, "auto"));
    assert(capture_header_value(header, "last", value, sizeof(value)) && !strcmp(value, "end"));
    assert(!capture_header_value(header, "frame", value, sizeof(value)));
    assert(!capture_header_value(header, "missing", value, sizeof(value)));
    return 0;
}
""", [mac_run_root() / "port/ios/host"])


def test_the_replay_and_the_capture_use_the_shared_rules():
    # the call sites forward to capture_settings.h, whose rules the program below tests; that each forwards is checked
    # here (a call site that kept its own compare or its own cap would not reach these)
    sys.path.insert(0, str(mac_run_root() / "tools"))
    from probekit import source as probe_source
    host = mac_run_root() / "port/ios/host"
    probe_source.assert_reaches(host / "host_gpu_dispatch.c", "capture_describe", "capture_settings_describe", depth=1)
    probe_source.assert_reaches(host / "host_gpu_dispatch.c", "capture_describe", "frame_rate_requested", depth=1)
    probe_source.assert_reaches(host / "host_render_replay.c", "settings_differ", "capture_settings_differ", depth=1)
    probe_source.assert_reaches(host / "host_render_replay.c", "replay_frame_begin", "capture_frame_rate_apply", depth=1)
    probe_source.assert_reaches(host / "host_render_replay.c", "host_render_replay", "capture_replay_pacing", depth=1)
    probe_source.assert_reaches(host / "host_render_replay.c", "replay_on_hold", "vertical_blank_hold_record", depth=1)
    probe_source.assert_reaches(host / "host_render_replay.c", "replay_on_hold", "holds_wanted", depth=1)
    probe_source.assert_reaches(host / "host_render_replay.c", "host_render_replay", "replay_on_hold", depth=1)
    probe_source.assert_reaches(mac_run_root() / "port/linux/src/d3d8_device.c", "halo_frame_holding", "frame_hold_sleeps", depth=1)
    probe_source.assert_reaches(mac_run_root() / "port/linux/src/d3d8_device.c", "halo_frame_hold_end", "frame_hold_ended(", depth=1)
    probe_source.assert_reaches(host / "host_render_replay.c", "replay_frame_begin", "vertical_blank_hold_reset", depth=1)
    probe_source.assert_reaches(host / "host_render_replay.c", "host_render_replay", "capture_replay_holds", depth=1)
    probe_source.assert_reaches(host / "host_gpu_dispatch.c", "host_frame_hold_blanks", "gpu_capture_hold", depth=1)


def test_capture_settings_compare_as_the_backend_uses_them(tmp_path):
    # bug classes: a setting compared by its config text, not its value (iPad Air 4, Dec 6); a replay that does not
    # hold the recorded run's frame rate cap (A10X iPad, Dec 6)
    import subprocess
    sys.path.insert(0, str(mac_run_root() / "tools"))
    from probekit import cc
    c_file, binary = tmp_path / "settings.c", tmp_path / "settings"
    c_file.write_text(r"""
#include <assert.h>
#include <string.h>
#include "capture_settings.h"
/* a configuration: "name=value" lines; an absent key reads "" */
static const char *config;
static void read_config(void *context, const char *name, char *out, size_t size) {
    const char *at = config;
    size_t length = strlen(name);
    (void)context;
    out[0] = 0;
    while (at && *at) {
        const char *end = strchr(at, '\n');
        if (!strncmp(at, name, length) && at[length] == '=')
            snprintf(out, size, "%.*s", (int)((end ? end : at + strlen(at)) - at - length - 1), at + length + 1);
        at = end ? end + 1 : NULL;
    }
}
static int reported;
static void report(void *context, const char *name, const char *recorded, const char *now) {
    (void)context; (void)name; (void)recorded; (void)now;
    reported++;
}
static int same(const char *name, const char *a, const char *b) {
    char x[256], y[256];
    return capture_setting_same(name, a, b, x, y);
}
static int applied_cap = -100;
static void apply(int cap) { applied_cap = cap; }
int main(void) {
    char header[8192] = "";
    struct capture_replay_pacing pacing;
    int applied = 0;
    /* written out as the default against absent, and spellings of one value: the same */
    assert(same("debug.frame_load_gpu", "0", ""));
    assert(same("debug.frame_load_gpu", "0.0", "0"));
    assert(same("debug.hdr_ceiling", "", "3.0"));
    assert(same("debug.metal_scene_park", "", "true"));
    assert(same("debug.visibility_any_sample", "", "false"));
    assert(same("debug.texture_astc", "", "auto"));
    assert(same("display.late_start_rate", "", "60"));
    assert(same("display.late_start_rate", "060", "60"));
    /* a value that is not the default: different; an unlisted name compares as text */
    assert(!same("debug.frame_load_gpu", "2", ""));
    assert(!same("debug.metal_scene_park", "false", ""));
    assert(!same("debug.visibility_any_sample", "true", ""));
    assert(!same("debug.texture_astc", "off", ""));
    assert(!same("display.late_start", "extended", ""));
    assert(!same("display.late_start_rate", "30", ""));
    assert(!same("debug.not_a_setting", "0", ""));
    assert(!capture_setting_named("debug.not_a_setting"));
    /* a header records each setting as the backend uses it: the default written out, never the raw text */
    config = "debug.frame_load_gpu=0.0\ndebug.metal_scene_park=0\n";
    capture_settings_describe(header, sizeof(header), read_config, NULL);
    assert(strstr(header, "set.debug.frame_load_gpu=0\n") && strstr(header, "set.debug.metal_scene_park=false\n"));
    assert(strstr(header, "set.debug.texture_astc=auto\n") && strstr(header, "set.display.late_start_rate=60\n"));
    /* the header against a launch: the default absent agrees; a changed value is one difference, reported */
    config = "debug.metal_scene_park=false\n";
    assert(capture_settings_differ(header, read_config, NULL, report) == 0 && reported == 0);
    assert(capture_settings_differ("set.debug.frame_load_gpu=0\nset.debug.texture_astc=off\n", read_config, NULL,
        report) == 1 && reported == 1);
    /* the frame rate cap: recorded, overridden, refused when misspelled; none for a step replay */
    const char *capped = "validation=0\nfixed_timestep=true\nframe_rate=30\nset.debug.frame_load_gpu=0\n";
    assert(!capture_replay_pacing(capped, NULL, NULL, CAPTURE_REPLAY_SERIAL, &pacing) && pacing.cap == 30);
    assert(!capture_replay_pacing(capped, "recorded", NULL, CAPTURE_REPLAY_SERIAL, &pacing) && pacing.cap == 30);
    assert(!capture_replay_pacing("frame_rate=0\n", NULL, NULL, CAPTURE_REPLAY_SERIAL, &pacing) && pacing.cap == 0);
    assert(!capture_replay_pacing("frame_rate=65535\n", NULL, NULL, CAPTURE_REPLAY_SERIAL, &pacing) && pacing.cap == -1);
    assert(!capture_replay_pacing("validation=0\n", NULL, NULL, CAPTURE_REPLAY_SERIAL, &pacing) && pacing.cap == CAPTURE_NO_FRAME_RATE);
    assert(!capture_replay_pacing(capped, "display", NULL, CAPTURE_REPLAY_SERIAL, &pacing) && pacing.cap == 0);
    assert(!capture_replay_pacing(capped, "unlimited", NULL, CAPTURE_REPLAY_SERIAL, &pacing) && pacing.cap == -1);
    assert(!capture_replay_pacing(capped, "60", NULL, CAPTURE_REPLAY_SERIAL, &pacing) && pacing.cap == 60);
    assert(capture_replay_pacing(capped, "fast", NULL, CAPTURE_REPLAY_SERIAL, &pacing));
    assert(capture_replay_pacing(capped, "60fps", NULL, CAPTURE_REPLAY_SERIAL, &pacing));
    assert(!capture_replay_pacing(capped, NULL, NULL, CAPTURE_REPLAY_STEP, &pacing) && pacing.cap == CAPTURE_NO_FRAME_RATE);
    /* paced: frames start at the cap in force; another rate beside a cap is refused; no cap, the rate given or 60 */
    assert(!capture_replay_pacing(capped, NULL, NULL, CAPTURE_REPLAY_PACED, &pacing) && pacing.cap == 30 && pacing.rate == 30.0);
    assert(capture_replay_pacing(capped, NULL, "60", CAPTURE_REPLAY_PACED, &pacing));
    assert(!capture_replay_pacing(capped, NULL, "30", CAPTURE_REPLAY_PACED, &pacing) && pacing.rate == 30.0);
    assert(!capture_replay_pacing("frame_rate=0\n", NULL, NULL, CAPTURE_REPLAY_PACED, &pacing) && pacing.rate == 60.0);
    assert(!capture_replay_pacing("frame_rate=0\n", NULL, "45", CAPTURE_REPLAY_PACED, &pacing) && pacing.rate == 45.0);
    assert(capture_replay_pacing("frame_rate=0\n", NULL, "fast", CAPTURE_REPLAY_PACED, &pacing));
    /* the cap is asked for once, as decided; none asked, nothing applied */
    capture_frame_rate_apply(&applied, 30, apply);
    assert(applied_cap == 30);
    capture_frame_rate_apply(&applied, 60, apply);
    assert(applied_cap == 30);
    applied = 0; applied_cap = -100;
    capture_frame_rate_apply(&applied, CAPTURE_NO_FRAME_RATE, apply);
    assert(applied_cap == -100 && !applied);
    return 0;
}
""")
    cc.build([c_file], output=binary, apple=True, sanitize=True, options=["-O1"], includes=[mac_run_root() / "port/ios/host"])
    subprocess.run([str(binary)], check=True)


def mac_run_root():
    return render_replay.mac_run.ROOT


def test_only_the_capture_sources_test_the_build_option():
    # A build without render capture is the build there was before it: the Metal backend, the front end and the guest
    # never test HALO_RENDER_CAPTURE, so the option cannot change their objects. (The job that records a stream also
    # compares the built gpu_metal.o and the guest between an off and an on build.)
    import re
    import subprocess
    root = mac_run_root()
    allowed = {"port/ios/host/gpu_capture.c", "port/ios/host/gpu_capture.h", "port/ios/host/gpu_replay.c",
               "port/ios/host/host_gpu_dispatch.c", "port/ios/host/host_main.m", "port/ios/host/host_render_replay.c"}
    listed = subprocess.run(["git", "ls-files", "port/*.c", "port/*.h", "port/*.m", "port/*.S", "port/*.cpp"], cwd=root,
                            capture_output=True, text=True)
    files = listed.stdout.split() if listed.returncode == 0 else []
    tested = {name for name in files if (root / name).is_file()
              and re.search(r"HALO_RENDER_CAPTURE(?![A-Z_])", (root / name).read_text(errors="replace"))}
    # (these name the setting's environment variable, a string of the same spelling)
    tested -= {"port/linux/src/port_config.c", "port/settings/setting_environment.h"}
    assert tested <= allowed, f"sources outside the capture test the build option: {sorted(tested - allowed)}"


def test_capture_header_is_part_of_the_interface_hash():
    # bug class: record numbers changed with no change to what a capture is checked against
    assert "port/ios/host/gpu_capture.h" in gpu_interface_hash.INTERFACE


def test_lead_in():
    assert render_replay.lead_in({10: False, 11: False, 12: True, 13: True}) == 2
    assert render_replay.lead_in({10: True, 11: True}) == 0
    assert render_replay.lead_in({10: True, 11: False}) is None
    # a frame that differs in the middle moves the lead-in past it
    assert render_replay.lead_in({10: True, 11: False, 12: True}) == 2


def test_frame_number_takes_the_frame_pictures_alone():
    # bug class: two pictures of one frame keyed alike, so a comparison takes whichever the folder lists last
    assert render_replay.frame_number("shots/frame00601.png") == 601
    assert render_replay.frame_number("shots/frame00601-scene.png") is None
    assert render_replay.frame_number("shots/frame00601-left.png") is None
    assert render_replay.frame_number("shots/other.png") is None


def test_frame_times_by_commit_order():
    # two passes of two frames, 10 ms apart; nanoseconds
    timing = "pass,frame,began_ns,present_called_ns,ended_ns,cpu_ns,draws\n" + "".join(
        f"{number},{frame},{start},{start + 8_000_000},{start + 9_000_000},3000000,40\n"
        for number, frame, start in ((0, 5, 1_000_000_000), (0, 6, 1_010_000_000), (1, 5, 1_030_000_000), (1, 6, 1_040_000_000)))
    buffers = sorted([
        (1.001, 1.002, 1.004),   # frame 5, pass 0
        (1.008, 1.004, 1.007),   # the same frame: its GPU interval follows on, 5 ms in all
        (1.012, 1.013, 1.014),   # frame 6, pass 0
        (1.031, 1.032, 1.0335),  # frame 5, pass 1
        (1.0385, 1.033, 1.034),  # overlaps the buffer before it: the union, not the sum
        (1.048, 1.049, 1.051),   # frame 6, pass 1, committed in its present
        (1.2, 1.2, 1.3),         # after the last frame's end: nobody's
    ])
    frames = render_replay.frame_times(timing, buffers)
    assert [(frame["pass"], frame["frame"], frame["buffers"]) for frame in frames] == [(0, 5, 2), (0, 6, 1), (1, 5, 2), (1, 6, 1)]
    assert [round(frame["gpu_ms"], 3) for frame in frames] == [5.0, 1.0, 2.0, 2.0]
    assert frames[0]["cpu_ms"] == 3.0 and frames[0]["draws"] == 40
    # a timed mode's first pass is left out
    assert [frame["pass"] for frame in render_replay.frame_times(timing, buffers, 1)] == [1, 1]
    # the window's busy time: pass 0 is 5 + 1 ms over two frames; pass 1's two overlapping buffers count once (2 ms)
    # and its last frame's 2 ms: 2 ms a frame, where the frames' own times would also be 2
    assert render_replay.busy_per_frame(timing, buffers, 1) == 2.0
    assert render_replay.busy_per_frame(timing, buffers) == 2.5
    # two frames whose buffers run at once: each frame's own time counts the shared millisecond, the window's once
    overlap = "pass,frame,began_ns,present_called_ns,ended_ns,cpu_ns,draws\n0,1,1000000000,1001000000,1002000000,0,1\n0,2,1002000000,1003000000,1004000000,0,1\n"
    both = [(1.0005, 1.001, 1.003), (1.0025, 1.002, 1.004)]
    assert [round(frame["gpu_ms"], 3) for frame in render_replay.frame_times(overlap, both)] == [2.0, 2.0]
    assert round(render_replay.busy_per_frame(overlap, both), 3) == 1.5
    summary = render_replay.summarize(frames)
    assert summary["frames"] == 4 and summary["frames_without_buffers"] == 0 and summary["gpu_p50_ms"] == 2.0


def test_hook_file(tmp_path):
    path = tmp_path / "cbgpu.bin"
    records = [struct.pack("<dddII", 2.0, 2.1, 2.2, 0, 3), struct.pack("<dddII", 1.0, 1.1, 1.2, 0, 2),
               struct.pack("<dddII", 3.0, 0.0, 0.0, 0, 0),     # never completed
               struct.pack("<dddII", 4.0, 4.0, 4.0, 0, 18)]    # a present's mark
    path.write_bytes(render_replay.HOOK_MAGIC + b"\0" * 56 + b"".join(records) + b"\0" * 8192)
    assert render_replay.read_hook(path) == [(1.0, 1.1, 1.2), (2.0, 2.1, 2.2)]
    path.write_bytes(b"CBGPU002" + b"\0" * 56 + b"".join(records))
    try:
        render_replay.read_hook(path)
    except ValueError:
        pass
    else:
        raise AssertionError("another version of the hook's file was read")


def test_hook_text_form(tmp_path):
    path = tmp_path / "gpu-hook.txt"
    head = "# clocks continuous_minus_absolute_s 0.5\n# gpu_hook buffers 4 dropped 0 classes 0=AGXBuffer:commit\n"
    variants = "# gpu_hook variants AGXBuffer:commitAndHold=0/0\n"
    lines = ("G 2.000000000 2.100000000 2.200000000 0 3\n"     # completed, carried the present
             "G 1.000000000 1.100000000 1.200000000 0 2\n"
             "G 3.000000000 0.000000000 0.000000000 0 0\n"     # never completed
             "H nominal 0.5\nP 12.0\n")
    path.write_text(head + variants + lines)
    assert render_replay.read_hook(path) == [(1.0, 1.1, 1.2), (2.0, 2.1, 2.2)]
    for bad in (head.replace("dropped 0", "dropped 3") + variants + lines,
                head + variants.replace("=0/0", "=5/1") + lines, "P 12.0\nH nominal 0.5\n"):
        path.write_text(bad)
        try:
            render_replay.read_hook(path)
        except ValueError:
            pass
        else:
            raise AssertionError(f"read a hook file it should refuse: {bad!r}")


def test_presents_in_call(tmp_path):
    # two frames; the present-carrying buffer of each commits between the present call and the frame's end
    timing = ("pass,frame,began_ns,present_called_ns,ended_ns,cpu_ns,draws\n"
              "0,1,1000000000,1008000000,1009000000,0,1\n0,2,1010000000,1018000000,1019000000,0,1\n")
    path = tmp_path / "gpu-hook.txt"
    path.write_text("G 1.001 1.002 1.004 0 2\nG 1.0085 1.009 1.010 0 3\nG 1.0185 1.019 1.020 0 3\n")
    assert render_replay.presents_in_call(timing, path) == 1.0
    # the same buffers on a clock 3 ms off: neither commit lies in its frame's present call
    path.write_text("G 1.004 1.005 1.007 0 2\nG 1.0115 1.012 1.013 0 3\nG 1.0215 1.022 1.023 0 3\n")
    assert render_replay.presents_in_call(timing, path) == 0.0
    # no buffer marked as carrying a present: nothing to check
    path.write_text("G 1.001 1.002 1.004 0 2\n")
    assert render_replay.presents_in_call(timing, path) is None


TIMING_HEAD = "pass,frame,began_ns,present_called_ns,ended_ns,cpu_ns,draws\n"


def gpu_folder(tmp_path, timing, hook_lines, name="run"):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "timing.csv").write_text(TIMING_HEAD + timing)
    (folder / render_replay.HOOK_TEXT).write_text("".join(f"G {line}\n" for line in hook_lines))
    return folder


def run_gpu(folder):
    import types
    render_replay.command_gpu(types.SimpleNamespace(folder=folder, out=folder / "out.json", force=False))
    import json
    return json.loads((folder / "out.json").read_text())


def test_gpu_refuses_a_hook_on_another_clock(tmp_path):
    # frames whose present-carrying buffers commit outside their present calls: the two clocks disagree
    timing = "0,1,1000000000,1008000000,1009000000,0,1\n0,2,1010000000,1018000000,1019000000,0,1\n"
    folder = gpu_folder(tmp_path, timing, ["1.004 1.005 1.007 0 2", "1.0115 1.012 1.013 0 3", "1.0215 1.022 1.023 0 3"])
    try:
        run_gpu(folder)
    except SystemExit as refusal:
        assert "clock" in str(refusal)
    else:
        raise AssertionError("a result on another clock was used")


def test_gpu_prefers_the_text_hook_and_counts_no_mark_as_a_present(tmp_path):
    timing = "0,1,1000000000,1008000000,1009000000,0,1\n0,2,1010000000,1018000000,1019000000,0,1\n"
    # the present-carrying buffers commit inside their calls, and the work buffers give 2 ms a frame
    folder = gpu_folder(tmp_path, timing, ["1.001 1.002 1.004 0 2", "1.0085 1.0085 1.0086 0 3",
                                           "1.011 1.012 1.014 0 2", "1.0185 1.0185 1.0186 0 3"])
    # a binary hook file beside it with other times: the text form is the one read
    records = [struct.pack("<dddII", 1.001, 1.002, 1.008, 0, 2), struct.pack("<dddII", 1.011, 1.012, 1.018, 0, 2)]
    (folder / "cbgpu.bin").write_bytes(render_replay.HOOK_MAGIC + b"\0" * 56 + b"".join(records) + b"\0" * 8192)
    out = run_gpu(folder)
    assert out["presents_in_call"] == 1.0 and round(out["gpu_p50_ms"], 2) == 2.1
    # a present's mark inside the call is not a present-carrying buffer: only marks there, the check fails
    marks = gpu_folder(tmp_path, timing, ["1.001 1.002 1.004 0 2", "1.0085 1.0085 1.0085 0 17", "1.0095 1.0096 1.0097 0 3",
                                          "1.011 1.012 1.014 0 2", "1.0185 1.0185 1.0185 0 17", "1.0195 1.0196 1.0197 0 3"],
                       name="marks")
    assert render_replay.presents_in_call((marks / "timing.csv").read_text(), marks / render_replay.HOOK_TEXT) == 0.0


def test_busy_time_runs_to_the_frame_end_and_is_the_median_of_passes():
    # three passes of one frame each; frame ends 9 ms after its start, the present is called at 8 ms
    timing = TIMING_HEAD + "".join(f"{number},5,{start},{start + 8_000_000},{start + 9_000_000},0,1\n"
                                   for number, start in ((0, 1_000_000_000), (1, 1_100_000_000), (2, 1_200_000_000)))
    buffers = sorted([
        (1.001, 1.001, 1.002),     # pass 0: 1 ms
        (1.101, 1.101, 1.102),     # pass 1: 1 ms
        (1.1085, 1.1085, 1.1095),  # pass 1: committed after the present call, before the frame's end: 1 ms more
        (1.201, 1.201, 1.205),     # pass 2: 4 ms
    ])
    # per pass 1, 2 and 4 ms: the median is 2 (the mean would be 2.33; a window ending at the present call, 1)
    assert render_replay.busy_per_frame(timing, buffers) == 2.0


def test_header_refuses_other_files(tmp_path):
    path = tmp_path / "b.capture"
    with gzip.open(path, "wb") as file:
        file.write(b"something else entirely" * 20)
    try:
        render_replay.read_header(path)
    except ValueError as error:
        assert "not a render capture" in str(error)
    else:
        raise AssertionError("a file without the magic was read as a capture")


def test_staleness():
    header = {"interface_hash": 0x11, "front_end_hash": 0x22}
    assert render_replay.staleness(header, (0x11, 0x22)) is None
    assert render_replay.staleness(header, (0x12, 0x22)) == "interface"
    assert render_replay.staleness(header, (0x11, 0x23)) == "front end"


def test_interface_hash_ignores_comments_and_spacing(tmp_path):
    (tmp_path / "a.h").write_text("/* one */\nstruct s { int a; };\n")
    first = gpu_interface_hash.source_hash(("a.h",), tmp_path)
    (tmp_path / "a.h").write_text("/* another\ncomment */\nstruct s\n{\n\tint a; // the field\n};\n")
    assert gpu_interface_hash.source_hash(("a.h",), tmp_path) == first
    (tmp_path / "a.h").write_text("struct s { int a; int b; };\n")
    assert gpu_interface_hash.source_hash(("a.h",), tmp_path) != first


def bmp(pixels, width, height):
    header = bytearray(54)
    header[:2] = b"BM"
    struct.pack_into("<I", header, 10, 54)
    struct.pack_into("<ii", header, 18, width, -height)
    struct.pack_into("<H", header, 28, 32)
    return bytes(header) + pixels


def test_compare_frames(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "frames.txt").write_text("frame00600 2x1 00000000000000aa\nframe00601 2x1 00000000000000bb\n")
    (b / "frames.txt").write_text("frame00600 2x1 00000000000000aa\nframe00601 2x1 00000000000000bb\n")
    assert render_replay.compare_frames(a, b) == []
    (b / "frames.txt").write_text("frame00600 2x1 00000000000000aa\nframe00601 2x1 00000000000000cc\n")
    (a / "frame00601.bmp").write_bytes(bmp(bytes([10, 10, 10, 255, 20, 20, 20, 255]), 2, 1))
    (b / "frame00601.bmp").write_bytes(bmp(bytes([10, 10, 10, 255, 20, 23, 20, 255]), 2, 1))
    problems = render_replay.compare_frames(a, b)
    assert len(problems) == 1 and "frame00601: 1 pixels differ" in problems[0]
    # within a tolerance (GL against Metal)
    assert render_replay.compare_frames(a, b, channel_tolerance=3) == []
    (b / "frames.txt").write_text("frame00600 2x1 00000000000000aa\n")
    assert "2 frames expected, 1 drawn" in render_replay.compare_frames(a, b)[0]
    assert render_replay.compare_frames(tmp_path / "missing", b) == [f"no frames.txt in {tmp_path / 'missing'}"]


REPEAT_WIDTH, REPEAT_TALL = 16, render_replay.REPEAT_HEIGHT


def repeat_frame(changed, by, first=0):
    """a picture REPEAT_HEIGHT lines tall whose pixels first to first + changed are by levels brighter in red"""
    return bmp(b"".join(bytes([100, 100, 100 + (by if first <= index < first + changed else 0), 255])
                        for index in range(REPEAT_WIDTH * REPEAT_TALL)), REPEAT_WIDTH, REPEAT_TALL)


def repeat_folders(tmp_path, label, got):
    a, b = tmp_path / f"a-{label}", tmp_path / f"b-{label}"
    a.mkdir()
    b.mkdir()
    (a / "frames.txt").write_text(f"frame00600 {REPEAT_WIDTH}x{REPEAT_TALL} 00000000000000aa\n")
    (b / "frames.txt").write_text(f"frame00600 {REPEAT_WIDTH}x{REPEAT_TALL} 00000000000000bb\n")
    (a / "frame00600.bmp").write_bytes(repeat_frame(0, 0))
    (b / "frame00600.bmp").write_bytes(got)
    return a, b


def test_the_repeat_bound_is_the_measured_one_and_no_more(tmp_path):
    # bug class: an exact picture check on a renderer that is not exactly repeatable. A frame is a candidate only
    # inside the measured bound: one pixel or one level past it is a problem at once.
    pixels, levels = render_replay.REPEAT_PIXELS, render_replay.REPEAT_LEVELS
    assert render_replay.repeat_pixels(REPEAT_TALL) == pixels and render_replay.repeat_pixels(1024) == pixels // 2
    assert render_replay.repeat_pixels(8) == 1

    def compared(label, changed, by, **arguments):
        within = []
        a, b = repeat_folders(tmp_path, label, repeat_frame(changed, by))
        return render_replay.compare_frames(a, b, within=within, **arguments), within

    problems, within = compared("at", pixels, levels)
    assert problems == [] and len(within) == 1 and within[0]["pixels"] == pixels and within[0]["largest"] == levels
    problems, within = compared("pixels", pixels + 1, 1)
    assert len(problems) == 1 and within == []
    problems, within = compared("levels", 1, levels + 1)
    assert len(problems) == 1 and within == []
    # the bound is for an exact comparison alone: with a channel tolerance or a fraction asked for, nothing is a
    # candidate (the caller chose its own bound)
    problems, within = compared("channel", pixels, levels, channel_tolerance=1)
    assert len(problems) == 1 and within == []
    problems, within = compared("fraction", pixels, levels, fraction=1e-9)
    assert len(problems) == 1 and within == []
    # and without a list to settle them in, nothing is a candidate either
    a, b = repeat_folders(tmp_path, "none", repeat_frame(pixels, levels))
    assert len(render_replay.compare_frames(a, b)) == 1


def test_a_difference_that_repeats_is_a_change(tmp_path):
    # bug class: a tolerance that hides a small real change. What a replay does not repeat does not come out the
    # same twice, so the same difference in a second replay fails.
    within = []
    a, b = repeat_folders(tmp_path, "odd", repeat_frame(10, 2))
    assert render_replay.compare_frames(a, b, within=within) == [] and len(within) == 1
    frame = within[0]
    passes, why = render_replay.repeat_verdict(frame, repeat_frame(0, 0))
    assert passes and "matched the record" in why
    passes, why = render_replay.repeat_verdict(frame, repeat_frame(10, 2, first=500))
    assert passes and "differed in other pixels" in why
    passes, why = render_replay.repeat_verdict(frame, repeat_frame(10, 2))
    assert not passes and "10 of the same pixels" in why
    # one pixel in common is the same difference too: "other pixels" means none shared
    passes, why = render_replay.repeat_verdict(frame, repeat_frame(10, 2, first=9))
    assert not passes and "1 of the same pixels" in why
    passes, why = render_replay.repeat_verdict(frame, repeat_frame(10, 1, first=10))
    assert passes and "differed in other pixels" in why
    # a second replay that failed settles nothing, whatever it drew
    passes, why = render_replay.repeat_verdict(frame, repeat_frame(0, 0), 3)
    assert not passes and "the second replay failed (exit 3)" in why
    passes, why = render_replay.repeat_verdict(frame, repeat_frame(render_replay.REPEAT_PIXELS + 1, 1, first=500))
    assert not passes and "past what a replay does not repeat" in why
    passes, why = render_replay.repeat_verdict(frame, None)
    assert not passes and "no picture" in why


def test_check_reports_what_it_tolerates(tmp_path):
    # check's own lines: a tolerated capture is not "ok", each tolerated frame is named, the last line counts them,
    # and a difference that repeats fails the run
    import argparse
    import contextlib
    import io
    record, odd, elsewhere = repeat_frame(0, 0), repeat_frame(10, 2), repeat_frame(10, 2, first=500)

    def checked(label, pictures, statuses=()):
        statuses = list(statuses)
        folder = tmp_path / label
        (folder / "expected" / "scene").mkdir(parents=True)
        (folder / "scene.capture").write_bytes(b"")
        (folder / "expected" / "scene" / "frames.txt").write_text(f"frame00600 {REPEAT_WIDTH}x{REPEAT_TALL} 00\n")
        (folder / "expected" / "scene" / "frame00600.bmp").write_bytes(record)
        drawn = iter(pictures)

        def replay(app, capture, out, **arguments):
            picture = next(drawn)
            Path(out).mkdir(parents=True, exist_ok=True)
            (Path(out) / "frames.txt").write_text(f"frame00600 {REPEAT_WIDTH}x{REPEAT_TALL} {'00' if picture == record else '11'}\n")
            (Path(out) / "frame00600.bmp").write_bytes(picture)
            return {"frames": 300, "draws": 9}, 1.0, statuses.pop(0) if statuses else 0

        saved = {name: getattr(render_replay, name) for name in ("replay", "build_hashes", "read_header", "staleness")}
        render_replay.replay, render_replay.build_hashes = replay, lambda: {}
        render_replay.read_header, render_replay.staleness = lambda capture: {}, lambda header, hashes: None
        output, failed = io.StringIO(), False
        try:
            with contextlib.redirect_stdout(output):
                render_replay.command_check(argparse.Namespace(set=folder, work=None, app=None, time_limit=10, record=False,
                                                               channel_tolerance=0, fraction=0.0))
        except SystemExit:
            failed = True
        finally:
            for name, value in saved.items():
                setattr(render_replay, name, value)
        assert next(drawn, None) is None, "a replay that was expected did not happen"
        return failed, output.getvalue()

    failed, text = checked("same", [record])
    assert not failed and text.startswith("ok  scene:") and "tolerated" not in text
    failed, text = checked("matched", [odd, record])
    assert not failed and text.startswith("tolerated  scene:") and "\nok " not in text
    assert "tolerated: frame00600: 10 pixels differ by at most 2" in text and "the second replay matched the record" in text
    assert "0 problems; 1 frames tolerated" in text
    failed, text = checked("elsewhere", [odd, elsewhere])
    assert not failed and text.startswith("tolerated  scene:") and "differed in other pixels" in text
    failed, text = checked("repeated", [odd, odd])
    assert failed and text.startswith("FAIL  scene:") and "of the same pixels" in text and "tolerated:" not in text
    assert "1 problems" in text and "frames tolerated" not in text
    # a second replay that exits nonzero fails the capture even when it left a picture that matches the record
    failed, text = checked("second-failed", [odd, record], statuses=(0, 3))
    assert failed and text.startswith("FAIL  scene:") and "the second replay failed (exit 3)" in text


if __name__ == "__main__":
    # tools/ios_test.py runs this file as a script: the job hosts' python has no pytest
    for name, test in sorted(globals().items()):
        if name.startswith("test_"):
            with tempfile.TemporaryDirectory() as folder:
                test(Path(folder)) if test.__code__.co_argcount else test()
    print("render replay tool tests passed")
