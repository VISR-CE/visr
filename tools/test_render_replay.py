"""tools/render_replay.py and tools/gpu_interface_hash.py: a capture's header, staleness and frame comparison"""
import gzip
import struct

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import gpu_interface_hash, render_replay  # noqa: E402


def capture_bytes(interface_hash=0x11, front_end_hash=0x22, shader_language=1, first=600, count=30, label=b"metal a10",
                  text=b"validation=0\nrecords=end,texture_create,draw\nincomplete=unsupported-call,output-changed\n", format=2):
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


def test_capture_lists_every_setting_the_metal_backend_reads():
    # bug class: a setting the backend reads itself that a capture does not record, so a replay may read another value
    import re
    host = mac_run_root() / "port/ios/host"
    dispatch = (host / "host_gpu_dispatch.c").read_text()
    listed = set(re.findall(r'"([a-z_.0-9]+)"', dispatch[dispatch.index("capture_backend_settings[] = {"):].split("};")[0]))
    read = set(re.findall(r'host_config_[a-z_]+\("([a-z_.0-9]+)"', (host / "gpu_metal.m").read_text()))
    # read by the backend and not part of what it draws or when: logs, statistics and where screenshots go
    exempt = {"debug.frame_log", "debug.gpu_stats", "debug.screenshot_directory", "debug.screenshot_raw"}
    assert read - listed - exempt == set(), "add to capture_backend_settings (host_gpu_dispatch.c), or exempt here"
    assert not exempt & listed and exempt <= read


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
    # (port_config.c names the setting's environment variable, a string of the same spelling)
    tested.discard("port/linux/src/port_config.c")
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


def test_check_tolerates_only_what_a_replay_does_not_repeat(tmp_path):
    # bug class: an exact picture check on a renderer that is not exactly repeatable. The tolerance is the measured
    # bound and no more: a frame one pixel or one level past it still fails, and a tolerated frame is reported.
    width, height = 16, 8
    assert width * height > render_replay.REPEAT_PIXELS

    def frame(changed, by):
        return bmp(b"".join(bytes([100 + (by if index < changed else 0), 100, 100, 255]) for index in range(width * height)),
                   width, height)

    def problems_of(changed, by):
        a, b = tmp_path / f"a-{changed}-{by}", tmp_path / f"b-{changed}-{by}"
        a.mkdir()
        b.mkdir()
        (a / "frames.txt").write_text(f"frame00600 {width}x{height} 00000000000000aa\n")
        (b / "frames.txt").write_text(f"frame00600 {width}x{height} 00000000000000bb\n")
        (a / "frame00600.bmp").write_bytes(frame(0, 0))
        (b / "frame00600.bmp").write_bytes(frame(changed, by))
        tolerated = []
        return render_replay.compare_frames(a, b, tolerated=tolerated), tolerated

    problems, tolerated = problems_of(render_replay.REPEAT_PIXELS, render_replay.REPEAT_LEVELS)
    assert problems == [] and len(tolerated) == 1 and "frame00600: 100 pixels differ by at most 3" in tolerated[0]
    problems, tolerated = problems_of(render_replay.REPEAT_PIXELS + 1, 1)
    assert len(problems) == 1 and tolerated == []
    problems, tolerated = problems_of(1, render_replay.REPEAT_LEVELS + 1)
    assert len(problems) == 1 and tolerated == []
    # without a list to report into, nothing is tolerated
    a, b = tmp_path / "a-100-3", tmp_path / "b-100-3"
    assert len(render_replay.compare_frames(a, b)) == 1


if __name__ == "__main__":
    # tools/ios_test.py runs this file as a script: the job hosts' python has no pytest
    for name, test in sorted(globals().items()):
        if name.startswith("test_"):
            with tempfile.TemporaryDirectory() as folder:
                test(Path(folder)) if test.__code__.co_argcount else test()
    print("render replay tool tests passed")
