"""The server browser's CREATE hosts and goes on to the map, from the bar's one handler.

Bug class: a bar action has one handler, and the Create Game item it replaced had two (`join controller to mp game`,
then `mp type set mode` with the map screen to open). Moved onto the bar, CREATE made the server and opened nothing: the
legend drew its key, the key pressed Y, and the screen did not change ("Tab does nothing"). This runs the real
`browser_create` against fakes of what it calls, and asks what the player is left looking at. It is the probe the
class check in `test_menu_bar_scope.py` names for this action.
"""
from pathlib import Path
import subprocess
from unittest import SkipTest

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
MENU_FUNCTIONS = ROOT / "port/linux/game/menu_functions.c"
FUNCTIONS = ("multiplayer_host_mode", "host_map_open", "browser_create")
ENUMERATION = "_host_server_made"

PROBE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int boolean;
typedef short word;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
void platform_log(const char *format, ...);
struct widget_instance { int unused; };
struct event_record { int unused; };
struct player_profile { int unused; };
enum { _multiplayer_mode_host_internet = 1 };
#define HOST_PROFILE_NAME "profile screen"
#define HOST_MAP_SELECT_NAME "map screen"
#define CHECK(condition) do { if (!(condition)) { fprintf(stderr, "line %d: %s\n", __LINE__, #condition); exit(1); } } while (0)

static struct { short controller; boolean visited; } host_profile = { NONE, FALSE };
static int has_profile, online = 1, server_started, server_exists = 1, errors;
static char opened[8][32];
static int opened_count;

/* fake: the Internet setting the case chooses */
int config_boolean(char const *name) { (void)name; return online; }
static boolean campaign_fail(void) { errors++; return FALSE; }
/* fake: whether the server the host started is there (a game's port in use leaves none) */
void *global_network_game_server_get(void) { return server_exists ? (void *)&server_exists : NULL; }
static void multiplayer_mode_apply(short mode) { (void)mode; }
static boolean campaign_profile(short controller, struct player_profile *profile)
	{ (void)controller; (void)profile; return has_profile; }
static boolean multiplayer_player(short controller) { (void)controller; return TRUE; }
static boolean multiplayer_host_start(struct widget_instance *widget, struct event_record *event, boolean *deleted)
	{ (void)widget; (void)event; (void)deleted; server_started++; return TRUE; }
boolean ui_widget_port_open(struct widget_instance *widget, char const *name, boolean *widget_deleted)
{
	(void)widget; (void)widget_deleted;
	snprintf(opened[opened_count++], sizeof(opened[0]), "%s", name);
	return TRUE;
}
'''

CASES = r'''
int main(int argc, char **argv)
{
	struct widget_instance widget = {0};
	struct event_record event = {0};
	boolean deleted = FALSE, result;

	(void)argc;
	if (!strcmp(argv[1], "profile"))
	{
		has_profile = 1;
		result = browser_create(&widget, &event, 0, &deleted);
		CHECK(result && server_started == 1);
		/* the server is made and the map is next: not nothing */
		CHECK(opened_count == 1 && !strcmp(opened[0], HOST_MAP_SELECT_NAME));
	}
	else if (!strcmp(argv[1], "no_profile"))
	{
		/* the profile screen opens, and host_profile_continue goes on to the map once there is a profile */
		has_profile = 0;
		result = browser_create(&widget, &event, 0, &deleted);
		CHECK(result && server_started == 0);
		CHECK(opened_count == 1 && !strcmp(opened[0], HOST_PROFILE_NAME));
	}
	else if (!strcmp(argv[1], "port_in_use"))
	{
		/* the server did not start: the browser says so and opens nothing */
		has_profile = 1;
		server_exists = 0;
		result = browser_create(&widget, &event, 0, &deleted);
		CHECK(!result && errors == 1 && opened_count == 0);
	}
	else if (!strcmp(argv[1], "offline"))
	{
		has_profile = 1;
		online = 0;
		result = browser_create(&widget, &event, 0, &deleted);
		CHECK(!result && errors == 1 && server_started == 0 && opened_count == 0);
	}
	return 0;
}
'''


def build(tmp_path, mutate=None):
    if not cc.available():
        raise SkipTest("A C compiler is required for the browser CREATE probe")
    text = MENU_FUNCTIONS.read_text()
    parts = [probe_source.function_in(text, name, "menu_functions.c") for name in FUNCTIONS]
    body = probe_source.enumeration_in(text, ENUMERATION, "menu_functions.c") + "\n" + "\n".join(parts)
    if mutate:
        mutated = mutate(body)
        assert mutated != body, "the mutation changed nothing"
        body = mutated
    path, binary = tmp_path / "create.c", tmp_path / "create"
    path.write_text(PROBE + body + CASES)
    cc.build([path], output=binary, std="gnu11", port_stubs=True,
             relaxed=["unused-function", "unused-variable"])
    return binary


def run(binary, case):
    return subprocess.run([str(binary), case], check=False).returncode


def test_create_with_a_profile_makes_the_server_and_opens_the_map(tmp_path):
    assert run(build(tmp_path), "profile") == 0


def test_create_without_a_profile_opens_the_profile_screen_first(tmp_path):
    assert run(build(tmp_path), "no_profile") == 0


def test_create_that_makes_no_server_says_so_and_opens_nothing(tmp_path):
    assert run(build(tmp_path), "port_in_use") == 0


def test_create_with_internet_off_says_so_and_does_nothing_else(tmp_path):
    assert run(build(tmp_path), "offline") == 0


def test_a_create_that_leaves_the_browser_showing_fails_the_probe(tmp_path):
    """Negative control: the CREATE of Dec 6, which made the server and opened nothing."""
    dropped = lambda body: body.replace("return host_map_open(widget, widget_deleted);", "return TRUE;")
    assert run(build(tmp_path, dropped), "profile") != 0


def test_a_create_that_opens_the_map_without_a_server_fails_the_probe(tmp_path):
    """Negative control: the feedback the Create Game item gave when the server was not made."""
    unchecked = lambda body: body.replace("if (!global_network_game_server_get())", "if (0)")
    assert run(build(tmp_path, unchecked), "port_in_use") != 0
