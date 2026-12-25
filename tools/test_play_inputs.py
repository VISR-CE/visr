"""One rule answers "can this player play?" (`host_play_inputs.h`), and visionOS's "Connect a game controller"
note asks it.

The class: a note or a gate that tests one device it knows of. The note looked only for a controller in a port, and
the pair of tracked controllers that controller aim owns takes no port, so a player holding them was told to connect
a controller. The probe runs the rule itself; the source checks keep the note from testing a device on its own."""
import re
import unittest

from c_probe import ROOT, run_probe
from probekit import source

TV = ROOT / "port/ios/host/host_tv.m"
RULE = ROOT / "port/ios/host/host_play_inputs.h"


class PlayInputsTests(unittest.TestCase):
    def test_any_one_kind_of_input_can_play(self):
        run_probe(self, ["port/ios/tests/play_inputs_probe.c"], sanitize=True)

    def test_note_asks_the_shared_rule(self):
        body = source.function(TV, "host_ios_gamepads")
        # the answer the enumeration works out (the second assignment hands the stored answer to the label)
        hidden = [answer for answer in re.findall(r"hidden\s*=\s*([^;]+);", body) if "atomic_load" not in answer]
        self.assertEqual(len(hidden), 1, hidden)
        self.assertTrue(hidden[0].startswith("host_play_inputs_can_play(host_play_inputs("), hidden[0])
        # every kind the rule knows has its test in the question the note asks
        for test in ("primary", "host_spatial_owns_sense_controllers()"):
            self.assertIn(test, hidden[0])

    def test_question_passes_one_test_per_kind(self):
        text = source.read(RULE)
        kinds = int(re.search(r"HOST_PLAY_INPUT_KINDS\s*=\s*(\d+)", text).group(1))
        bits = re.findall(r"(HOST_PLAY_INPUT_[A-Z_]+)\s*=\s*1u\s*<<", text)
        self.assertEqual(len(bits), kinds, bits)
        parameters = re.search(r"host_play_inputs\(([^)]*)\)\s*\{", text).group(1).split(",")
        self.assertEqual(len(parameters), kinds, parameters)
        asked = re.search(r"host_play_inputs_can_play\(host_play_inputs\((.*)\)\);",
                          source.function(TV, "host_ios_gamepads")).group(1)
        depth, count = 0, 1
        for character in asked:
            depth += (character == "(") - (character == ")")
            count += character == "," and depth == 0
        self.assertEqual(count, kinds, asked)


if __name__ == "__main__":
    unittest.main()
