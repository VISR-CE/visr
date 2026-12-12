#!/usr/bin/env python3
"""A change to what a map picture renders must raise RENDERER_VERSION, or old pictures stay forever.

The class: `RENDERER_VERSION` (port/linux/src/map_pictures_render.c) is bumped by hand, and meta.json's
renderer_version is what marks a cached picture stale. Several render fixes landed (blank-render refusal, leaf
seeding, outside-map refusal) without a bump, so pictures rendered before them were kept as current.

This test fingerprints the code that decides a picture's pixels and records it next to the version in
`tools/map_pictures_renderer_fingerprint.json`. It fails when the fingerprint changed and the version did not.
Comments and whitespace do not change the fingerprint. After a real render change:

    python3 tools/test_map_pictures_renderer_version.py --record

(raise RENDERER_VERSION first). Recording with an unchanged version is refused.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import source

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / "tools/map_pictures_renderer_fingerprint.json"
RENDER = "port/linux/src/map_pictures_render.c"
# (file, roots): the functions on the capture path, with the same-file functions they call (probekit reach). A
# root of None means the whole file. Keep this to code that changes pixels, not the interactive photo tools.
INPUTS = [
    (RENDER, None),
    ("port/linux/game/map_pictures_image.c", ["map_pictures_blank", "map_pictures_render_refused"]),
    ("port/linux/game/photo_framing.c",
     ["photo_framing_lookup_checked", "photo_framing_view_leaf", "photo_framing_leaf_test"]),
    ("port/linux/game/photo_mode.c",
     ["photo_mode_capture_begin", "photo_mode_capture_begin_automatic", "photo_mode_capture_state",
      "photo_mode_prepare_variant", "photo_mode_clear_variant", "photo_mode_update", "seed_capture_leaf",
      "auto_camera", "view_camera"]),
]


def squeeze(text):
    return re.sub(r"\s+", " ", text).strip()


def version():
    return int(source.macro(RENDER, "RENDERER_VERSION").split()[-1])


def fingerprint():
    digest = hashlib.sha256()
    for path, roots in INPUTS:
        digest.update(path.encode() + b"\0")
        if roots is None:
            text = source.read(path).replace(source.macro(path, "RENDERER_VERSION"), "")
            text = source.mask(text, strings=False)
            digest.update(squeeze(text).encode("latin-1") + b"\0")
            continue
        for root in roots:
            for name, text in sorted(source.reach(path, root).items()):
                digest.update(name.encode() + b"\0" + squeeze(text).encode("latin-1") + b"\0")
    return digest.hexdigest()


def recorded():
    return json.loads(TABLE.read_text())


def test_the_version_moves_with_the_render_inputs():
    table, now = recorded(), fingerprint()
    if table["fingerprint"] == now:
        assert table["version"] == version(), "the table records a different RENDERER_VERSION; re-record"
        return
    assert version() != table["version"], (
        "The code that decides a map picture's pixels changed but RENDERER_VERSION is still %d, so cached pictures "
        "stay current. Raise RENDERER_VERSION in %s, then run: python3 tools/test_map_pictures_renderer_version.py "
        "--record" % (table["version"], RENDER))
    raise AssertionError("RENDERER_VERSION was raised; re-record the fingerprint: "
                         "python3 tools/test_map_pictures_renderer_version.py --record")


def test_every_input_resolves():
    for path, roots in INPUTS:
        assert (ROOT / path).exists(), path
        for root in roots or []:
            assert source.defined(path, root), (path, root)


if __name__ == "__main__":
    if "--record" in sys.argv:
        old = recorded() if TABLE.exists() else {"version": None, "fingerprint": None}
        now, current = fingerprint(), version()
        if old["fingerprint"] != now and old["version"] == current:
            sys.exit("RENDERER_VERSION is still %d: raise it before recording" % current)
        TABLE.write_text(json.dumps({"version": current, "fingerprint": now}, indent=2) + "\n")
        print("recorded version %d, fingerprint %s" % (current, now[:12]))
    else:
        sys.exit("usage: --record")
