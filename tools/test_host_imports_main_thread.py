"""A guest import must not decline because it was called off the main thread. With the game thread on, the guest's
menus call the host's `posix_*` and `host_*` imports from the game thread (`tools/ios_bridges.py` bridges call them
on the calling thread), so an import that returned early when not on main did nothing for every player: the lobby's
share sheet never opened. An import whose work is main's hops there (`host_main_sync`,
`host_main_async` or a dispatch to the main queue).

Nor may an import stop the game's thread behind a box that waits for an answer: the Mac's "Invite link copied" alert
held a hosted lobby until OK was pressed, while the host pasted the link somewhere else. Only the guest's two message
box bridges may show one, and the guest's own boxes are counted in a ledger so a new one is a decision."""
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
# a box or panel that waits for the player, or a wait with no limit
MODAL = re.compile(r"\bhost_alert\s*\(|\brunModal(Session)?\b|\bSDL_Show(Simple)?MessageBox\s*\(|\bDISPATCH_TIME_FOREVER\b|"
                   r"\bhost_modal_wait\s*\(")
# the guest's message boxes arrive through these two; what may ask for one is the ledger below
MODAL_BRIDGES = {"host_sdl_show_simple_message_box", "host_sdl_show_message_box"}
# The guest's boxes that wait for OK (`platform_show_message`), by file. Each stops the game's thread while it is up.
# The three in ui_widget_event_handler_functions.c ("unsupported gametype") can be reached by a host in its lobby and
# are recorded as open; the others refuse a join or a missing multiplayer map, with no game hosted. A new one belongs in
# `console_notice` or the menus' dialog instead.
GUEST_BOXES = {
    # INTERNET PLAY turned off in SETTINGS: it stops only at the next start on this line, and the box says so
    "port/linux/game/menu_functions.c": 1,
    "source/cache/cache_files.c": 1,
    "source/interface/ui_widget_event_handler_functions.c": 3,
    "source/networking/network_client_manager.c": 5,
}
GUEST_FOLDERS = ("source", "port/linux/src", "port/linux/game")
BOX_CALL = re.compile(r"(?<![\w ])\s*platform_show_message\s*\(|[=(,;{}]\s*platform_show_message\s*\(")


def guest_boxes():
    """How many times each guest source calls `platform_show_message` (declarations and its definition aside)."""
    counts = {}
    for folder in GUEST_FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.c")):
            text = path.read_text(errors="replace")
            if "platform_show_message" not in text:
                continue
            masked = probe_source.mask(text)
            calls = [match for match in re.finditer(r"\bplatform_show_message\s*\(", masked)
                     if not re.search(r"\bvoid\s+$", masked[max(0, match.start() - 8):match.start()])]
            if calls:
                counts[str(path.relative_to(ROOT))] = len(calls)
    return counts


def modal_imports(text, names):
    """The imports defined in a source whose own body shows a box that waits or waits without limit."""
    masked = probe_source.mask(text)
    return [name for name, _, brace, end in probe_source.definitions(text)
            if name in names and MODAL.search(masked[brace:end])]


def import_names():
    names = set()
    for header, pattern in HEADERS:
        names.update(name for _, name, _ in ios_bridges.declarations(header, pattern))
    return names


def definitions(text, names):
    """(name, body) of the imports a source defines. Comments and literals are blanked first, for their braces."""
    text = re.sub(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)+\'|/\*.*?\*/|//[^\n]*', " ", text, flags=re.S)
    for match in re.finditer(r"(?m)^(?:[A-Za-z_][\w \t*]*?[ \t*])(\w+)[ \t]*\([^;{}]*\)\s*\{", text):
        if match[1] not in names:
            continue
        depth, end = 1, match.end()
        while depth and end < len(text):
            depth += (text[end] == "{") - (text[end] == "}")
            end += 1
        assert not depth, f"{match[1]}: its body does not end"
        yield match[1], text[match.end():end]


def declining_imports(text, names):
    """The imports defined in a source that return early by the thread they are on and never hop to main."""
    found = []
    for name, body in definitions(text, names):
        if DECLINES.search(body) and not HOPS.search(body):
            found.append(name)
    return found


class HostImportsMainThreadTests(unittest.TestCase):
    def test_no_import_declines_off_main(self):
        names = import_names()
        self.assertIn("posix_share_link", names)
        failures = []
        for path in SOURCES:
            for name in declining_imports(path.read_text(errors="replace"), names):
                failures.append(f"{path.relative_to(ROOT)}: {name}")
        self.assertEqual(failures, [], "these imports return early when off the main thread and never hop to it; "
                         "the game thread's call would do nothing")

    def test_no_import_waits_behind_a_box(self):
        names = import_names()
        failures = []
        for path in SOURCES:
            for name in modal_imports(path.read_text(errors="replace"), names):
                if name not in MODAL_BRIDGES:
                    failures.append(f"{path.relative_to(ROOT)}: {name}")
        self.assertEqual(failures, [], "these imports show a box that waits or wait without limit; the game's thread, "
                         "and a hosted game with it, stops until the player answers")

    def test_the_mac_copies_the_invite_without_a_box(self):
        text = (ROOT / "port/macos/host_macos_services.m").read_text()
        self.assertEqual(modal_imports(text, {"posix_share_link"}), [])
        self.assertEqual(modal_imports("int posix_share_link(const char *link) {\n    host_alert(\"a\", \"b\", \"OK\", NULL);\n"
                                       "    return 1;\n}\n", {"posix_share_link"}), ["posix_share_link"])
        menus = (ROOT / "port/linux/game/menu_functions.c").read_text()
        self.assertIn('console_notice("Invite link copied")', menus)

    def test_the_guests_boxes_are_the_ledgers(self):
        self.assertEqual(guest_boxes(), GUEST_BOXES, "a box that waits for OK stops the game's thread, and a hosted "
                         "game with it: use console_notice or the menus' dialog, or record the new box here with why")

    def test_the_share_sheet_is_seen(self):
        """The check finds the function it was written for, in the file that defines it."""
        names = import_names()
        defined = {}
        for path in SOURCES:
            for name, _ in definitions(path.read_text(errors="replace"), names):
                defined.setdefault(name, []).append(path.name)
        self.assertGreater(len(defined), 130)
        self.assertIn("host_share.m", defined.get("posix_share_link", []))

    def test_a_decline_is_found(self):
        text = "int posix_share_link(const char *link) {\n    if (!NSThread.isMainThread) return 0;\n    return 1;\n}\n"
        self.assertEqual(declining_imports(text, {"posix_share_link"}), ["posix_share_link"])
        hopped = text.replace("return 0;", "{ host_main_sync(^{ }); return 0; }")
        self.assertEqual(declining_imports(hopped, {"posix_share_link"}), [])
        braced = text.replace("if (!NSThread.isMainThread) return 0;", "if (!host_on_main_thread())\n    {\n        return 0;\n    }")
        self.assertEqual(declining_imports(braced, {"posix_share_link"}), ["posix_share_link"])
        either = "void host_sdl_update_joysticks(void) {\n    if (host_on_main_thread()) a(); else b();\n}\n"
        self.assertEqual(declining_imports(either, {"host_sdl_update_joysticks"}), [])


if __name__ == "__main__":
    unittest.main()
