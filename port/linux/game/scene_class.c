/*
SCENE_CLASS.C

Which scene class the frame about to be drawn is (port/linux/src/port_config.h:
CONFIG_SCENE_MENU, _CUTSCENE or _GAMEPLAY), for the settings a device profile
gives a class its own value ([scene.menu.display] in profiles/*.toml). The
menu and cutscenes are the sequences whose cost is known in advance, the
camera and the content being scripted, so a profile can budget them apart
from play.

- The menu is the main menu's own scenario. The pause menu and the menus
  over a level are whatever is behind them.
- A cutscene is a cinematic the scripts bracket (cinematic_start to
  cinematic_stop: cinematic_in_progress) or the letterbox being in
  (cinematic_show_letterbox, which our stereo path takes for the film:
  cinematic_screen.c), while the script also has the camera
  (halo_scripted_camera: the director's scripted camera, or the player's
  look taken away). Both together turn it on at once. It ends when that
  has not held for SCENE_CUTSCENE_HOLD_TICKS: a10 drops its letterbox for
  two ticks in the middle of a cutscene, and a class that flickered would
  resize the screen's targets twice. A cinematic in which the player looks
  around (a10's cryo pod, measured on an Apple TV HD: the script keeps the
  cinematic flag for the whole look test) is play: a profile's cutscene
  frame rate there would be felt in the stick.

Asked once a frame, before the frame's targets are chosen
(d3d8_device.c, screen_mode_choose), so a frame is one class throughout. A
change is logged with what the class brings, and the GPU backend is told the
class, the map and the class's frame rate ([scene.cutscene.display]
frame_rate = "30"), which it holds frames for and names in its frame log
(gpu_frame_context).
*/

#include "cseries.h"
#include "cutscene/cinematics.h"
#include "game/game.h"
#include "game/game_engine.h"
#include "game/players.h"
#include "input/input.h"
#include "interface/ui_widget.h"
#include "scenario/scenario.h"
#include "scenario/scenario_definitions.h"
#include "main/main.h"
#include "../src/gpu.h"
#include "../src/halo_host_flags.h"
#include "../src/halo_stereo.h"
#include "../src/port_config.h"
#include "../src/late_start_mode.h"
#include "bungie_net/network/transport.h"
#include "networking/network_client_manager.h"
#include "networking/network_game_globals.h"
#include "networking/network_game_manager.h"
#include "networking/network_server_manager.h"
#include "coop_enemies.h"
#include "workload_context.h"
#include "network_test_suite.h"

#include <stdlib.h>
#include <string.h>

/* port/linux/src/sdl_platform.c (the host's on iOS) */
void platform_log(const char *format, ...);
#ifdef HALO_ILP32
/* port/ios/host/host_perf_hooks.c, a guest import */
void host_dynamic_resolution_scene(int enabled, int floor_lines);
/* port/ios/host/host_frame_pacer.c, a guest import */
void host_frames_in_flight_scene(int at_30);
void host_late_start_scene(int mode, int rate);
/* port/ios/host/host_gpu_dispatch.c, a guest import */
void host_encode_thread_scene(int thread);
/* port/ios/host/host_benchmark.m: the decision the map actually uses, even when its context did not change. */
void host_benchmark_workload(int variable);
/* port/ios/host/host_stereo.m: the steady-cadence trigger (log only) evaluates a variable context, from each map */
void host_stereo_cadence_workload(int variable);
#endif

/* half a second of game time */
#define SCENE_CUTSCENE_HOLD_TICKS 15

/* the loaded level's map name as it was loaded ("levels\\a10\\a10"), "" before a map and in the main menu's.
A map still loading has a scenario before game_loaded_map_name has its name, so this asks for the name game_load was
given. Never main_get_map_name: that is the last solo map chosen on this device, which a network game's load of a
campaign level (co-op, network_test) does not set (tools/test_level_name_source.py) */
const char *halo_level_name(void)
{
	if (!global_scenario || global_scenario->type == _scenario_type_main_menu)
		return "";
	return game_options_map_name();
}

/* the map's name without its folders ("levels\\a10\\a10": "a10"), "" before a map */
static void scene_level(char *level, size_t size)
{
	const char *name = global_scenario && global_scenario->type == _scenario_type_main_menu ? "ui" : halo_level_name();
	const char *cursor;

	for (cursor = name; cursor && *cursor; cursor++)
	{
		if (*cursor == '\\' || *cursor == '/')
			name = cursor + 1;
	}
	snprintf(level, size, "%s", name ? name : "");
}

/* port/linux/game/menu_functions.c */
unsigned char pc_menu_split_players(void);

/* an internet play peer's stand-in address (p2p.c), as the network game keeps machine addresses
(network_distributed.c's distributed_address_text): 100.64.0.0/10 */
static int workload_tunneled(unsigned long address)
{
	return (address & 0xFFC00000UL) == 0x64400000UL;
}

