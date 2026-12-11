"""The game's look handed to the turn warp is packed by position in `player_control.c` and unpacked in
`host_turn_warp.m`; the engine source asks for it by number, without `turn_warp.h`.

This holds both sides to one table: the slot of each value, the header length, the curve's most points and the option's
number. It fails when either side drifts from it.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import source as probe_source  # noqa: E402

GUEST = ROOT / 'source/game/player_control.c'
HOST = ROOT / 'port/ios/host/host_turn_warp.m'
HEADER = ROOT / 'port/linux/src/turn_warp.h'

HEADER_SLOTS = 6
# slot: (the expression's start in player_control.c, the field host_turn_warp_look fills; None where the host skips it)
SLOTS = {
    0: ('look_yaw_rate', 'yaw_rate'),
    1: ('look_pitch_rate', 'pitch_rate'),
    2: ('player_look_yaw_rate', None),
    3: ('constants->look_acceleration_time', 'acceleration_time'),
    4: ('constants->look_acceleration_scale', 'acceleration_scale'),
    5: ('constants->look_pegging_threshold', 'pegging_threshold'),
}


def _guest_block():
    return probe_source.body(GUEST, 'get_local_player_input_blob')


def _host_block():
    # the file also holds a one-line stub for builds without the warp; the real one unpacks into game_look
    return probe_source.body(HOST, 'host_turn_warp_look', which='game_look.')


def _number(pattern, text, where):
    match = re.search(pattern, text)
    assert match, f'{where} no longer matches {pattern!r}'
    return int(match.group(1))


def test_the_curve_limit_is_the_header_one():
    header = _number(r'(\d+)\s*$', probe_source.macro(HEADER, 'TURN_WARP_CURVE_MOST'), 'TURN_WARP_CURVE_MOST')
    guest = int(re.search(r'TURN_WARP_LOOK_POINTS = (\d+)', GUEST.read_text()).group(1))
    assert guest == header, f'player_control.c sends up to {guest} curve points, turn_warp.h keeps {header}'


def test_the_option_asked_is_game_look():
    names = re.findall(r'\bTURN_WARP_OPTION_\w+', probe_source.enumeration(HEADER, 'TURN_WARP_OPTION_GAME_LOOK'))
    game_look = names.index('TURN_WARP_OPTION_GAME_LOOK')
    asked = int(re.search(r'host_turn_warp_option\((\d+)\)', _guest_block()).group(1))
    assert asked == game_look, f'player_control.c asks option {asked}, TURN_WARP_OPTION_GAME_LOOK is {game_look}'


def test_the_guest_packs_each_slot_as_the_table_says():
    block = _guest_block()
    packed = {int(m.group(1)): m.group(2).strip() for m in re.finditer(r'values\[(\d+)\] = ([^;]+);', block)}
    assert sorted(packed) == sorted(SLOTS), f'player_control.c packs slots {sorted(packed)}'
    for slot, (expression, _) in SLOTS.items():
        assert packed[slot].startswith(expression), f'slot {slot} is packed from {packed[slot]!r}, not {expression}'
    for pattern in (r'float values\[(\d+) \+ TURN_WARP_LOOK_POINTS\]', r'values\[(\d+) \+ point\]',
                    r'host_turn_warp_look\(values, (\d+) \+ points\)'):
        assert _number(pattern, block, 'player_control.c') == HEADER_SLOTS, f'{pattern!r} drifted from {HEADER_SLOTS}'


def test_the_host_unpacks_each_slot_as_the_table_says():
    block = _host_block()
    unpacked = {m.group(1): int(m.group(2)) for m in re.finditer(r'game_look\.(\w+) = values\[(\d+)\];', block)}
    expected = {field: slot for slot, (_, field) in SLOTS.items() if field}
    assert unpacked == expected, f'host_turn_warp_look unpacks {unpacked}, the table says {expected}'
    for pattern in (r'int points = count - (\d+);', r'values \+ (\d+), sizeof'):
        assert _number(pattern, block, 'host_turn_warp_look') == HEADER_SLOTS, f'{pattern!r} drifted from {HEADER_SLOTS}'
