"""A sound channel with nothing playing and nothing it can play is idle."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness import CHECK_FAILED, build, enum_with, function, mutated, read, run, structure
from harness.audio import stream_types

CASES = ["plays", "follows", "paused-at-the-end", "finished-while-paused", "paused-in-the-middle",
         "one-block", "empty", "refused", "not-loaded", "outside"]
STUCK = ("if (channel->packet_count==0)\n\t{\n\t\tchannel->state= _sound_channel_idle;\n\t\tchannel->playing",
         "if (FALSE)\n\t{\n\t\tchannel->state= _sound_channel_idle;\n\t\tchannel->playing")
COUNTS_EVERY_PACKET = ("if (packet.dwMaxSize)", "channel->packet_count+= !packet.dwMaxSize;\n\t\t\t\tif (packet.dwMaxSize)")
NEGATIVE_CONTROLS = {
    **{f"stays-playing-{case}": (STUCK, case)
       for case in ["paused-at-the-end", "finished-while-paused", "empty", "refused", "not-loaded", "outside"]},
    "counts-an-empty-packet": (COUNTS_EVERY_PACKET, "one-block"),
}


def generated(fault=None):
    game = read("source/sound/sound_dsound_xbox.c")
    # The game's own enumeration has the two counts stream_types() defines.
    types = stream_types() + "\n".join([
        "\n#undef MAXIMUM_SOUND_CHANNELS\n#undef NUMBER_OF_SOUND_CHANNEL_TYPES",
        enum_with(game, "MAXIMUM_COMPRESSED_SOUND_PACKET_SIZE"), enum_with(game, "_sound_channel_44k_bit"),
        structure(read("source/sound/sound_definitions.h"), "sound_permutation")])
    code = "\n".join(function(game, name) for name in [
        "dsound_channel_queue_packet", "dsound_channel_fill", "dsound_channel_callback",
        "dsound_channel_queue_sound", "dsound_set_paused"])
    if fault:
        code = mutated(code, *fault)
    return (("types.inc", types), ("under_test.inc", code))


@pytest.mark.parametrize("case", CASES)
def test_case(case):
    status, output = run(build("sound_channel_idle", generated()), case)
    assert status == 0, output


@pytest.mark.parametrize("control", NEGATIVE_CONTROLS)
def test_negative_control(control):
    fault, case = NEGATIVE_CONTROLS[control]
    status, output = run(build("sound_channel_idle", generated(fault)), case)
    assert status == CHECK_FAILED, f"{control} escaped {case}: {output}"