/* whether a machine of this network game is reached through internet play's tunnel: online, not only on the LAN.
The host has every machine's address, a machine that joined the host's */
static int workload_online(short connection)
{
	if (connection == _game_connection_network_server)
	{
		long index;

		for (index = 0; index < HALO_PORT_MAXIMUM_NETWORK_MACHINES; index++)
			if (workload_tunneled(network_game_server_machine_address(index)))
				return 1;
		return 0;
	}
	if (connection == _game_connection_network_client && global_network_game_client_get())
	{
		struct transport_address address;

		memset(&address, 0, sizeof(address));
		network_game_client_get_remote_server_address(global_network_game_client_get(), &address);
		return workload_tunneled(address.address.long_words[0]);
	}
	return 0;
}

/* The map's workload context ([variable.display], workload_context.h), decided once as each map loads: from
game_load, once the scenario is read and before its loading screen draws, when the connection, the network game's
players, this device's players and the enemy multiplier are all known. A revert, a checkpoint or a cutscene is no
new map, so the context holds for the whole map. */
void halo_workload_decide(void)
{
	struct workload_inputs inputs;
	short connection = game_connection();
	struct network_game *game = network_game_get_game();
	long full_rate_players = config_integer("network.full_rate_players");
	int hold_30, variable;
	char reasons[160];

	memset(&inputs, 0, sizeof(inputs));
	inputs.main_menu = !global_scenario_is_level();
	inputs.multiplayer_map = global_scenario && global_scenario->type == _scenario_type_multiplayer;
	inputs.networked = connection == _game_connection_network_server || connection == _game_connection_network_client;
	inputs.online = workload_online(connection);
	inputs.network_players = inputs.networked ? coop_enemies_game_players() : 0;
	/* (a synthetic benchmark game advertises every slot; its case's player count is the game's size) */
	inputs.game_maximum_players = network_test_suite_network_players() > 0 ? network_test_suite_network_players() :
		inputs.networked && game ? game->maximum_players : 0;
	inputs.local_players = pc_menu_split_players() ? 2 : 1;
	inputs.enemy_multiplier = coop_enemies_solo_multiplier();
	/* (a co-op host's own choice; a machine that joined is not told the host's, so it counts them as the default's,
	which adds enemies for each player past the first; a host's mode adds none while it is the only player) */
	inputs.coop_extra_enemies = workload_coop_extra_enemies(connection == _game_connection_network_client,
		config_string("network.coop_enemies_mode"), inputs.network_players);
	/* The compositor owns visionOS pacing, including when its profile sets this threshold. */
	inputs.compositor_paced = halo_host_visionos();
	variable = workload_variable(&inputs, reasons, sizeof(reasons));
	hold_30 = workload_hold_30(&inputs, full_rate_players);
	if (hold_30)
		snprintf(reasons, sizeof(reasons), "multiplayer map; %d players, %d on this device; above %ld at full rate: 30 fps",
			workload_game_players(&inputs), inputs.local_players, full_rate_players);
	config_workload_set_limited(variable, hold_30, reasons);
#ifdef HALO_ILP32
	host_benchmark_workload(config_workload_variable());
	host_stereo_cadence_workload(config_workload_variable());
#endif
}

/* the class's frame rate from the device's profile, 0 for none: only a
scene class's value counts here, since the setting's own is the Mac app's
cap (d3d8_device.c, frame_rate_flags) */
static unsigned scene_frame_rate(int scene)
{
	char text[16], *end;
	long rate;

	if (!config_scene_string("display.frame_rate", scene, text, sizeof(text)))
		return 0;
	rate = strtol(text, &end, 10);
	return *text && !*end && rate >= 30 && rate <= 1000 ? (unsigned)rate : 0;
}

