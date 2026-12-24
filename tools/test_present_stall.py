"""The present stall watchdog: the check (`present_stall.h`) reports once per foreground stall, never before the
first frame, never for time spent in the background and never before frames have presented regularly (so loads
and movies stay quiet); its evidence reaches the crash log's file and walks across the guest's arena stack."""
import pathlib
import tempfile
import unittest

from c_probe import HOST_INCLUDES, ROOT, run_probe
from probekit import source

CRASH = ROOT / "port/ios/host/host_crash.c"
STALL = ROOT / "port/ios/host/host_present_stall.c"

# host_crash.c's frame walk, in source order, exactly as it ships
FUNCTIONS = ("read_frame", "stack_frames")
TEXT_FUNCTIONS = ("text_add", "text_hex", "text_decimal", "text_guest")


def extract() -> str:
    parts = [source.macro(CRASH, "MAXIMUM_FRAMES"), source.region(CRASH, "log")]
    parts += [source.function(CRASH, name) for name in FUNCTIONS]
    parts.append(source.structure(CRASH, "text"))
    parts += [source.function(CRASH, name) for name in TEXT_FUNCTIONS]
    parts.append(source.function(CRASH, "host_crash_log_thread"))
    return "\n\n".join(parts) + "\n"


class PresentStallTests(unittest.TestCase):
    def test_one_report_per_foreground_stall(self):
        run_probe(self, ["port/ios/tests/present_stall_probe.c"], sanitize=True)

    def test_evidence_reaches_log_file(self):
        with tempfile.TemporaryDirectory() as folder:
            pathlib.Path(folder, "present_stall_log_extract.inc").write_text(extract())
            run_probe(self, ["port/ios/tests/present_stall_log_probe.c"], includes=(*HOST_INCLUDES, folder),
                      darwin_only=True)

    def test_watchdog_logs_through_crash_log(self):
        source.assert_reaches(STALL, "stall_frames", "host_crash_log_thread")
        self.assertTrue(source.reach_contains(STALL, "host_present_stall_install", "SA_ONSTACK"))
        self.assertFalse(source.reach_contains(STALL, "stall_frames", "backtrace"))

    def test_hold_on_screen_is_not_quiet(self):
        """A background hold that goes on while the app is active is a freeze, not time in the background."""
        self.assertTrue(source.reach_contains(
            STALL, "check", "(host_lifecycle_in_background() && !host_lifecycle_held_on_screen())"))


if __name__ == "__main__":
    unittest.main()
