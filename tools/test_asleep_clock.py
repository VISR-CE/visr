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

    def test_no_host_answers_with_a_constant(self):
        for host in HOSTS:
            text = (ROOT / host).read_text()
            bodies = [probe_source.mask(text)[brace:end] for name, _, brace, end in probe_source.definitions(text)
                      if name == "host_lifecycle_background_milliseconds"]
            self.assertEqual(len(bodies), 1, host)
            self.assertIsNone(re.fullmatch(r"\{\s*return\s+\d+\s*;\s*\}", bodies[0]),
                              f"{host}: the game's clock would count the time this host could not run")


if __name__ == "__main__":
    unittest.main()
