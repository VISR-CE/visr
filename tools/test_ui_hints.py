"""Catch a host control that belongs to a menu shown where no menu hears the players: the audio output button and
touch's menu buttons (VISR_PAUSE_MENU) over a closed Duo's notice, whose pause menu waits unseen; and keep the other
hints as they were: any menu up (VISR_MENU_ACTIVE), and play with nothing over it (VISR_TOUCH_GAMEPLAY)."""
from pathlib import Path
import subprocess

from probekit import cc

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
