"""A launch string reaches the game whole (bug class: a launch value cut by a fixed buffer on its way to the game).

A benchmark suite longer than 298 characters was copied into a 320-byte buffer and lost its last runs without a word.
`guest_environment_probe.c` proves `host_guest_environment_entry` carries any length; this keeps the host using it.
"""
import pathlib
import re
import unittest

from probekit import source

ROOT = pathlib.Path(__file__).resolve().parents[1]


class GuestEnvironmentEntryTests(unittest.TestCase):
    def test_the_host_formats_no_string_into_a_fixed_buffer_for_the_game(self):
        """a string has no length the host knows, so no `NAME=...%s` for the game is formatted into a fixed buffer:
        every launch string goes through `host_guest_environment_entry`"""
        main = source.function(ROOT / "port/ios/host/host_main.m", "main")
        launch_strings = set(re.findall(r"(\w+)\s*=\s*getenv\(", main))
        fixed = re.findall(r'snprintf\(\s*env_\w+\s*,\s*sizeof\(env_\w+\)\s*,\s*"(HALO_\w+=[^"]*)"', main)
        self.assertGreater(len(fixed), 3)
        self.assertEqual([entry for entry in fixed if "%s" in entry], [])
        for name in ("benchmark_suite", "photo_mode", "map_pictures"):
            self.assertIn(name, launch_strings)
            self.assertRegex(main, r'host_guest_environment_entry\("HALO_\w+",\s*%s\)' % name)


if __name__ == "__main__":
    unittest.main()
