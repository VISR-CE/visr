#!/usr/bin/env python3
"""The Mac's game clock stands still while the machine sleeps, as the iPhone's does while its app is in the background.

The class: a host whose game clock counts time the game could not run. `platform_clock_nanoseconds` subtracts
`posix_background_milliseconds` from a clock that goes on through sleep, and the Mac answered 0 always, so a lid closed
for an hour was one hour-long frame, and a hosted game's own client timed out. Every Apple host now answers with a
measured time: `host_lifecycle.m` for the devices, `host_asleep_clock.h` for the Mac."""
import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from c_probe import run_probe  # noqa: E402
from probekit import source as probe_source  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
HOSTS = ("port/ios/host/host_lifecycle.m", "port/macos/host_macos_services.m")


class AsleepClockTests(unittest.TestCase):
    def test_the_time_asleep(self):
        run_probe(self, ["port/ios/tests/asleep_clock_probe.c"], includes=("port/ios/host",))

    def test_a_sleep_between_the_two_readings(self):
        """The real clock and the time stopped are two readings; a sleep between them must not move the game's clock
        a whole sleep back or forward."""
        run_probe(self, ["port/ios/tests/game_clock_probe.c"], includes=("port/linux/src",))
        body = probe_source.body("port/linux/src/xbox_kernel.c", "platform_clock_nanoseconds")
        calls = probe_source.called_names(body)
        self.assertEqual(calls, ["platform_real_nanoseconds", "posix_background_milliseconds",
                                 "platform_game_clock_step"], "the real clock is read first, then the time stopped")

    def test_no_host_answers_with_a_constant(self):
        for host in HOSTS:
            text = (ROOT / host).read_text()
            body = probe_source.mask(probe_source.body_in(text, "host_lifecycle_background_milliseconds", host))
            self.assertIsNone(re.fullmatch(r"return\s+\d+\s*;", body.strip()),
                              f"{host}: the game's clock would count the time this host could not run")


if __name__ == "__main__":
    unittest.main()
