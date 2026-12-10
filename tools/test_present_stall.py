"""The present stall check (`present_stall.h`) reports once per foreground stall, never before the first frame and
never for time spent in the background."""
import unittest

from c_probe import run_probe


class PresentStallTests(unittest.TestCase):
    def test_one_report_per_foreground_stall(self):
        run_probe(self, ["port/ios/tests/present_stall_probe.c"], sanitize=True)


if __name__ == "__main__":
    unittest.main()
