"""The present stall watchdog: the check (`present_stall.h`) reports once per foreground stall, never before the
first frame, never for time spent in the background and never before gameplay has presented regularly (so loads
and dialogs stay quiet); its evidence reaches the crash log's file and walks across the guest's arena stack."""
import pathlib
import re
import tempfile
import unittest

from c_probe import HOST_INCLUDES, ROOT, run_probe

CRASH = ROOT / "port/ios/host/host_crash.c"
STALL = ROOT / "port/ios/host/host_present_stall.c"

# host_crash.c's frame walk and log writer, in source order, exactly as they ship
EXTRACTED = ("static int read_frame(", "static int stack_frames(", "struct text\n", "static void text_add(",
             "static void text_hex(", "static void text_decimal(", "static void text_guest(",
             "static void log_write(", "void host_crash_log_thread(")


def definition(text: str, signature: str) -> str:
    start = text.index(signature)
    depth = 0
    for index in range(text.index("{", start), len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                end = index + 1
                if text[end:end + 1] == ";":
                    end += 1
                return text[start:end]
    raise AssertionError(f"no end for {signature!r}")


def extract() -> str:
    text = CRASH.read_text()
    parts = [re.search(r"^#define MAXIMUM_FRAMES .*$", text, re.MULTILINE).group(0),
             re.search(r"^static int log_descriptor = -1;$", text, re.MULTILINE).group(0)]
    parts += [definition(text, signature) for signature in EXTRACTED]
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
        text = STALL.read_text()
        self.assertIn("host_crash_log_thread(", text)
        self.assertIn("SA_ONSTACK", text)
        self.assertNotIn("backtrace(", text)
        self.assertIsNone(re.search(r"^\s*extern\b", text, re.MULTILINE), "use the shared headers' declarations")


if __name__ == "__main__":
    unittest.main()
