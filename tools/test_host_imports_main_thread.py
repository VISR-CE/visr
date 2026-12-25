"""A guest import must not decline because it was called off the main thread. With the game thread on, the guest's
menus call the host's `posix_*` and `host_*` imports from the game thread (`tools/ios_bridges.py` bridges call them
on the calling thread), so an import that returned early when not on main did nothing for every player: the lobby's
invite card and share sheet never opened. An import whose work is main's hops there (`host_main_sync`,
`host_main_async` or a dispatch to the main queue)."""
import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ios_bridges  # noqa: E402
from probekit import source as probe_source  # noqa: E402

HEADERS = (
    (ROOT / "port/runtime/guest/runtime/guest_host.h", r"host_\w+"),
    (ROOT / "port/linux/src/posix.h", r"posix_\w+"),
)
# the Apple hosts' sources (the renderer backend aside, they are all small enough to parse whole)
SOURCES = sorted(
    path for folder in ("port/ios/host", "port/macos") for path in (ROOT / folder).iterdir()
    if path.suffix in (".m", ".c") and path.name != "gpu_metal.m"
)
# a return guarded by a question about the thread: `if (!NSThread.isMainThread || ...) return 0;`, braced or not.
# (A function that only takes a different path per thread, with no return under the question, is not a decline.)
ASKS_THREAD = r"(?:\bisMainThread\b|\bhost_on_main_thread\s*\(|\bpthread_main_np\s*\()"
DECLINES = re.compile(r"\bif\s*\([^;{}]*" + ASKS_THREAD + r"[^;{}]*\)\s*(?:\{[^}]*\breturn\b|return\b)")
HOPS = re.compile(r"\bhost_main_a?sync(_f)?\s*\(|\bdispatch_a?sync(_f)?\s*\(\s*dispatch_get_main_queue\s*\(")


def import_names():
    names = set()
    for header, pattern in HEADERS:
        names.update(name for _, name, _ in ios_bridges.declarations(header, pattern))
    return names


def declining_imports(text, names):
    """The imports defined in a source that return early by the thread they are on and never hop to main."""
    found = []
    for name, _, brace, end in probe_source.definitions(text):
        if name not in names:
            continue
        body = probe_source.mask(text)[brace:end]
        if DECLINES.search(body) and not HOPS.search(body):
            found.append(name)
    return found


class HostImportsMainThreadTests(unittest.TestCase):
    def test_no_import_declines_off_main(self):
        names = import_names()
        self.assertIn("posix_show_invite", names)
        self.assertIn("posix_share_link", names)
        failures = []
        for path in SOURCES:
            for name in declining_imports(path.read_text(errors="replace"), names):
                failures.append(f"{path.relative_to(ROOT)}: {name}")
        self.assertEqual(failures, [], "these imports return early when off the main thread and never hop to it; "
                         "the game thread's call would do nothing")

    def test_the_invite_imports_are_seen(self):
        """The check finds the functions it was written for, in the files that define them."""
        names = import_names()
        defined = {}
        for path in SOURCES:
            for name, _, _, _ in probe_source.definitions(path.read_text(errors="replace")):
                if name in names:
                    defined.setdefault(name, []).append(path.name)
        self.assertIn("host_invite_card.m", defined.get("posix_show_invite", []))
        self.assertIn("host_share.m", defined.get("posix_share_link", []))

    def test_a_decline_is_found(self):
        text = "int posix_show_invite(const char *link, const char *code) {\n    if (!NSThread.isMainThread) return 0;\n    return 1;\n}\n"
        self.assertEqual(declining_imports(text, {"posix_show_invite"}), ["posix_show_invite"])
        hopped = text.replace("return 0;", "{ host_main_sync(^{ }); return 0; }")
        self.assertEqual(declining_imports(hopped, {"posix_show_invite"}), [])
        braced = text.replace("if (!NSThread.isMainThread) return 0;", "if (!host_on_main_thread())\n    {\n        return 0;\n    }")
        self.assertEqual(declining_imports(braced, {"posix_show_invite"}), ["posix_show_invite"])
        either = "void host_sdl_update_joysticks(void) {\n    if (host_on_main_thread()) a(); else b();\n}\n"
        self.assertEqual(declining_imports(either, {"host_sdl_update_joysticks"}), [])


if __name__ == "__main__":
    unittest.main()
