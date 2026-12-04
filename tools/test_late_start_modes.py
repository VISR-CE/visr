"""The numbers the game hands the host for display.late_start.

`port/linux/game/scene_class.c` resolves `display.late_start` for the workload context and scene class and passes the
host a number through the guest import `host_late_start_scene`; `port/ios/host/frame_pacer.h` names the numbers
(`FRAME_PACER_LATE_START_*`, `frame_pacer_late_start_mode`). The game cannot include the host's header, so the two
are written twice. The class: a value that crosses the guest boundary as a number both sides spell by hand."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def host_modes():
    header = (ROOT / "port/ios/host/frame_pacer.h").read_text()
    names = re.search(r"enum\s*\{\s*(FRAME_PACER_LATE_START_UNSET.*?)\}", header, re.S)[1]
    order = re.findall(r"FRAME_PACER_LATE_START_(\w+)", re.sub(r"/\*.*?\*/", "", names, flags=re.S))
    spelled = dict(re.findall(r'!strcmp\(value, "(\w+)"\) \? FRAME_PACER_LATE_START_(\w+)', header))
    return {value: order.index(name) for value, name in spelled.items()}


def game_modes():
    source = (ROOT / "port/linux/game/scene_class.c").read_text()
    call = source[source.index("host_late_start_scene(!strcmp"):]
    call = call[:call.index(";")]
    return {value: int(number) for value, number in re.findall(r'!strcmp\(start, "(\w+)"\) \? (\d+)', call)}, call


def test_the_game_and_the_host_number_display_late_start_alike():
    host = host_modes()
    game, call = game_modes()
    assert host == {"false": 1, "true": 2, "extended": 3, "extended_all": 4}
    assert game == host
    # (anything else, the empty default among it, is 0: unset)
    assert re.search(r": 0,", call)
