"""Which teams are friends, and what a betrayal does to that: source/game/game_allegiance.c, compiled whole.

The classes of bug: a pair of teams found in one order only, a team number past the table read out of it (in a free for
all every player is a team), and an alliance that does not come back once its incidents have decayed."""
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

ALLEGIANCE = "source/game/game_allegiance.c"
CSERIES_HEADER = "source/cseries/cseries.h"
HEADERS = ("cseries/cseries.h", "cseries/errors.h", "ai/ai.h", "saved games/game_state.h")

# fake: the parts of the engine's headers the file uses, with a halt turned into a failed probe
ENGINE = r"""
#ifndef FAKE_ENGINE_H
#define FAKE_ENGINE_H
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* the game is a 32-bit program: its long is 32 bits */
#define long int
typedef unsigned char boolean;
typedef unsigned char byte;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
enum { LONG_BITS = 32, LONG_BITS_BITS = 5, _error_silent = 0 };
#define match_assert(file, line, condition) ((condition) ? (void)0 : (printf("HALT %s\n", #condition), exit(3)))
#define display_assert(text, file, line, fatal) (printf("HALT %s\n", text), exit(3))
#define system_exit(code) exit(4)
#define csmemcpy memcpy
#define csmemset memset
static int errors, handled, handled_teams[2], handled_broken, handled_forever;
/* fake: the log */
#define error(...) (errors++)
/* fake: a block of exactly the size asked for, so that a read past it is seen */
static void *game_state_malloc(char const *name, char const *type, long size)
{
	(void)name; (void)type;
	return malloc((size_t)size);
}
/* fake: the AI, which is told who fell out with whom */
static void ai_handle_allegiance_status_changed(short team1, short team2, boolean broken, boolean forever)
{
	handled++;
	handled_teams[0] = team1;
	handled_teams[1] = team2;
	handled_broken = broken;
	handled_forever = forever;
}
ENGINE_MACROS
#endif
"""

