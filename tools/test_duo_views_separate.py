"""Catch the class "a reader of one frame decides for itself whether each view has a display of its own": the windows,
the frame's size, the HUD, the divider, the menus' form and the pointer each asked in their own words (the host's
displays, the players, the windows, a view's surface, the frame's shape), and four fixes in a row made two of them agree
again. `halo_views_separate()` (port/linux/include/halo_view_display.h) is the one answer, latched once a frame. The
first test runs the real halo_view_display.c: the answer is the host's two displays and a frame of two views, it does
not move inside a frame, and a view has a display only while it is true. The second refuses every other spelling in the
game's code, and each refused spelling is shown to be caught by putting it back."""
from pathlib import Path
import re
import subprocess

import pytest

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
DISPLAYS = "port/linux/src/halo_view_display.c"

PROBE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "halo_view_display.h"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static int host_shows, host_closed, windows, window_reads;
static struct halo_view_display host_displays[2] = {{1.4f, 230, 1278, {0.01f, 0.02f, 0.03f, 0.04f}}, {1.47f, 461, 1383, {0.18f, 0, 0, 0.05f}}};
/* fake: the host's answer, as each case sets it */
_Bool host_duo_dual_view_displays(struct halo_view_display *out)
{ if (host_shows) memcpy(out, host_displays, sizeof(host_displays)); return host_shows != 0; }
/* fake: as each case sets it */
_Bool host_duo_dual_closed(void) { return host_closed != 0; }
/* fake: no hole */
int host_duo_dual_holes(float *out) { (void)out; return 0; }
/* fake: the views the frame draws, as each case sets it; counts its readers */
short main_get_window_count(void) { window_reads++; return (short)windows; }
/* fake: two-screen play is on (off is test_duo_off_costs_nothing.py's) */
static const char *config_string(const char *key) { (void)key; return "auto"; }
/* fake: no setting changes */
static unsigned long config_changes(void) { return 1; }
/* DISPLAYS */
int main(void)
{
    struct halo_view_display got;
    for (host_shows = 0; host_shows < 2; host_shows++)
    for (host_closed = 0; host_closed < 2; host_closed++)
    for (windows = 1; windows <= 4; windows++)
    {
        int now_shows = host_shows, now_windows = windows, expected = host_shows && windows == 2, view;
        float insets[4] = {0, 0, 0, 0};

        window_reads = 0;
        halo_view_displays_latch();
        /* (before the game's globals exist the host shows nothing, and the count is not read) */
        CHECK(host_shows || !window_reads);
        /* one answer for the frame: neither the host (its own thread) nor the game moves it before the next latch */
        host_shows = !host_shows; windows = windows == 2 ? 1 : 2;
        CHECK(halo_views_separate() == expected);
        /* a view has a display of its own exactly while the views are separate, and only the two views do */
        for (view = -1; view <= 2; view++)
        {
            memset(&got, 0, sizeof(got));
            CHECK(halo_view_display(view, &got) == (expected && view >= 0 && view < 2));
            CHECK(!(expected && view >= 0 && view < 2) || !memcmp(&got, &host_displays[view], sizeof(got)));
        }
        /* a whole frame that the host's two displays show keeps clear of both, whatever the frame draws */
        halo_view_frame_insets(insets);
        CHECK(insets[0] == (now_shows ? 0.18f : 0.0f) && insets[1] == (now_shows ? 0.02f : 0.0f));
        host_shows = now_shows; windows = now_windows;
    }
    return 0;
}
'''


def build(tmp_path, displays):
    # (the header by its path: port/linux/include holds the guest's own stdio.h)
    header = f'#include "{ROOT / "port/linux/include/halo_view_display.h"}"'
    text = PROBE.replace('#include "halo_view_display.h"', header).replace(
        "/* DISPLAYS */", re.sub(r'#include "(\.\./include/halo_view_display|port_config)\.h"', "", displays))
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(text)
    cc.build([source], output=binary, defines=["HALO_ILP32=1"])
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_one_latched_answer_for_the_frame(tmp_path):
    result = build(tmp_path, probe_source.read(DISPLAYS))
    assert result.returncode == 0, result.stderr
    # every frame takes it before its windows are shaped, the loading screens' frames too
    for render in ("main_game_render", "main_pregame_render"):
        probe_source.assert_reaches("source/main/main.c", render, "halo_view_displays_latch(")


@pytest.mark.parametrize("before, after", [
    # the host's displays alone, as hud_draw.c, interface.c and d3d8_device.c had it (a frame of one view)
    ("separate = presented && main_get_window_count() == 2;", "separate = presented;"),
    # read when asked, not latched
    ("\treturn separate;\n}\n\n_Bool halo_view_display(",
     "\treturn host_duo_dual_view_displays(displays) && main_get_window_count() == 2;\n}\n\n_Bool halo_view_display("),
    # a view's display given out while the views share one
    ("if (!separate || view < 0 || view > 1)", "if (!presented || view < 0 || view > 1)"),
])
def test_the_probe_catches_another_answer(tmp_path, before, after):
    result = build(tmp_path, probe_source.mutated(probe_source.read(DISPLAYS), before, after))
    assert result.returncode != 0


# The game's code and the host's, where a frame's readers are.
TREES = ("source", "port/linux", "port/ios/host", "port/macos", "port/runtime")
SUFFIXES = {".c", ".h", ".m", ".mm", ".cpp"}
# What a frame's views are counted with: asking one of these beside the answer is a second answer.
COUNTS = r"\b(?:local_player_count|players_port_local_player_count|halo_viewed_player_count|main_get_window_count)\s*\("
ANSWERS = r"\b(?:halo_views_separate|ui_views_separate|halo_view_display|halo_ui_view_surface|halo_screen_of_views)\s*\("
# The frame's shape, for what is placed or sized against the frame's rectangle, and the draw in hand: each a different
# fact from the answer, with the few readers that need it.
SCOPED = {
    "halo_screen_of_views": {("port/linux/src/d3d8_device.c", "halo_screen_of_views"),
                             ("source/main/main.c", "compute_window_bounds"),
                             ("source/interface/hud_draw.c", "hud_split_hud_scale")},
    "halo_ui_surface_active": {("port/linux/src/d3d8_device.c", "halo_ui_surface_active"),
                               ("source/interface/ui_widget.c", "ui_mouse_targets_closed"),
                               ("source/interface/ui_widget.c", "render_ui_widgets")},
    # the host's own answer has one reader, the latch
    "host_duo_dual_view_displays": {("port/linux/src/halo_view_display.c", "halo_view_displays_latch"),
                                    ("port/ios/host/host_duo_dual.m", "host_duo_dual_view_displays"),
                                    ("port/macos/host_macos_services.m", "host_duo_dual_view_displays")},
}
LATCH = "port/linux/src/halo_view_display.c"


def spellings(path: str, text: str) -> list[str]:
    """Each place a file asks whether the views have displays of their own in words other than the one answer's."""
    masked = probe_source.mask(text)
    found = []

    def line(index):
        return masked.count("\n", 0, index) + 1

    # the getter as a predicate: asked for no display
    for match in re.finditer(r"\bhalo_view_display\s*\(\s*[^,()]+,\s*(?:NULL|0)\s*\)", masked):
        found.append(f"{path}:{line(match.start())}: halo_view_display(view, NULL): ask halo_views_separate()")
    # the name the surfaces answered by
    for match in re.finditer(r"\bhalo_ui_view_has_surface\b", masked):
        found.append(f"{path}:{line(match.start())}: halo_ui_view_has_surface: ask halo_views_separate()")
    # the answer and a count of the views in one statement
    if path != LATCH:
        start = 0
        # (a statement ends at a semicolon or at a block's edge)
        for statement in masked.translate(str.maketrans(dict.fromkeys(map(chr, (0x7b, 0x7d)), ";"))).split(";"):
            if re.search(ANSWERS, statement) and re.search(COUNTS, statement):
                answer = start + re.search(ANSWERS, statement).start()
                found.append(f"{path}:{line(answer)}: the answer beside a count of the players or the windows: "
                             "halo_views_separate() has counted them")
            start += len(statement) + 1
    # the facts that are not the answer, outside the readers that need them
    definitions = None
    for name, readers in SCOPED.items():
        for match in re.finditer(rf"\b{name}\s*\(", masked):
            if definitions is None:
                definitions = probe_source.definitions(text, path)
            inside = [item[0] for item in definitions if item[1] <= match.start() < item[3]]
            if inside and (path, inside[0]) not in readers:
                found.append(f"{path}:{line(match.start())}: {name}() in `{inside[0]}`: not the answer to whether the "
                             "views have displays of their own (halo_views_separate())")
    return found


def tree_files():
    names = subprocess.run(["git", "ls-files", "--", *TREES], cwd=ROOT, capture_output=True, text=True, check=True)
    return [name for name in names.stdout.splitlines()
            if Path(name).suffix in SUFFIXES and "/tests/" not in name and "/third_party/" not in name]


def test_nothing_asks_another_way():
    found = []
    for name in tree_files():
        text = probe_source.read(name)
        if "halo_" in text or "host_duo_dual_view_displays" in text:
            found += spellings(name, text)
    assert not found, "\n".join(found)


# One of each spelling the review found, put back where it was.
@pytest.mark.parametrize("path, before, after", [
    ("source/interface/hud_draw.c", "\treturn halo_views_separate();",
     "\treturn halo_viewed_player_count() == 2 && halo_view_display(0, NULL);"),
    ("source/interface/hud_draw.c", "if (halo_view_display(render.window_index, &display))",
     "if (halo_viewed_player_count() == 2 && halo_view_display(render.window_index, &display))"),
    ("source/interface/hud_draw.c", "if (halo_views_separate() && halo_screen_of_views())",
     "if (halo_screen_of_views() && halo_viewed_player_count() == 2)"),
    ("port/linux/game/ui_surface.c", "if (!halo_view_display(view, &display))",
     "if (local_player_count() != 2 || main_get_window_count() != 2 || !halo_view_display(view, &display))"),
    ("port/linux/src/d3d8_device.c", "halo_view_display(1, &displays[1]) && !progress_bar_is_active())",
     "halo_view_display(1, &displays[1]) && main_get_window_count() == 2 && !progress_bar_is_active())"),
])
def test_each_old_spelling_is_refused(path, before, after):
    assert not spellings(path, probe_source.read(path))
    assert spellings(path, probe_source.mutated(probe_source.read(path), before, after))
