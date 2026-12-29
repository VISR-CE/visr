"""Catch a color other than black behind the laptop posture's picture: the flat half is an OLED panel with nothing on it,
and every layer that can show there is ours (the backdrop, the picture view, the root view and its window)."""
from pathlib import Path
import re

HOST = Path(__file__).resolve().parents[1] / "port/ios/host"


def test_every_layer_of_the_flat_half_is_black():
    sources = {name: (HOST / name).read_text() for name in ("host_touch.m", "host_external.m")}
    for name, layer, count in (("host_touch.m", "postureBackdrop", 1), ("host_external.m", "posture_picture", 2),
                               ("host_external.m", "phone_window", 2), ("host_external.m", r"\broot", 2)):
        # the chain may name two layers at once
        colors = re.findall(layer + r"\.backgroundColor=(?:phone_window\.backgroundColor=)?([^;]+);", sources[name])
        assert colors == ["UIColor.blackColor"] * count, (name, layer, colors)
