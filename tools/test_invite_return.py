"""Back from an invite's Direct Link leaves the interrupted screen's flow as it was.

Bug class: stale flow state after an interrupting flow. An invite opens Direct Link over whatever screen is up and
sets the mode, the number of players and their controllers for a join. Back then returned to the interrupted screen
without putting those back: a co-op game being set up started with one player, and an internet game being hosted was
made in a mode nobody can join. This runs the real invite, Back and mode functions against fakes of the screens.
"""
from pathlib import Path
import subprocess
from unittest import SkipTest

from probekit import cc, source

ROOT = Path(__file__).resolve().parents[1]
MENU_FUNCTIONS = ROOT / "port/linux/game/menu_functions.c"
MENU_EVENTS = ROOT / "source/interface/ui_widget_event_handler_functions.c"
FUNCTIONS = ("multiplayer_mode_apply", "code_screen_back", "invite_return_save", "invite_jump")

PROBE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HALO_IOS 1
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define MAXIMUM_LOCAL_PLAYERS 4
#define CODE_NAME "code"
#define CHECK(condition) do { if (!(condition)) { fprintf(stderr, "line %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
enum { SCREEN_CODE = 7, SCREEN_SETUP, SCREEN_LOBBY };
enum { _multiplayer_mode_lan, _multiplayer_mode_server_browser, _multiplayer_mode_direct_link,
	_multiplayer_mode_host_internet };
struct widget_instance { int definition_tag_index; };
static struct { boolean invite_jump, invite_pending; short mode; } multiplayer;
static struct { char text[8]; boolean sent; } code_screen;
static boolean browser_filters_returning;
static short player_spawn_count, controllers[MAXIMUM_LOCAL_PLAYERS];
static int opened, browsing;
static struct { short mode, spawn; } returned;
static void lobby_browser_end(void) { browsing = FALSE; }
static void menu_internet_screen_opened(void) { }
static int tag_loaded(unsigned long group, char const *name) { (void)group; (void)name; return SCREEN_CODE; }
static boolean text_field_editing(void *field) { (void)field; return FALSE; }
static void text_field_end(boolean keep) { (void)keep; }
static boolean ui_widget_port_open(struct widget_instance *widget, char const *name, boolean *deleted)
	{ (void)widget; CHECK(!strcmp(name, CODE_NAME)); opened++; *deleted = TRUE; return TRUE; }
/* fake: the screen under it opens again; what its own events see */
static void ui_widget_port_go_back(struct widget_instance *widget)
	{ (void)widget; returned.mode = multiplayer.mode; returned.spawn = player_spawn_count; }
/* (player_ui.c, whose set asserts on a controller that is none) */
static void player_ui_reset_single_player_local_player_controllers(void)
	{ memset(controllers, NONE, sizeof(controllers)); }
static short player_ui_get_single_player_local_player_controller(short player)
	{ CHECK(player >= 0 && player < MAXIMUM_LOCAL_PLAYERS); return controllers[player]; }
static void player_ui_set_single_player_local_player_controller(short player, short controller)
	{ CHECK(player >= 0 && player < MAXIMUM_LOCAL_PLAYERS); CHECK(controller >= 0 && controller < 4);
	controllers[player] = controller; }
'''

CASES = r'''
static struct widget_instance setup = { SCREEN_SETUP }, code = { SCREEN_CODE }, lobby = { SCREEN_LOBBY };

static void flow(short mode, short spawn, short first, short second)
{
	menu_invite_return_forget();
	multiplayer.mode = mode;
	player_spawn_count = spawn;
	player_ui_reset_single_player_local_player_controllers();
	controllers[0] = first;
	controllers[1] = second;
	opened = 0;
}

static void check_flow(short mode, short spawn, short first, short second)
{
	CHECK(multiplayer.mode == mode && player_spawn_count == spawn);
	CHECK(controllers[0] == first && controllers[1] == second && controllers[2] == NONE && controllers[3] == NONE);
	/* put back before the screen opened again, not after */
	CHECK(returned.mode == mode && returned.spawn == spawn);
}

int main(void)
{
	boolean deleted = FALSE;

	/* co-op being set up, its players on the second and first controllers */
	flow(_multiplayer_mode_lan, 2, 1, 0);
	invite_jump(&setup);
	CHECK(opened == 1 && multiplayer.mode == _multiplayer_mode_direct_link && player_spawn_count == 1 && controllers[0] == NONE);
	CHECK(code_screen_back(&code, &deleted) && deleted);
	check_flow(_multiplayer_mode_lan, 2, 1, 0);

	/* an internet game being hosted; one player, no controllers */
	flow(_multiplayer_mode_host_internet, 1, NONE, NONE);
	invite_jump(&setup);
	code_screen_back(&code, &deleted);
	check_flow(_multiplayer_mode_host_internet, 1, NONE, NONE);

	/* a second invite, on Direct Link and on its lobby: the first screen's flow is the one kept */
	flow(_multiplayer_mode_lan, 2, 0, 1);
	invite_jump(&setup);
	invite_jump(&code);
	CHECK(opened == 1);
	invite_jump(&lobby);
	CHECK(opened == 2);
	code_screen_back(&code, &deleted);
	check_flow(_multiplayer_mode_lan, 2, 0, 1);

	/* a flow over (the main menu) or another begun: nothing of it comes back */
	flow(_multiplayer_mode_lan, 2, 0, 1);
	invite_jump(&setup);
	menu_invite_return_forget();
	code_screen_back(&code, &deleted);
	check_flow(_multiplayer_mode_direct_link, 1, NONE, NONE);
	flow(_multiplayer_mode_lan, 2, 0, 1);
	invite_jump(&setup);
	multiplayer_mode_apply(_multiplayer_mode_server_browser);
	code_screen_back(&code, &deleted);
	check_flow(_multiplayer_mode_server_browser, 1, NONE, NONE);

	/* the list of games: a second invite ends its browsing again */
	flow(_multiplayer_mode_server_browser, 1, NONE, NONE);
	browsing = TRUE;
	invite_jump(&setup);
	CHECK(!browsing);
	code_screen_back(&code, &deleted);
	browsing = TRUE;
	invite_jump(&setup);
	CHECK(!browsing);
	return 0;
}
'''


def test_back_from_an_invite_puts_the_interrupted_flow_back(tmp_path):
    if not cc.available():
        raise SkipTest("no C compiler")
    production = source.region(MENU_FUNCTIONS, "invite_return") + "\n".join(
        source.function(MENU_FUNCTIONS, name) for name in FUNCTIONS)
    probe = tmp_path / "invite_return_probe.c"
    probe.write_text(PROBE + production + CASES, encoding="utf-8")
    program = tmp_path / "invite_return_probe"
    cc.build([probe], output=program, std="gnu11", sanitize=True)
    result = subprocess.run([program], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_the_main_menu_forgets_an_interrupted_flow():
    assert "menu_invite_return_forget();" in source.function(MENU_EVENTS, "main_menu_initialize")
