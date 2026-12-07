#!/usr/bin/env python3
"""Replay render captures on this Mac without the game, and check what they draw.

A render capture (port/ios/host/gpu_capture.h) is a window of frames as the calls the game made into the GPU
backend, written by a build with render capture (tools/ios_build.py --render-capture on, which a build with
--render-validation on includes) when debug.render_capture names a folder and debug.render_capture_frames the
windows. This tool starts the same app with a capture instead of the game: it draws the frames into the backend the
capture was made on, saves them or times them, and exits.

    render_replay.py info CAPTURE...            what each file holds, and whether it is whole
    render_replay.py replay CAPTURE --out DIR   replay one file: frames (PNG), frames.txt, timing.csv, result.txt, logs
                     [--mode step|serial|paced] [--passes N] [--rate FPS] [--hook-lib LIB]
    render_replay.py pixels REPLAY SHOTS        a step replay's frames against the game's own screenshots of the same
                                                frames: which match exactly, and the stream's lead-in
    render_replay.py gpu DIR [--out FILE]       GPU time and backend CPU time per frame, from a replay's or a timed
                                                game run's timing.csv and the command-buffer hook's file
    render_replay.py paired A.json B.json       two such results frame by frame (a replay against the game)
    render_replay.py check SET [--record]       replay every capture of a set and compare with the set's records
    render_replay.py fuzz CAPTURE --seeds N     replay with calls replaced by wrong ones; the validator must refuse each
    render_replay.py across DIR_A DIR_B         compare two replays' frames within a tolerance (GL against Metal)

Replay modes: "step" reads every frame's picture back, for picture checks; "serial" makes the command buffers a
fixed-timestep run of the game makes, for GPU time compared frame by frame with such a run (both with the backend's
pacing off; on an iPhone or iPad the display still takes one frame a refresh, so both run at the display's rate there);
"paced" presents as the game does, at --rate frames a second. A timed mode plays the window --passes times (3 unless said) and its first pass
is never measured: it compiles what the window needs. GPU time comes from the command-buffer hook, an insert
library named by --hook-lib or CBGPU_LIB that writes cbgpu.bin beside the results; on an iPhone or iPad the same
hook writes a text form, which `gpu` reads as gpu-hook.txt. `gpu` refuses a result whose present-carrying buffers
were not committed inside their frames' present calls: the hook's clock and the frame times' must be one.
`gpu` also gives `gpu_busy_per_frame_ms`, the GPU's busy time over the whole window over its frames: a replay can
overlap consecutive frames' buffers where the game did not, which raises each frame's own GPU time and not this.

A replay's times leave out the simulation and the front end's translation. They are not the game's frame times and
never go where a benchmark of the game goes.

A set is a folder of captures beside the baselines, never in the repository (captures hold the game's own
textures and models):

    SET/NAME.capture                    e.g. a10-metal-00600.capture
    SET/expected/NAME/frames.txt        each frame's size and hash, as this Mac's GPU drew it
    SET/expected/NAME/frameNNNNN.png    the window's last frame

`check --record` writes the expected folders; `check` compares against them and exits 1 on any difference, any
validation failure, or a capture the build refuses as stale. Records belong to the GPU that drew them: keep a
set per host, as the GL records are kept.
"""

import argparse
import bisect
import gzip
import json
import re
import os
import plistlib
import shutil
import statistics
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_run  # noqa: E402  (the native runner's launch and comparison helpers)
import game_perf_reports  # noqa: E402  (percentile)

MAGIC = b"VISRCAP\0"
FORMAT = 3
# struct gpu_capture_header up to its capabilities, whose size the header itself gives
HEADER_HEAD = struct.Struct("<8sIII6II")
HEADER_TAIL = struct.Struct("<II68s64sI")
END_RECORD = 1
# the command-buffer hook's file: this magic, a 64-byte header, 32-byte records
HOOK_MAGIC = b"CBGPU001"
# the hook's text form (an iPhone's or iPad's): "G <commit s> <GPU start s> <GPU end s> <class> <flags>" a buffer
HOOK_TEXT = "gpu-hook.txt"
# a buffer's flags: it carried the frame's present, it completed, a present's mark (no buffer)
HOOK_PRESENT, HOOK_COMPLETED, HOOK_MARK = 1, 2, 16
# the share of frames whose present-carrying buffer must commit inside the frame's present call (the clock check)
PRESENTS_IN_CALL = 0.95


def end_struct(reasons):
    """struct gpu_capture_end for a build with this many incomplete reasons (the count the header's text names)"""
    fixed = struct.Struct(f"<II2I2QQ{reasons}II4x")
    return struct.Struct(fixed.format + f"{-fixed.size % 8}x")


def pack_header(capabilities, text=b"", format=FORMAT, interface_hash=0, front_end_hash=0, flags=0, first=0, count=0,
                guest=b"", label=b""):
    """a header's bytes with its text, as gpu_capture.c writes them (for tests)"""
    text += b"\0" * (-len(text) % 4)
    return (HEADER_HEAD.pack(MAGIC, format, interface_hash, front_end_hash, 1, 2, 3, 4, 5, len(capabilities), flags)
            + capabilities + HEADER_TAIL.pack(first, count, guest, label, len(text)) + text)


