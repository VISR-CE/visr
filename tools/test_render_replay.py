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


def end_record(frames=30, draws=900, incomplete=(0,) * 8):
    return struct.pack("<II", render_replay.END_RECORD, render_replay.END.size) + render_replay.END.pack(
        frames, draws, 5, 7, 1 << 20, 2 << 20, 0x1234, *incomplete, 0, 0)


def test_header_fields(tmp_path):
    path = tmp_path / "a.capture"
    with gzip.open(path, "wb") as file:
        file.write(capture_bytes() + b"\0" * 64)
    header = render_replay.read_header(path)
    assert header["backend"] == "metal" and header["first_frame"] == 600 and header["frame_count"] == 30
    assert header["label"] == "metal a10" and header["guest_sha256"] == "ab12" and header["interface_hash"] == 0x11
    assert header["text"]["validation"] == "0" and header["records"] == ["", "end", "texture_create", "draw"]
    with gzip.open(path, "wb") as file:
        file.write(capture_bytes(shader_language=300))
    assert render_replay.read_header(path)["backend"] == "gl"
    with gzip.open(path, "wb") as file:
        file.write(capture_bytes(format=1))
    try:
        render_replay.read_header(path)
    except ValueError as error:
        assert "format 1" in str(error)
    else:
        raise AssertionError("a format 1 capture was read")


def test_stream_counts_and_refusals(tmp_path):
    path = tmp_path / "s.capture"
    draw = struct.pack("<II", 3, 8) + b"\0" * 8
    # as gpu_capture.c joins a file: the header, then the sections, each a gzip member of its own
    path.write_bytes(gzip.compress(capture_bytes()) + gzip.compress(draw * 2) + gzip.compress(draw + end_record()))
    header, counts, end = render_replay.read_stream(path)
    assert counts == {"draw": (3, 24)} and end["frames"] == 30 and end["stream"] == "0000000000001234"
    assert render_replay.refusal(header, end) is None
    path.write_bytes(gzip.compress(capture_bytes() + draw + end_record(incomplete=(2, 0, 0, 0, 0, 0, 0, 0))))
    header, _, end = render_replay.read_stream(path)
    assert end["incomplete"] == {"unsupported-call": 2} and "unsupported-call x2" in render_replay.refusal(header, end)
    path.write_bytes(gzip.compress(capture_bytes() + draw))
    header, _, end = render_replay.read_stream(path)
    assert end is None and "no end record" in render_replay.refusal(header, end)
    path.write_bytes(gzip.compress(capture_bytes(text=b"validation=1\nrecords=end\nincomplete=a\n") + end_record()))
    assert "render validation build" in render_replay.refusal(*render_replay.read_stream(path)[::2])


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
    path.write_bytes(b"\0" * 64 + b"".join(records) + b"\0" * 8192)
    assert render_replay.read_hook(path) == [(1.0, 1.1, 1.2), (2.0, 2.1, 2.2)]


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


if __name__ == "__main__":
    # tools/ios_test.py runs this file as a script: the job hosts' python has no pytest
    for name, test in sorted(globals().items()):
        if name.startswith("test_"):
            with tempfile.TemporaryDirectory() as folder:
                test(Path(folder)) if test.__code__.co_argcount else test()
    print("render replay tool tests passed")