MAIN = r"""
#define EXPECT(condition) do { if (!(condition)) { printf("FAIL line %d: " #condition "\n", __LINE__); return 1; } } while (0)
enum { PLAYER = 1, HUMAN, COVENANT, FLOOD, SENTINEL };

static int enemies(int a, int b) { return game_team_is_enemy(a, b) && game_team_is_enemy(b, a); }
static int friends(int a, int b) { return !game_team_is_enemy(a, b) && !game_team_is_enemy(b, a); }
static int allies(int a, int b) { return game_team_is_ally(a, b) && game_team_is_ally(b, a); }
static int strangers(int a, int b) { return !game_team_is_ally(a, b) && !game_team_is_ally(b, a); }

static int incidents(int a, int b)
{
	return game_allegiance_get_incidents(a, b, NULL);
}

static int test_new_map(void)
{
	int a, b;

	for (a = 0; a < 40; a++)
		for (b = 0; b < 40; b++)
		{
			EXPECT(game_team_is_enemy(a, b) == (a != b));
			EXPECT(!game_team_is_ally(a, b));
		}
	return 0;
}

/* every pair the table holds, made in one order and unmade in the other, touches no other pair */
static int test_pairs(void)
{
	int a, b, c, d;

	for (a = 0; a < NUMBER_OF_GAME_TEAMS; a++)
		for (b = 0; b < a; b++)
		{
			game_allegiance_create(a, FALSE, b, FALSE, NONE, NONE, FALSE);
			for (c = 0; c < NUMBER_OF_GAME_TEAMS; c++)
				for (d = 0; d < NUMBER_OF_GAME_TEAMS; d++)
				{
					int pair = (c == a && d == b) || (c == b && d == a);

					EXPECT(game_team_is_ally(c, d) == pair);
					EXPECT(game_team_is_enemy(c, d) == (c != d && !pair));
				}
			EXPECT(!game_team_ally_status_changed(a, b));
			EXPECT(game_allegiance_remove(b, a));
			EXPECT(handled_broken && handled_forever);
			EXPECT(enemies(a, b) && strangers(a, b));
			EXPECT(!game_allegiance_remove(a, b));
		}
	return 0;
}

static int test_table(void)
{
	int team;
	short threshold;

	/* a pair made again, either way around, is the same alliance with the new terms */
	game_allegiance_create(PLAYER, FALSE, HUMAN, TRUE, 5, 10, FALSE);
	game_allegiance_create(HUMAN, TRUE, PLAYER, FALSE, 7, 10, FALSE);
	EXPECT(game_allegiance_globals->allegiance_count == 1);
	EXPECT(game_allegiance_get_incidents(PLAYER, HUMAN, &threshold) == 0 && threshold == 7);
	EXPECT(game_allegiance_get_incidents(PLAYER, FLOOD, &threshold) == 0 && threshold == NONE);
	/* eight is the most: the ninth is refused, and the rest stand */
	for (team = 3; team < NUMBER_OF_GAME_TEAMS; team++)
		game_allegiance_create(PLAYER, FALSE, team, TRUE, team, NONE, FALSE);
	EXPECT(game_allegiance_globals->allegiance_count == 8 && errors == 0);
	game_allegiance_create(COVENANT, FALSE, FLOOD, FALSE, 1, NONE, FALSE);
	EXPECT(game_allegiance_globals->allegiance_count == 8 && errors == 1);
	EXPECT(enemies(COVENANT, FLOOD) && strangers(COVENANT, FLOOD));
	/* one out of the middle: the others keep their terms */
	EXPECT(game_allegiance_remove(FLOOD, PLAYER));
	for (team = 3; team < NUMBER_OF_GAME_TEAMS; team++)
	{
		game_allegiance_get_incidents(team, PLAYER, &threshold);
		EXPECT(threshold == (team == FLOOD ? NONE : team));
		EXPECT(allies(team, PLAYER) == (team != FLOOD));
	}
	return 0;
}

static int test_betrayal(void)
{
	boolean now = 9;
	int tick;

	/* only the humans mind being shot */
	game_allegiance_create(PLAYER, FALSE, HUMAN, TRUE, 4, 10, TRUE);
	handled = 0;
	EXPECT(!game_allegiance_incident(HUMAN, PLAYER, _allegiance_incident_betrayal, &now));
	EXPECT(!game_allegiance_incident(PLAYER, FLOOD, _allegiance_incident_betrayal, &now));
	EXPECT(incidents(PLAYER, HUMAN) == 0);
	EXPECT(!game_allegiance_incident(PLAYER, HUMAN, _allegiance_incident_betrayal, &now));
	EXPECT(incidents(HUMAN, PLAYER) == 3 && friends(PLAYER, HUMAN) && handled == 0 && now == 9);
	EXPECT(game_allegiance_incident(PLAYER, HUMAN, _allegiance_incident_accident, &now));
	EXPECT(now == FALSE);
	/* fallen out, and still the ally it can make up with */
	EXPECT(enemies(PLAYER, HUMAN) && allies(PLAYER, HUMAN));
	EXPECT(handled == 1 && handled_broken && !handled_forever);
	EXPECT(handled_teams[0] == PLAYER && handled_teams[1] == HUMAN);
	EXPECT(game_team_ally_status_changed(HUMAN, PLAYER));
	game_allegiance_notify_change(HUMAN, PLAYER);
	EXPECT(!game_team_ally_status_changed(PLAYER, HUMAN));
	/* once broken, the AI is not told again */
	EXPECT(game_allegiance_incident(PLAYER, HUMAN, _allegiance_incident_accident, NULL));
	EXPECT(incidents(PLAYER, HUMAN) == 5 && handled == 1);
	/* one incident is forgiven every ten ticks, and the last of them mends it */
	for (tick = 1; tick < 50; tick++)
	{
		game_allegiance_update();
		EXPECT(incidents(PLAYER, HUMAN) == 5 - tick / 10 && enemies(PLAYER, HUMAN));
	}
	game_allegiance_update();
	EXPECT(incidents(PLAYER, HUMAN) == 0 && friends(PLAYER, HUMAN) && allies(PLAYER, HUMAN));
	EXPECT(handled == 2 && !handled_broken && !handled_forever);
	EXPECT(game_team_ally_status_changed(PLAYER, HUMAN));
	for (tick = 0; tick < 50; tick++)
		game_allegiance_update();
	EXPECT(incidents(PLAYER, HUMAN) == 0 && handled == 2);
	return 0;
}

static int test_provoke(void)
{
	boolean now = 9;
	int tick;

	game_allegiance_create(HUMAN, TRUE, PLAYER, FALSE, 1, 10, FALSE);
	/* nothing to forgive: no clock is started, which would run out with no incident to take away */
	game_allegiance_provoke(PLAYER, HUMAN);
	for (tick = 0; tick < 20; tick++)
		game_allegiance_update();
	EXPECT(incidents(PLAYER, HUMAN) == 0);
	EXPECT(game_allegiance_incident(PLAYER, HUMAN, _allegiance_incident_accident, &now) && now == TRUE);
	for (tick = 0; tick < 9; tick++)
		game_allegiance_update();
	game_allegiance_provoke(HUMAN, PLAYER); /* (the player is not one to mind) */
	game_allegiance_provoke(PLAYER, HUMAN);
	for (tick = 0; tick < 9; tick++)
		game_allegiance_update();
	EXPECT(enemies(PLAYER, HUMAN));
	game_allegiance_update();
	EXPECT(friends(PLAYER, HUMAN));
	/* with no decay, a betrayal is for good; with no threshold, it never breaks */
	game_allegiance_create(PLAYER, FALSE, HUMAN, TRUE, 3, NONE, FALSE);
	game_allegiance_create(PLAYER, FALSE, SENTINEL, TRUE, NONE, NONE, FALSE);
	EXPECT(game_allegiance_incident(PLAYER, HUMAN, _allegiance_incident_betrayal, NULL));
	game_allegiance_provoke(PLAYER, HUMAN);
	for (tick = 0; tick < 100; tick++)
	{
		game_allegiance_update();
		EXPECT(!game_allegiance_incident(PLAYER, SENTINEL, _allegiance_incident_betrayal, NULL));
	}
	EXPECT(enemies(PLAYER, HUMAN) && friends(PLAYER, SENTINEL));
	return 0;
}

/* a co-op client's teams are the host's, broken alliance and all */
static int test_client(void)
{
	unsigned long ally[GAME_ALLEGIANCE_BITVECTOR_LONGS], friendly[GAME_ALLEGIANCE_BITVECTOR_LONGS];
	int a, b;

	game_allegiance_create(PLAYER, FALSE, HUMAN, TRUE, 1, 10, FALSE);
	game_allegiance_create(8, FALSE, 9, FALSE, NONE, NONE, FALSE);
	game_allegiance_incident(PLAYER, HUMAN, _allegiance_incident_accident, NULL);
	game_allegiance_get_teams(ally, friendly);
	game_allegiance_initialize_for_new_map();
	EXPECT(strangers(PLAYER, HUMAN) && enemies(8, 9));
	game_allegiance_set_teams(ally, friendly);
	for (a = 0; a < NUMBER_OF_GAME_TEAMS; a++)
		for (b = 0; b < a; b++)
		{
			EXPECT(friends(a, b) == (a == 9 && b == 8));
			EXPECT(allies(a, b) == ((a == 9 && b == 8) || (a == HUMAN && b == PLAYER)));
		}
	return 0;
}

int main(int argument_count, char **arguments)
{
	struct { char const *name; int (*run)(void); } tests[] = {
		{ "new map", test_new_map }, { "pairs", test_pairs }, { "table", test_table },
		{ "betrayal", test_betrayal }, { "provoke", test_provoke }, { "client", test_client } };
	size_t i;

	for (i = 0; i < NUMBEROF(tests); i++)
		if (argument_count == 2 && !strcmp(arguments[1], tests[i].name))
		{
			game_allegiance_initialize();
			game_allegiance_initialize_for_new_map();
			if (tests[i].run())
				return 1;
			printf("ok\n");
			return 0;
		}
	return 2;
}
"""