def read_header_from(file):
    data = file.read(HEADER_HEAD.size)
    if len(data) < HEADER_HEAD.size:
        raise ValueError("too short to be a render capture")
    fields = HEADER_HEAD.unpack(data)
    if fields[0] != MAGIC:
        raise ValueError("not a render capture")
    if fields[1] != FORMAT:
        raise ValueError(f"capture format {fields[1]}; this tool reads format {FORMAT}")
    capabilities = file.read(fields[9])
    tail = file.read(HEADER_TAIL.size)
    if len(capabilities) < 10 or len(tail) < HEADER_TAIL.size:
        raise ValueError("too short to be a render capture")
    first, count, guest, label, text_size = HEADER_TAIL.unpack(tail)
    lines = file.read(text_size).split(b"\0")[0].decode(errors="replace").splitlines()
    text = dict(line.split("=", 1) for line in lines if "=" in line)
    return {
        "format": fields[1], "interface_hash": fields[2], "front_end_hash": fields[3], "draw_size": fields[4],
        "initialize_flags": fields[10], "backend": "metal" if struct.unpack_from("<H", capabilities, 8)[0] == 1 else "gl",
        "first_frame": first, "frame_count": count,
        "guest_sha256": guest.split(b"\0")[0].decode(errors="replace"),
        "label": label.split(b"\0")[0].decode(errors="replace"),
        "text": text, "records": [""] + text.get("records", "").split(","),
        "incomplete": [name for name in text.get("incomplete", "").split(",") if name],
    }


def read_header(path):
    """a capture's header as a dictionary; ValueError if it isn't one"""
    with gzip.open(path, "rb") as file:
        return read_header_from(file)


def read_stream(path):
    """(header, {record name: (records, payload bytes)}, end record as a dictionary or None)"""
    counts, end = {}, None
    with gzip.open(path, "rb") as file:
        header = read_header_from(file)
        names = header["records"]
        while True:
            head = file.read(8)
            if len(head) < 8:
                break
            operation, size = struct.unpack("<II", head)
            if operation == END_RECORD:
                data = file.read(size)
                layout, reasons = end_struct(len(header["incomplete"])), len(header["incomplete"])
                if len(data) != layout.size:
                    raise ValueError(f"the end record is {len(data)} bytes, and {layout.size} for the {reasons} incomplete "
                                     "reasons the header names")
                fields = layout.unpack(data)
                end = {"frames": fields[0], "draws": fields[1], "preload_records": fields[2], "frame_records": fields[3],
                       "preload_bytes": fields[4], "frame_bytes": fields[5], "stream": f"{fields[6]:016x}",
                       "incomplete": {name: number for name, number in zip(header["incomplete"], fields[7:7 + reasons])
                                      if number},
                       "incomplete_operation": fields[7 + reasons]}
                break
            file.seek(size, 1)
            name = names[operation] if operation < len(names) else f"operation {operation}"
            records, total = counts.get(name, (0, 0))
            counts[name] = (records + 1, total + size)
    return header, counts, end


def refusal(header, end):
    """why a stream is not for benchmarks or picture checks, or None"""
    if end is None:
        return "it has no end record (the run ended while it was being written)"
    if end["incomplete"]:
        return "its window is incomplete: " + ", ".join(f"{name} x{number}" for name, number in end["incomplete"].items())
    if header["text"].get("validation") == "1":
        return VALIDATION_REFUSAL
    return None


VALIDATION_REFUSAL = ("it was made by a render validation build, whose front end does not merge immediate-mode draws: "
                      "record it with a --render-capture build")
RESULT_PROBLEMS = ("unmapped", "draw_results_differ", "answers_differ", "incomplete", "settings_differ", "validation")


def result_refusal(result):
    """why a replay's result (result.txt as read_result gives it, or a gpu summary's "problems") is not for benchmarks
    or picture checks, or None: what refusal says of the stream, as the replay itself counted it, and what the replay
    found while playing"""
    problems = {key: result[key] for key in RESULT_PROBLEMS if result.get(key)}
    if not problems:
        return None
    return ", ".join(VALIDATION_REFUSAL if key == "validation" else f"{key} {value}" for key, value in problems.items())


def refuse(why, force, what):
    """exits when why is set, unless forced: every command that measures or compares goes through here"""
    if why and force:
        print(f"note: {what} is not for benchmarks or picture checks ({why}); used anyway, as asked")
    elif why:
        sys.exit(f"{what} is not for benchmarks or picture checks: {why} (--force to use it anyway)")


def build_hashes(root=mac_run.ROOT):
    """this checkout's (interface hash, front end hash), as tools/gpu_interface_hash.py computes them"""
    import gpu_interface_hash
    return (gpu_interface_hash.source_hash(gpu_interface_hash.INTERFACE, root),
            gpu_interface_hash.source_hash(gpu_interface_hash.FRONT_END, root))


def staleness(header, hashes):
    """why a capture is stale for this checkout: "interface" (gpu.h changed: it cannot be replayed), "front end"
    (the calls a frame makes may have changed: it replays, but no longer covers the front end), or None"""
    if header["interface_hash"] != hashes[0]:
        return "interface"
    if header["front_end_hash"] != hashes[1]:
        return "front end"
    return None


def read_result(folder):
    """result.txt as a dictionary (numbers as int), {} if the replay never wrote it"""
    result = {}
    path = Path(folder) / "result.txt"
    if path.is_file():
        for line in path.read_text(errors="replace").splitlines():
            key, _, value = line.partition(" ")
            result[key] = int(value) if value.lstrip("-").isdigit() else value
    return result


def app_bundle_id(app):
    with (app / "Contents/Info.plist").open("rb") as file:
        return plistlib.load(file)["CFBundleIdentifier"]


