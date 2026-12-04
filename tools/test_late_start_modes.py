"""The numbers the game hands the host for display.late_start.

`halo_scene_class` (port/linux/game/scene_class.c) resolves `display.late_start` for the workload context and scene
class and passes the host a number through the guest import `host_late_start_scene`. The host names the numbers
(`frame_pacer_late_start_mode` in port/ios/host/frame_pacer.h), and `frame_pacer_default_probe` holds them to 0 to 4
in the order below. The game cannot include the host's header, so it writes the numbers out. The class: a value that
crosses the guest boundary as a number both sides spell by hand."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import source  # noqa: E402

# (the same numbers frame_pacer_default_probe.c checks frame_pacer_late_start_mode against; anything else is 0, unset)
MODES = {"false": 1, "true": 2, "extended": 3, "extended_all": 4}


def test_the_game_numbers_display_late_start_as_the_host_does():
    body = source.body(ROOT / "port/linux/game/scene_class.c", "halo_scene_class")
    call = body[body.index("host_late_start_scene("):]
    call = call[:call.index(";")]
    assert {value: int(number) for value, number in re.findall(r'"(\w+)"\) \? (\d+)', call)} == MODES
    assert re.search(r': 0,', call), "any other value, the empty default among them, is 0"
    host = source.body(ROOT / "port/ios/host/frame_pacer.h", "frame_pacer_late_start_mode")
    assert set(re.findall(r'"(\w+)"', host)) == set(MODES)
    probe = (ROOT / "port/ios/tests/frame_pacer_default_probe.c").read_text()
    for value, number in MODES.items():
        assert f'frame_pacer_late_start_mode("{value}") == {number}' in probe