def build(folder, before=None, after=None):
    """The probe in `folder`, with `before` in the game's file changed to `after`."""
    text = (ROOT / ALLEGIANCE).read_text(encoding="latin-1")
    if before:
        text = probe_source.mutated(text, before, after)
    macros = [probe_source.macro(CSERIES_HEADER, name) for name in (
        "FLAG", "TEST_FLAG", "SET_FLAG", "BIT_VECTOR_TEST_FLAG", "BIT_VECTOR_SET_FLAG", "NUMBEROF",
        "VALID_INDEX")]
    for name in HEADERS:
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text('#include "fake_engine.h"\n')
    (folder / "fake_engine.h").write_text(ENGINE.replace("ENGINE_MACROS", "\n".join(macros)))
    program = folder / "probe.c"
    program.write_text(text + MAIN, encoding="latin-1")
    # (FLAG(31) is the game's own 1<<31: bit 31, not a fault)
    return cc.build([program], output=folder / "probe", std="gnu11", sanitize=True,
                    options=["-fno-sanitize=shift"], includes=[folder, ROOT / "source"],
                    relaxed=["unused-function", "unused-variable", "unused-parameter"])


def run(probe, mode):
    result = subprocess.run([str(probe), mode], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    return result.returncode, result.stdout + result.stderr


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip("no C compiler")
    return build(tmp_path_factory.mktemp("allegiance"))


@pytest.mark.parametrize("mode", ["new map", "pairs", "table", "betrayal", "provoke", "client"])
def test_allegiance(probe, mode):
    assert run(probe, mode) == (0, "ok\n")


@pytest.mark.parametrize("mode, before, after", [
    ("table", "if (allegiance_count < 8)", "if (allegiance_count < 7)"),
    ("provoke", "if (allegiance->current_incidents > 0 &&", "if ("),
])
def test_a_fault_put_in_fails(tmp_path, mode, before, after):
    """The negative controls: a table one short, and a clock started with nothing to forgive (which halts the game)."""
    if not cc.available():
        pytest.skip("no C compiler")
    assert run(build(tmp_path, before, after), mode)[0] in (1, 3)