int halo_scene_class(void)
{
	static int scene_class = CONFIG_SCENE_GAMEPLAY;
	static long cutscene_last_tick = -1;
	static char told_level[32] = "\1";
	static int told_class = -1;
	static unsigned told_rate;
	char level[32];
	unsigned rate;
	int now = CONFIG_SCENE_GAMEPLAY;

	if (!global_scenario)
	{
		/* (before the first map: the loading screen ahead of the menu) */
		now = CONFIG_SCENE_MENU;
	}
	else if (global_scenario->type == _scenario_type_main_menu)
	{
		now = CONFIG_SCENE_MENU;
		cutscene_last_tick = -1;
		/* (back from a game: the menu is no game's workload) */
		if (config_workload_variable())
		{
			config_workload_set(0, "main menu");
#ifdef HALO_ILP32
			host_benchmark_workload(config_workload_variable());
			host_stereo_cadence_workload(config_workload_variable());
#endif
		}
	}
	else if (!game_time_initialized())
	{
		/* a frame presented while one level is being replaced by the next (game_precache_new_map presents with the
		old game's time already disposed of): the class stays what it was. game_time_get asserts here, which ended
		the game at a level change */
		return scene_class;
	}
	else
	{
		long tick = game_time_get();

		/* debug.test_win_level: the level is won after that many seconds of its game time, once, as when the
		player reaches its end, so a run nobody plays goes through the change to the next level
		(game_precache_new_map presents frames between the two) */
		{
			static double win_after = -1.0;
			static int won;

			if (win_after < 0.0)
				win_after = config_real("debug.test_win_level");
			if (win_after > 0.0 && !won && tick >= (long)(win_after * 30.0))
			{
				won = 1;
				platform_log("debug.test_win_level: winning the level at tick %ld", tick);
				main_won_map();
			}
		}

		if (cinematic_globals && (cinematic_globals->in_progress || cinematic_globals->show_letterbox) &&
			halo_scripted_camera())
			cutscene_last_tick = tick;
		/* (a tick before the last cutscene's: a new game or a reverted one) */
		if (cutscene_last_tick >= 0 && tick >= cutscene_last_tick && tick - cutscene_last_tick <= SCENE_CUTSCENE_HOLD_TICKS)
			now = CONFIG_SCENE_CUTSCENE;
		else
			cutscene_last_tick = -1;
	}
	if (now != scene_class)
	{
		char changes[512];

		scene_class = now;
		if (config_scene_describe(now, changes, sizeof(changes)))
			platform_log("scene: %s (%s)", config_scene_name(now), changes);
		else
			platform_log("scene: %s", config_scene_name(now));
	}
	scene_level(level, sizeof(level));
	rate = scene_frame_rate(scene_class);
	if (scene_class != told_class || rate != told_rate || strcmp(level, told_level))
	{
		told_class = scene_class;
		told_rate = rate;
		snprintf(told_level, sizeof(told_level), "%s", level);
		_Static_assert(CONFIG_SCENE_MENU == GPU_SCENE_CLASS_MENU, "gpu.h names the menu's scene class");
		gpu_frame_context((uint32_t)scene_class, rate, level);
	}
#ifdef HALO_ILP32
	{
		/* dynamic resolution's switch and floor in the workload context and class now (host_perf_hooks.c) */
		static int told_drs_class = -1;
		static unsigned long told_drs_changes;
		unsigned long changes = config_changes();

		if (scene_class != told_drs_class || changes != told_drs_changes)
		{
			told_drs_class = scene_class;
			told_drs_changes = changes;
			host_dynamic_resolution_scene(config_scene_boolean("display.dynamic_resolution", scene_class),
				(int)config_scene_integer("display.dynamic_resolution_floor", scene_class));
			/* (display.frames_in_flight_at_30 may differ by workload context, which the host's own config reads do not
			see: the pacer takes the value in force from here) */
			{
				char limit[8];

				config_scene_string("display.frames_in_flight_at_30", scene_class, limit, sizeof(limit));
				host_frames_in_flight_scene(!strcmp(limit, "1") ? 1 : !strcmp(limit, "2") ? 2 : 0);
			}
			/* (display.late_start and its rate likewise: a profile may turn the late start on for one workload
			context, or only for the frame rates of some scene classes) */
			{
				char start[16];

				config_scene_string("display.late_start", scene_class, start, sizeof(start));
				host_late_start_scene(frame_pacer_late_start_mode(start),
					(int)config_scene_integer("display.late_start_rate", scene_class));
			}
			/* (display.encode_thread likewise: a profile sets it for the variable workload alone; the host switches the
			thread at the next frame start) */
			{
				char thread[8];

				config_scene_string("display.encode_thread", scene_class, thread, sizeof(thread));
				host_encode_thread_scene(!strcmp(thread, "thread"));
			}
		}
	}
#endif
	return scene_class;
}

/* port: whose Start the host presses: the first controller port with a local player on it, the test the game
makes of every port before it takes Start as PAUSE (ui_check_for_pause_game), so the press is one the pause menu
answers to. NONE when no port passes (nobody could open the pause menu, or close it). */
short halo_external_pause_port(void)
{
    short port;

    /* (the game reads the controllers once while it starts, before its clock exists, which game_in_progress asserts) */
    if (!game_time_initialized() || !game_in_progress())
        return NONE;
    for (port = 0; port < MAXIMUM_NUMBER_OF_LOCAL_PLAYERS; port++)
    {
        if (input_has_gamepad(port) && local_player_exists(port))
            return port;
    }
    return NONE;
}

/* port: the host presses Start only while the player is playing (an unplugged display, the app losing its place).
What that press would do, in host_auto_pause.h's terms: 0 nothing the host wants (a menu, loading, a cutscene, a game
already paused, the ticks in which the game ignores Start, no player whose Start it could be, a multiplayer game that is over,
whose scores take Start as PICK GAME: game_engine_allow_pause is the game's own test before it opens the pause
menu), 1 open the pause menu over a game that goes on (a network session, where no player can stop the
game), 2 open it and stop the game. */
int halo_external_pause_allowed(void)
{
    if (!game_time_initialized() || !game_in_progress() || game_time_get_paused() || ui_widgets_active() ||
        ui_widget_port_pause_disabled() || halo_scene_class() != CONFIG_SCENE_GAMEPLAY ||
        !game_engine_allow_pause() || halo_external_pause_port() == NONE)
        return 0;
    return game_connection() == _game_connection_local ? 2 : 1;
}
