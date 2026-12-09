"""The menus' patch table (port/linux/game/menu_tags.c, read by port/linux/src/menu_files.c).

Builds the real reader and tag builder for this Mac, with the game's and the platform layer's headers stood in for
by port/ios/tests/menu_patch, and runs port/ios/tests/menu_patch_probe.c: a small ui.map with the Xbox's
multiplayer type, profile edit and main menu screens, patched as the Xbox look patches them. It checks the rows'
places (the pitch from the rows' own bounds), which screen children moved, the copies' names, handlers and texts,
the descriptions shown by a patched list's rows, the descriptions' strings and frames, the tag budget and the
trimmed table, and that patches that do not fit or do not resolve are not made. Run as the Apple guest with a
keyboard, as the Apple TV, and with a malformed patch.
"""
from pathlib import Path
import shutil
import subprocess
import sys

from menu_probe_build import build_probe

# the probes build with the Apple toolchain (xcrun clang), as tools/ios_test.py runs them; tools/ios_test.py runs
# this file as a script, where pytest may not be installed
try:
    import pytest
except ImportError:
    pytest = None
else:
    pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("xcrun"),
                                    reason="needs the Apple toolchain (xcrun)")

ROOT = Path(__file__).resolve().parents[1]


def build(directory: Path) -> Path:
    return build_probe(directory, "port/ios/tests/menu_patch_probe.c")


def check_saved_picture(path: Path) -> None:
    """The PNG the probe's extraction wrote (halo_menus_cache_write_png): 300 by 300 RGBA that Python's zlib reads,
    in more than one stored block, with no partial file left beside it."""
    import struct
    import zlib

    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    chunks, offset = {}, 8
    while offset < len(data):
        length, kind = struct.unpack(">I4s", data[offset:offset + 8])
        body = data[offset + 8:offset + 8 + length]
        assert struct.unpack(">I", data[offset + 8 + length:offset + 12 + length])[0] == zlib.crc32(kind + body)
        chunks[kind] = body
        offset += 12 + length
    assert struct.unpack(">IIBB", chunks[b"IHDR"][:10]) == (300, 300, 8, 6)
    raw = zlib.decompress(chunks[b"IDAT"])
    assert len(raw) == 300 * (300 * 4 + 1) and len(chunks[b"IDAT"]) > 65535
    for y in (0, 1, 150, 299):
        row = raw[y * 1201:(y + 1) * 1201]
        assert row[0] == 0
        for x in (0, 7, 299):
            assert tuple(row[1 + x * 4:5 + x * 4]) == (x % 256, y % 256, (x ^ y) % 256, 255)
    assert not list(path.parent.glob("*.part"))


def test_menu_patches(tmp_path):
    binary = build(tmp_path)
    (tmp_path / "menus/xbox").mkdir(parents=True)
    for language in ("english", "xa", "table", "missing", "malformed", "nulltable", "unknown", "pipes"):
        result = subprocess.run([str(binary), f"language-{language}", str(tmp_path)], capture_output=True, text=True)
        print(result.stdout + result.stderr)
        assert result.returncode == 0, f"menu language probe failed ({language})"
    for mode in ("apple", "tvos", "bad"):
        result = subprocess.run([str(binary), mode, str(tmp_path)], capture_output=True, text=True)
        print(result.stdout + result.stderr)
        assert result.returncode == 0, f"menu patch probe failed ({mode})"
        if mode != "bad":
            check_saved_picture(tmp_path / "menus/cache/xbox/v1/extracted.png")
            # the picture that was saved from the original is saved again, over it
            check_saved_picture(tmp_path / "menus/cache/xbox/v1/upgrade.png")


def test_dropping_the_campaign_back_scopes_fails_the_probe(tmp_path):
    """Negative control: without `backs_note_only()` a campaign map's screens carry no declared back, and the probe's
    declared-scope check must notice."""
    binary = build_probe(tmp_path, "port/ios/tests/menu_patch_probe.c", mutate={
        "port/linux/game/menu_tags.c": lambda text: text.replace("\tbacks_note_only();", "\t(void)backs_note_only;")})
    (tmp_path / "menus/xbox").mkdir(parents=True)
    failed = [mode for mode in ("apple", "tvos")
              if subprocess.run([str(binary), mode, str(tmp_path)], capture_output=True, text=True).returncode != 0]
    assert failed, "the probe passed without backs_note_only()"


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        test_menu_patches(Path(directory))
