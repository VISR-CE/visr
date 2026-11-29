"""port/ios/tests/probe_config.h, the probes' shared config override: listed keys, fallbacks, NULLs and truncation."""
import unittest

from c_probe import run_probe


class ProbeConfigTests(unittest.TestCase):
    def test_listed_keys_fallbacks_and_truncation(self):
        run_probe(self, ["port/ios/tests/probe_config_probe.c"], sanitize=True)


if __name__ == "__main__":
    unittest.main()