def replay(app, capture, out, validation="log", fuzz=None, shots="all", force=False, limit=180, mode="step", passes=0,
           rate=0.0, hook=None, config=None):
    """replay one capture in the app; returns (result dictionary, seconds from launch to exit, game exit status or
    None if the app died without exiting)"""
    out = Path(out)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    # a data folder of its own beside the runner's: no game data is read, and the logs land here
    data = mac_run.native_data_folder(app_bundle_id(app)).parent / "replay-data"
    shutil.rmtree(data, ignore_errors=True)
    data.mkdir(parents=True)
    (data / "stderr.log").write_text("")
    if config:
        # the recording run's settings: the replay refuses a stream whose backend settings read otherwise here
        shutil.copy2(config, data / "config.toml")
    environment = {
        "HALO_RENDER_REPLAY": str(Path(capture).resolve()), "HALO_RENDER_REPLAY_OUT": str(data / "render-replay"),
        "HALO_RENDER_REPLAY_SHOTS": shots, "HALO_RENDER_VALIDATION": validation,
        "MTL_DEBUG_LAYER_WARNING_MODE": "ignore",
    }
    environment["HALO_RENDER_REPLAY_MODE"] = mode
    if passes:
        environment["HALO_RENDER_REPLAY_PASSES"] = str(passes)
    if rate:
        environment["HALO_RENDER_REPLAY_RATE"] = str(rate)
    if hook:
        # the command-buffer hook: an insert library that writes each command buffer's commit and GPU times
        environment["DYLD_INSERT_LIBRARIES"] = str(Path(hook).resolve())
        environment["CBGPU_OUT"] = str(data / "render-replay" / "cbgpu.bin")
        (data / "render-replay").mkdir(parents=True, exist_ok=True)
    if fuzz:
        environment["HALO_RENDER_REPLAY_FUZZ"] = fuzz
    if force:
        environment["HALO_RENDER_REPLAY_FORCE"] = "1"
    started = time.monotonic()
    finished = mac_run.launch_native(app, data, out, environment, limit)
    seconds = time.monotonic() - started
    for name in ("stderr.log", "ios-runtime.log"):
        if (data / name).is_file():
            shutil.copy2(data / name, out / name)
    if (data / "render-replay").is_dir():
        shutil.copytree(data / "render-replay", out, dirs_exist_ok=True)
    log = out / "ios-runtime.log"
    status = mac_run.game_exit(log.read_text(errors="replace")) if finished and log.is_file() else None
    return read_result(out), seconds, status


def frame_lines(folder):
    path = Path(folder) / "frames.txt"
    return path.read_text().splitlines() if path.is_file() else []


# How far two replays of one stream may differ in a frame and still be the same picture. Measured, not chosen: on an
# Apple M6, about one frame in 4,000 of a replayed b30 window came out with a few pixels along one triangle edge off
# by a level or two, with identical calls and with soft particles, the Enhanced passes and the scene park each turned
# off in turn. The cause is in the GPU, below the calls. The largest seen in 45,000 replayed frames was 61 pixels and
# 3 levels, in pictures 2732 by 2048.
# - REPEAT_LEVELS is that largest value with no headroom, on purpose: a frame past it fails and gets looked at, and
#   the bound is raised only by a measurement.
# - REPEAT_PIXELS is for a picture REPEAT_HEIGHT lines tall. The pixels lie along an edge, so their count goes with
#   the picture's height: repeat_pixels scales it.
# A frame inside the bound is still not tolerated on that alone: check replays the capture once more (repeat_verdict).
REPEAT_LEVELS = 3
REPEAT_PIXELS = 100
REPEAT_HEIGHT = 2048


