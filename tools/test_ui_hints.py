"""Catch a host control that belongs to a menu shown where no menu hears the players: the audio output button and
touch's menu buttons (VISR_PAUSE_MENU) over a closed Duo's notice, whose pause menu waits unseen; and keep the other
hints as they were: any menu up (VISR_MENU_ACTIVE), and play with nothing over it (VISR_TOUCH_GAMEPLAY)."""
from pathlib import Path
import subprocess

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]

PROBE = r'''
#include <assert.h>
#include "halo_ui_hints.h"
int main(void)
{
    /* every state: a menu up, the menus hearing input, the main menu's scene, a map's scene, a movie or loading bar */
    for (int bits = 0; bits < 32; bits++) {
        int active = bits & 1, hear = bits >> 1 & 1, menu = bits >> 2 & 1, play = bits >> 3 & 1, covered = bits >> 4 & 1;
        if (menu && play) continue;
        struct halo_ui_hints h = halo_ui_hints_of(active, hear, menu, play, covered);
        assert(h.pause_menu == (active && hear && !menu));
        assert(h.menu_up == active);
        assert(h.gameplay == (!active && !covered && play));
    }
    /* the pause menu in a game: the button and the menu's touch buttons */
    struct halo_ui_hints paused = halo_ui_hints_of(1, 1, 0, 1, 0);
    assert(paused.pause_menu && paused.menu_up && !paused.gameplay);
    /* a closed Duo's notice: its pause menu is up unseen and hears nobody, so neither; the touch controls stay hidden */
    struct halo_ui_hints closed = halo_ui_hints_of(1, 0, 0, 1, 0);
    assert(!closed.pause_menu && closed.menu_up && !closed.gameplay);
    /* the main menu is not a pause */
    assert(!halo_ui_hints_of(1, 1, 1, 0, 0).pause_menu);
    return 0;
}
'''


def test_a_menu_that_hears_nobody_gets_no_pause_controls(tmp_path):
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(PROBE)
    cc.build([source], output=binary, includes=[str(ROOT / "port/linux/include")])
    subprocess.run([str(binary)], check=True)


HINT_STUBS = r'''
#include <assert.h>
#include <string.h>
#include "halo_ui_hints.h"
enum { CONFIG_SCENE_MENU, CONFIG_SCENE_GAMEPLAY, CONFIG_SCENE_OTHER };
static int scene, covered;
static char play = '?', steady = '?', menu = '?';   /* the last value of each hint the host was sent */
static int halo_scene_class(void) { return scene; }
static int halo_ui_menus_hear_input(void) { return 1; }
static int halo_touch_overlay_covered(void) { return covered; }
static int pc_menu_split_players(void) { return 0; }
static void host_sdl_set_hint(const char *name, const char *value)
{
    if (!strcmp(name, "VISR_TOUCH_GAMEPLAY")) play = *value;
    if (!strcmp(name, "VISR_PRESENT_STEADY")) steady = *value;
    if (!strcmp(name, "VISR_MENU_ACTIVE")) menu = *value;
}
static int touch_gameplay = -1, present_steady = -1, menu_up = -1;
'''

HINT_CASES = r'''
int main(void)
{
    /* the main menu presents steadily: the host's present-stall watchdog is armed there too */
    scene = CONFIG_SCENE_MENU; update(1);
    assert(menu == '1' && play == '0' && steady == '1');
    scene = CONFIG_SCENE_GAMEPLAY; update(0);
    assert(menu == '0' && play == '1' && steady == '1');
    /* the pause menu */
    update(1);
    assert(menu == '1' && play == '0' && steady == '1');
    /* a movie or a loading bar */
    covered = 1; update(0);
    assert(play == '0' && steady == '0');
    covered = 0; update(0);
    assert(play == '1' && steady == '1');
    /* a load blocks the updates: both end before it, and the next update sends them again */
    halo_ui_pointer_load_begins();
    assert(play == '0' && steady == '0');
    update(0);
    assert(play == '1' && steady == '1');
    return 0;
}
'''


def test_the_host_hears_steady_frames_in_menus_and_none_through_a_load(tmp_path):
    device = (ROOT / "port/linux/src/d3d8_device.c").read_text()
    begins = probe_source.function_in(device, "halo_ui_pointer_load_begins", which="VISR_PRESENT_STEADY")
    update = probe_source.function_in(device, "halo_ui_pointer_update", which="static int pause_menu")
    # the hints come first; the rest of the update reads the pointer
    hints = update[update.index("{"):update.index("ui_mouse_hold_update(")].replace("struct host_ui_pointer host;", "")
    source, binary = tmp_path / "hints.c", tmp_path / "hints"
    source.write_text(HINT_STUBS + begins + "\nstatic void update(int menus_active)\n" + hints + "}\n" + HINT_CASES)
    cc.build([source], output=binary, includes=[str(ROOT / "port/linux/include")])
    subprocess.run([str(binary)], check=True)