def repeat_pixels(height):
    """the most pixels a frame of this height may differ in and still be within what a replay does not repeat"""
    return max(1, -(-REPEAT_PIXELS * height // REPEAT_HEIGHT))


def compare_frames(expected, got, channel_tolerance=0, fraction=0.0, within=None):
    """problems (strings) between two replay folders: frames.txt line by line, and where a hash differs and both
    kept the frame's picture, how many pixels differ. With within (a list) and an exact comparison asked for (no
    channel tolerance, no fraction), a frame inside repeat_pixels and REPEAT_LEVELS of the expected one is not
    reported as a problem here: it goes in the list as a dictionary (name, pixels, largest, where, bound, and the two
    pictures' paths) for the caller to settle with repeat_verdict."""
    problems = []
    a, b = frame_lines(expected), frame_lines(got)
    if not a:
        return [f"no frames.txt in {expected}"]
    if len(a) != len(b):
        problems.append(f"{len(a)} frames expected, {len(b)} drawn")
    differing = [(x, y) for x, y in zip(a, b) if x != y]
    for line_a, line_b in differing:
        name = line_a.split()[0]
        if line_b.split()[0] != name or line_a.split()[1] != line_b.split()[1]:
            problems.append(f"{name}: expected {line_a.split()[1]}, drew {' '.join(line_b.split()[:2])}")
            continue
        picture_a, picture_b = (next((path for path in (folder / f"{name}.png", folder / f"{name}.bmp")
                                      if path.is_file()), None) for folder in (Path(expected), Path(got)))
        if picture_a and picture_b:
            data_a, data_b = picture_a.read_bytes(), picture_b.read_bytes()
            pixels, largest, where = mac_run.bmp_difference(data_a, data_b, channel_tolerance)
            bound = repeat_pixels(mac_run.read_image(data_a)[1])
            if within is not None and channel_tolerance == 0 and fraction == 0.0 and pixels <= bound and largest <= REPEAT_LEVELS:
                within.append({"name": name, "pixels": pixels, "largest": largest, "where": where, "bound": bound,
                               "expected": picture_a, "got": picture_b})
            elif pixels > fraction * mac_run.bmp_pixels(data_a):
                problems.append(f"{name}: {pixels} pixels differ by more than {channel_tolerance}, at most {largest} "
                                f"(at {where})")
        elif channel_tolerance == 0 and fraction == 0.0:
            problems.append(f"{name}: differs (hash {line_a.split()[2]} expected, {line_b.split()[2]} drawn)")
    return problems


def differing_pixels(a, b):
    """the (x, y) of every pixel whose color differs between two pictures of one size (alpha ignored)"""
    width, height, pixels_a = mac_run.read_image(a)
    _, _, pixels_b = mac_run.read_image(b)
    row, found = width * 4, set()
    for y in range(height):
        line_a, line_b = pixels_a[y * row:(y + 1) * row], pixels_b[y * row:(y + 1) * row]
        if line_a != line_b:
            found.update((x, y) for x in range(width) if line_a[x * 4:x * 4 + 3] != line_b[x * 4:x * 4 + 3])
    return found


def repeat_verdict(frame, second, status=0):
    """Whether a frame compare_frames found inside the bound is what a replay does not repeat, or a change: (True or
    False, why). second is the same frame's picture from another replay of the same capture (bytes, or None when it
    drew none) and status that replay's exit status. What a replay does not repeat does not come out in the same
    pixels twice; a change in the renderer, or a record that itself caught an odd frame, does."""
    size = f"{frame['pixels']} pixels differ by at most {frame['largest']} (at {frame['where']})"
    if status != 0:
        return False, f"{frame['name']}: {size}, and the second replay failed (exit {status})"
    if second is None:
        return False, f"{frame['name']}: {size}, and the second replay drew no picture of the frame"
    record, first = Path(frame["expected"]).read_bytes(), Path(frame["got"]).read_bytes()
    pixels, largest, _ = mac_run.bmp_difference(record, second, 0)
    if pixels == 0:
        return True, f"{frame['name']}: {size}; the second replay matched the record"
    if pixels > frame["bound"] or largest > REPEAT_LEVELS:
        return False, (f"{frame['name']}: {size}, and the second replay differs from the record in {pixels} pixels by "
                       f"at most {largest}, past what a replay does not repeat ({frame['bound']} pixels, "
                       f"{REPEAT_LEVELS} levels)")
    shared = len(differing_pixels(record, first) & differing_pixels(record, second))
    if shared:
        return False, (f"{frame['name']}: {size}, and the second replay differs from the record in {shared} of the same "
                       "pixels: a change in what is drawn, or a record that caught an odd frame (then record the set "
                       "again)")
    return True, f"{frame['name']}: {size}; the second replay differed in other pixels ({pixels}, at most {largest})"


def command_info(args):
    hashes = build_hashes()
    for path in args.captures:
        try:
            header, counts, end = read_stream(path)
        except (OSError, ValueError, EOFError) as error:
            print(f"{path}: {error}")
            continue
        stale = staleness(header, hashes)
        print(f"{path}: {header['backend']}, frames {header['first_frame']} to "
              f"{header['first_frame'] + header['frame_count'] - 1}, label \"{header['label']}\", "
              f"{Path(path).stat().st_size / 1048576:.1f} MB, gpu.h {header['interface_hash']:08x}, front end "
              f"{header['front_end_hash']:08x}" + (f"; STALE ({stale} changed)" if stale else "; current"))
        if end:
            print(f"    stream {end['stream']}: {end['frames']} frames, {end['draws']} draws, preload "
                  f"{end['preload_bytes'] / 1048576:.1f} MB in {end['preload_records']} records, frames "
                  f"{end['frame_bytes'] / 1048576:.1f} MB in {end['frame_records']} records")
        why = refusal(header, end)
        print(f"    {'NOT for benchmarks or picture checks: ' + why if why else 'whole'}")
        if args.text:
            for name, value in header["text"].items():
                if name not in ("records", "incomplete"):
                    print(f"    {name}={value}")
        if args.records:
            for name, (records, total) in sorted(counts.items(), key=lambda item: -item[1][1]):
                print(f"    {records:8d} {name}: {total / 1048576:.2f} MB uncompressed")


def frame_number(path):
    """the frame a picture named frame<digits>.png shows; None for any other name (the game also writes
    frame<digits>-scene.png, the scene before the upscale, which is another picture of the same frame)"""
    match = re.fullmatch(r"frame(\d+)", Path(path).stem)
    return int(match.group(1)) if match else None


def lead_in(matches):
    """matches: {frame: True when the replay's picture equals the game's}, for consecutive frames. The first frame from
    which every later frame matches, as a count of frames from the window's start; None when the last frame differs"""
    frames = sorted(matches)
    first = None
    for frame in reversed(frames):
        if not matches[frame]:
            break
        first = frame
    return None if first is None else first - frames[0]


def command_pixels(args):
    refuse(result_refusal(read_result(args.replay)), args.force, args.replay)
    # a replayed frame and the game's screenshot of it carry the same number: the presents before the frame
    # (gpu_capture.c's frame counter; d3d8_device.c's screenshot_file). A stereo frame's -left and -right, and the
    # game's -scene pictures, are other pictures: frame_number leaves them out.
    replayed = {frame_number(path): path for path in Path(args.replay).glob("frame*.png") if frame_number(path) is not None}
    shots = {frame_number(path): path for path in Path(args.shots).glob("frame*.png") if frame_number(path) is not None}
    missing = sorted(frame for frame in replayed if frame not in shots)
    if not replayed or missing:
        sys.exit(f"{args.shots} has no screenshot of {len(missing)} of the {len(replayed)} replayed frames"
                 + (f" (first {missing[0]})" if missing else ""))
    matches = {}
    for frame, path in sorted(replayed.items()):
        pixels, _, _ = mac_run.bmp_difference(shots[frame].read_bytes(), path.read_bytes(), 0)
        matches[frame] = pixels == 0
    lead = lead_in(matches)
    differing = [frame for frame, same in sorted(matches.items()) if not same]
    result = {"frames_compared": len(matches), "frames_identical": sum(matches.values()), "differing_frames": differing,
              "lead_in": lead, "replayed_frames": len(replayed)}
    print(json.dumps(result))
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
    if lead is None or lead > len(matches) // 2:
        sys.exit("the replay's frames do not settle on the game's within the first half of the window")


def union_ms(intervals):
    total, end = 0.0, None
    for start, stop in sorted(intervals):
        if end is None or start > end:
            total += stop - start
            end = stop
        elif stop > end:
            total += stop - end
            end = stop
    return total * 1000.0


def hook_records(path):
    """every record of the command-buffer hook's file, (commit, GPU start, GPU end, flags) in seconds on the uptime
    clock: the binary form (a 64-byte header, then 32-byte records) or the text form (G lines). A text file that
    says it dropped records or lost a commit is refused: its frames would be missing buffers"""
    raw = Path(path).read_bytes()
    records = []
    if raw[:8] == HOOK_MAGIC:
        for offset in range(64, len(raw) - 31, 32):
            commit, start, end, _, flags = struct.unpack_from("<dddII", raw, offset)
            if commit == 0.0:
                if not any(raw[offset:offset + 4096]):
                    break
                continue
            records.append((commit, start, end, flags))
        return records
    text = raw.decode(errors="replace")
    if not re.search(r"^G ", text, re.MULTILINE):
        raise ValueError(f"{path} is not a command-buffer hook file this tool reads ({HOOK_MAGIC.decode()} or G lines)")
    dropped = re.search(r"^# gpu_hook buffers \d+ dropped (\d+)", text, re.MULTILINE)
    if dropped and int(dropped.group(1)):
        raise ValueError(f"{path}: the hook dropped {dropped.group(1)} records")
    lost = [match for match in re.findall(r"=\d+/(\d+)", "".join(re.findall(r"^# gpu_hook variants.*$", text, re.MULTILINE)))
            if int(match)]
    if lost:
        raise ValueError(f"{path}: the hook lost commits it could not see")
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 6 and parts[0] == "G":
            records.append((float(parts[1]), float(parts[2]), float(parts[3]), int(parts[5])))
    return records


def read_hook(path):
    """(commit, GPU start, GPU end) in seconds on the uptime clock, for each completed command buffer in the
    command-buffer hook's file"""
    return sorted((commit, start, end) for commit, start, end, flags in hook_records(path)
                  if not flags & HOOK_MARK and flags & HOOK_COMPLETED and end > start)


def presents_in_call(timing, path):
    """the clock check: the share of timed frames whose present-carrying command buffer was committed between the
    frame's present call and its end, as it is when the hook's clock and the frame times' clock are one; None when
    the file marks no present-carrying buffer"""
    commits = sorted(commit for commit, _, _, flags in hook_records(path) if flags & HOOK_PRESENT and not flags & HOOK_MARK)
    if not commits:
        return None
    rows = [[int(value) for value in line.split(",")] for line in timing.splitlines()[1:] if line.strip()]
    inside = sum(1 for row in rows if bisect.bisect_left(commits, row[3] / 1e9) < bisect.bisect_right(commits, row[4] / 1e9))
    return round(inside / len(rows), 5) if rows else None


def frame_times(timing, buffers, skip_passes=0):
    """rows of timing.csv (pass, frame, began, present called, ended: nanoseconds; CPU nanoseconds; draws) with each
    frame's GPU time by commit order: the union of the GPU intervals of the command buffers committed from the frame's
    start to the next frame's start (to its own end, for a pass's last frame)"""
    rows = [[int(value) for value in line.split(",")] for line in timing.splitlines()[1:] if line.strip()]
    commits = [buffer[0] for buffer in buffers]
    frames = []
    for index, (number, frame, began, called, ended, cpu, draws) in enumerate(rows):
        following = rows[index + 1] if index + 1 < len(rows) and rows[index + 1][0] == number else None
        stop = (following[2] if following else ended) / 1e9
        first, last = bisect.bisect_left(commits, began / 1e9), bisect.bisect_left(commits, stop)
        mine = buffers[first:last]
        if number >= skip_passes:
            frames.append({"pass": number, "frame": frame, "gpu_ms": round(union_ms([b[1:] for b in mine]), 5),
                           "buffers": len(mine), "cpu_ms": round(cpu / 1e6, 5), "draws": draws,
                           "frame_ms": round((ended - began) / 1e6, 5)})
    return frames


def busy_per_frame(timing, buffers, skip_passes=0):
    """the GPU's busy time over each measured pass's whole window (the union of every command buffer's GPU interval
    committed from its first frame's start to its last frame's end) over the pass's frames, the median over passes;
    unlike a frame's own GPU time it does not count twice the time two frames' buffers run at once"""
    rows = [[int(value) for value in line.split(",")] for line in timing.splitlines()[1:] if line.strip()]
    commits = [buffer[0] for buffer in buffers]
    values = []
    for number in sorted({row[0] for row in rows if row[0] >= skip_passes}):
        mine = [row for row in rows if row[0] == number]
        first, last = bisect.bisect_left(commits, mine[0][2] / 1e9), bisect.bisect_right(commits, mine[-1][4] / 1e9)
        values.append(union_ms([b[1:] for b in buffers[first:last]]) / len(mine))
    return round(statistics.median(values), 5) if values else None


def summarize(frames):
    gpu = [frame["gpu_ms"] for frame in frames]
    cpu = [frame["cpu_ms"] for frame in frames if frame["cpu_ms"]]
    return {"frames": len(frames), "frames_without_buffers": sum(1 for frame in frames if not frame["buffers"]),
            "gpu_p50_ms": game_perf_reports.percentile(gpu, 0.5), "gpu_p90_ms": game_perf_reports.percentile(gpu, 0.9),
            "gpu_mean_ms": round(sum(gpu) / len(gpu), 5) if gpu else None,
            "cpu_p50_ms": game_perf_reports.percentile(cpu, 0.5), "cpu_p90_ms": game_perf_reports.percentile(cpu, 0.9)}


def command_gpu(args):
    folder = Path(args.folder)
    timing = folder / "timing.csv"
    hook = next(iter(sorted(folder.glob("cbgpu.bin*"), key=lambda path: (path.suffix != ".bin", path.name))), None)
    if (folder / HOOK_TEXT).is_file():
        hook = folder / HOOK_TEXT
    if not timing.is_file() or hook is None or hook.name.endswith(".log"):
        sys.exit(f"{folder} needs timing.csv and the hook's cbgpu.bin or {HOOK_TEXT}")
    result = read_result(folder)
    # a timed mode's first pass compiles what the window needs: never measured
    skip = 1 if int(result.get("passes", 1) or 1) > 1 else 0
    buffers = read_hook(hook)
    frames = frame_times(timing.read_text(), buffers, skip)
    out = {"method": f"render replay, {result['mode']}" if result.get("mode") else "game run, timed frames",
           "gpu_method": "command-buffer hook, commit order", "stream": result.get("stream"),
           "stale_front_end": result.get("stale_front_end"), "passes_measured": sorted({frame["pass"] for frame in frames}),
           "presents_in_call": presents_in_call(timing.read_text(), hook), **summarize(frames),
           "gpu_busy_per_frame_ms": busy_per_frame(timing.read_text(), buffers, skip), "per_frame": frames}
    for key in RESULT_PROBLEMS:
        if result.get(key):
            out.setdefault("problems", {})[key] = result[key]
    for key in ("model", "os", "gpu", "build", "commit", "drawable"):
        if key in result:
            out[key] = result[key]
    Path(args.out or folder / "frames.json").write_text(json.dumps(out) + "\n")
    print(json.dumps({key: value for key, value in out.items() if key != "per_frame"}))
    refuse(result_refusal(result), args.force, str(folder))
    if out["frames_without_buffers"]:
        sys.exit("the result is not usable: frames without command buffers")
    if out["presents_in_call"] is not None and out["presents_in_call"] < PRESENTS_IN_CALL:
        sys.exit(f"the result is not usable: only {out['presents_in_call']:.1%} of frames committed their present inside "
                 "the present call, so the hook's clock and the frame times' clock disagree")


def command_paired(args):
    a, b = (json.loads(Path(path).read_text()) for path in (args.a, args.b))
    for path, result in ((args.a, a), (args.b, b)):
        refuse(result_refusal(result.get("problems", {})), args.force, path)

    def by_frame(result):
        frames = {}
        for frame in result["per_frame"]:
            frames.setdefault(frame["frame"], []).append(frame["gpu_ms"])
        # a frame measured in several passes: their median
        return {frame: game_perf_reports.percentile(values, 0.5) for frame, values in frames.items()}

    first, second = by_frame(a), by_frame(b)
    shared = sorted(frame for frame in first if frame in second and frame >= args.from_frame)
    if len(shared) < 10:
        sys.exit(f"only {len(shared)} frames in common")
    ratios = [second[frame] / first[frame] for frame in shared if first[frame] > 0]
    differences = [second[frame] - first[frame] for frame in shared]
    result = {"a": a["method"], "b": b["method"], "frames": len(shared), "first_frame": shared[0],
              "a_gpu_p50_ms": game_perf_reports.percentile([first[frame] for frame in shared], 0.5),
              "b_gpu_p50_ms": game_perf_reports.percentile([second[frame] for frame in shared], 0.5),
              "paired_ratio_p50": round(game_perf_reports.percentile(ratios, 0.5), 5),
              "paired_ratio_p10": round(game_perf_reports.percentile(ratios, 0.1), 5), "paired_ratio_p90": round(game_perf_reports.percentile(ratios, 0.9), 5),
              "paired_difference_p50_ms": round(game_perf_reports.percentile(differences, 0.5), 5)}
    result["median_within_percent"] = round(abs(result["paired_ratio_p50"] - 1.0) * 100.0, 3)
    print(json.dumps(result))
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
    if result["median_within_percent"] > args.percent:
        sys.exit(f"the paired median differs by {result['median_within_percent']}% (limit {args.percent}%)")


def command_replay(args):
    try:
        header, _, end = read_stream(args.capture)
    except (OSError, ValueError, EOFError) as error:
        sys.exit(f"{args.capture}: {error}")
    # a timed replay is a benchmark's; a step replay may also be a backend test of any stream, so its pictures are
    # refused where they are compared (pixels)
    if args.mode != "step":
        refuse(refusal(header, end), args.force, args.capture)
    hook = args.hook_lib or os.environ.get("CBGPU_LIB")
    if args.mode != "step" and not hook:
        print("note: no --hook-lib or CBGPU_LIB: the replay is timed without GPU time per frame")
    result, seconds, status = replay(args.app, args.capture, args.out, validation=args.validation, shots=args.shots,
                                     force=args.force, limit=args.time_limit, mode=args.mode, passes=args.passes,
                                     rate=args.rate, hook=hook, config=args.config)
    print(f"{args.capture}: exit {status}, {result.get('frames', 0)} frames, {result.get('draws', 0)} draws, "
          f"{result.get('validation_failures', '?')} validation failures, {seconds:.1f} s; results in {args.out}")
    if status != 0:
        sys.exit(f"the replay failed: {result.get('error') or 'the app did not exit cleanly'} (logs in {args.out})")
    played = dict(result, validation=result.get("validation") if args.mode != "step" else 0)
    refuse(result_refusal(played), args.force, f"the replay (logs in {args.out})")


def command_check(args):
    captures = sorted(Path(args.set).glob("*.capture"))
    if not captures:
        sys.exit(f"no captures in {args.set}")
    hashes = build_hashes()
    work = Path(args.work or Path(args.set) / "last-check")
    failed, stale_front_end, total = [], [], 0.0
    tolerated_total = 0
    started = time.monotonic()
    for capture in captures:
        name = capture.stem
        expected = Path(args.set) / "expected" / name
        try:
            stale = staleness(read_header(capture), hashes)
        except (OSError, ValueError) as error:
            failed.append(f"{name}: {error}")
            continue
        if stale == "interface":
            failed.append(f"{name}: STALE: gpu.h has changed since it was captured; record the set again")
            continue
        if stale:
            stale_front_end.append(name)
        result, seconds, status = replay(args.app, capture, work / name, shots="last", limit=args.time_limit)
        total += seconds
        problems, tolerated, within = [], [], []
        if status != 0:
            problems.append(f"the replay failed (exit {status}): {result.get('error') or 'the app did not exit cleanly'}")
        elif result.get("validation_failures", 0):
            problems.append(f"{result['validation_failures']} validation failures (see {work / name / 'stderr.log'})")
        if status == 0 and args.record:
            shutil.rmtree(expected, ignore_errors=True)
            expected.mkdir(parents=True)
            for file in sorted((work / name).glob("frame*")):
                shutil.copy2(file, expected / file.name)
        elif status == 0:
            problems += compare_frames(expected, work / name, args.channel_tolerance, args.fraction, within)
        if within:
            # inside the bound: the capture is replayed once more, and only a difference that does not repeat passes
            again = work / f"{name}-again"
            _, more, status_again = replay(args.app, capture, again, shots="last", limit=args.time_limit)
            total += more
            for frame in within:
                picture = next((path for path in (again / f"{frame['name']}.png", again / f"{frame['name']}.bmp")
                                if path.is_file()), None)
                passes, why = repeat_verdict(frame, picture.read_bytes() if picture else None, status_again)
                (tolerated if passes else problems).append(why)
        word = "FAIL" if problems else "recorded" if args.record else "tolerated" if tolerated else "ok"
        print(f"{word}  {name}: {result.get('frames', 0)} frames, "
              f"{result.get('draws', 0)} draws, {seconds:.1f} s" + "".join(f"\n      {problem}" for problem in problems)
              + "".join(f"\n      tolerated: {note}" for note in tolerated))
        tolerated_total += len(tolerated)
        failed += [f"{name}: {problem}" for problem in problems]
    if stale_front_end:
        print(f"note: the front end has changed since {len(stale_front_end)} of {len(captures)} captures were made "
              f"({', '.join(stale_front_end[:4])}{', ...' if len(stale_front_end) > 4 else ''}): they test the backend "
              f"against the old front end's calls. Record the set again to cover the front end's change.")
    print(f"render replay: {len(captures)} captures in {time.monotonic() - started:.1f} s ({total:.1f} s replaying); "
          f"{len(failed)} problems" + (f"; {tolerated_total} frames tolerated" if tolerated_total else ""))
    if failed:
        sys.exit(1)


def command_fuzz(args):
    crashes = holes = mutations = 0
    for seed in range(args.first_seed, args.first_seed + args.seeds):
        out = Path(args.out) / f"seed-{seed}"
        result, seconds, status = replay(args.app, args.capture, out, validation="reject", fuzz=f"{seed}:{args.every}",
                                         shots="none", limit=args.time_limit)
        log = out / "fuzz.log"
        lines = log.read_text(errors="replace").splitlines() if log.is_file() else []
        mutations += result.get("fuzz_mutations", 0)
        if status is None or status not in (0, 2):
            crashes += 1
            last = next((line for line in reversed(lines) if line.startswith("mutation")), "no mutation logged")
            print(f"CRASH  seed {seed}: the app died (exit {status}) after: {last}")
        elif status == 2 or result.get("fuzz_not_refused", 0):
            holes += result.get("fuzz_not_refused", 1)
            print(f"HOLE   seed {seed}: {result.get('fuzz_not_refused')} wrong calls reached the backend:")
            for index, line in enumerate(lines):
                if line.strip() == "NOT REFUSED" and index:
                    print(f"       {lines[index - 1]}")
        else:
            print(f"ok     seed {seed}: {result.get('fuzz_mutations', 0)} wrong calls, all refused, {seconds:.1f} s")
    print(f"render replay fuzz: {args.seeds} seeds, {mutations} wrong calls, {holes} reached the backend, {crashes} crashes")
    if crashes or holes:
        sys.exit(1)


def command_across(args):
    problems = compare_frames(args.a, args.b, args.channel_tolerance, args.fraction)
    for problem in problems:
        print(problem)
    print(f"{len(frame_lines(args.a))} frames compared, {len(problems)} problems")
    if problems:
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def with_app(command):
        command.add_argument("--app", type=Path, default=mac_run.native_app_default(),
                             help="the Mac app, built with --render-capture on or --render-validation on (default: "
                                  "this checkout's)")
        command.add_argument("--time-limit", type=float, default=180.0, help="seconds before a replay is killed")

    info = commands.add_parser("info")
    info.add_argument("captures", nargs="+", type=Path)
    info.add_argument("--records", action="store_true", help="also each kind of record's count and size")
    info.add_argument("--text", action="store_true", help="also the header's text: the build, device and settings")
    info.set_defaults(function=command_info)
    one = commands.add_parser("replay")
    one.add_argument("capture", type=Path)
    one.add_argument("--out", type=Path, required=True)
    one.add_argument("--validation", choices=("off", "log", "strict", "reject"), default="log")
    one.add_argument("--shots", choices=("all", "last", "hashes", "none"), default="all")
    one.add_argument("--force", action="store_true", help="replay a capture made against another gpu.h, or go on past "
                                                           "an incomplete window or settings that differ")
    one.add_argument("--mode", choices=("step", "serial", "paced"), default="step")
    one.add_argument("--passes", type=int, default=0, help="times the window is played (default 1 for step, 3 otherwise)")
    one.add_argument("--rate", type=float, default=0.0, help="paced: frames a second (default 60)")
    one.add_argument("--hook-lib", type=Path, help="the command-buffer hook's insert library (default CBGPU_LIB)")
    one.add_argument("--config", type=Path, help="the recording run's config.toml, for the settings the backend reads "
                                                 "itself")
    with_app(one)
    one.set_defaults(function=command_replay)
    pixels = commands.add_parser("pixels")
    pixels.add_argument("replay", type=Path, help="a step replay's results")
    pixels.add_argument("shots", type=Path, help="the game's screenshots of the same frames")
    pixels.add_argument("--out", type=Path)
    pixels.add_argument("--force", action="store_true", help="use a result that is not for benchmarks or picture checks")
    pixels.set_defaults(function=command_pixels)
    gpu = commands.add_parser("gpu")
    gpu.add_argument("folder", type=Path, help=f"a folder with timing.csv and the hook's cbgpu.bin or {HOOK_TEXT}")
    gpu.add_argument("--out", type=Path, help="where the result goes (default FOLDER/frames.json)")
    gpu.add_argument("--force", action="store_true", help="use a result that is not for benchmarks or picture checks")
    gpu.set_defaults(function=command_gpu)
    paired = commands.add_parser("paired")
    paired.add_argument("a", type=Path)
    paired.add_argument("b", type=Path)
    paired.add_argument("--from-frame", type=int, default=0, help="leave out frames before this one (the lead-in)")
    paired.add_argument("--percent", type=float, default=2.0, help="how far the paired median may be from 1")
    paired.add_argument("--out", type=Path)
    paired.add_argument("--force", action="store_true", help="use a result that is not for benchmarks or picture checks")
    paired.set_defaults(function=command_paired)
    check = commands.add_parser("check", description="Replays a set of captures and compares the last frame of each with "
                                f"the recorded one. Replays of one stream differ by a few pixels about one frame in "
                                f"4,000 on an Apple M6, so a frame within {REPEAT_PIXELS} pixels (at {REPEAT_HEIGHT} "
                                f"lines; fewer for a smaller picture) and {REPEAT_LEVELS} levels of the record makes "
                                "check replay the capture once more: it passes, reported as tolerated, only if the "
                                "second replay matches the record or differs elsewhere. The same difference twice "
                                "fails, and so does anything past the bound.")
    check.add_argument("set", type=Path)
    check.add_argument("--record", action="store_true", help="write the set's expected frames instead of comparing")
    check.add_argument("--work", type=Path, help="where the replays' results go (default SET/last-check)")
    check.add_argument("--channel-tolerance", type=int, default=0)
    check.add_argument("--fraction", type=float, default=0.0)
    with_app(check)
    check.set_defaults(function=command_check)
    fuzz = commands.add_parser("fuzz")
    fuzz.add_argument("capture", type=Path)
    fuzz.add_argument("--out", type=Path, required=True)
    fuzz.add_argument("--seeds", type=int, default=8)
    fuzz.add_argument("--first-seed", type=int, default=1)
    fuzz.add_argument("--every", type=int, default=8, help="one record in this many is replaced by a wrong call")
    with_app(fuzz)
    fuzz.set_defaults(function=command_fuzz)
    across = commands.add_parser("across")
    across.add_argument("a", type=Path)
    across.add_argument("b", type=Path)
    across.add_argument("--channel-tolerance", type=int, default=1)
    across.add_argument("--fraction", type=float, default=0.0001)
    across.set_defaults(function=command_across)
    args = parser.parse_args()
    if platform_not_mac():
        sys.exit("render_replay.py runs on a Mac")
    args.function(args)


def platform_not_mac():
    return sys.platform != "darwin"


if __name__ == "__main__":
    main()
