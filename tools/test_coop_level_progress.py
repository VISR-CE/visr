"""Which level and difficulty a finished game leaves in a player's profile.

Bug class: the last solo map chosen on this device taken for the level that is loaded. A network co-op game loads its
levels without choosing a solo map, so the host's profile was given the last solo level instead of the one finished,
and a finished custom campaign map gave it a campaign level nobody had played.

A custom campaign's own script names its next mission (map_name): it is a win whose next level is that map, and a
name that is no custom campaign map leaves the game as it was.

The real lobby choice, network and solo loads, win and profile write run here against a fake disk of profiles."""
from contextlib import nullcontext
import subprocess

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import source as probe_source
from test_profile_game_hooks import compile_probe

MAIN = "source/main/main.c"
GAME = "source/game/game.c"
PROFILE = "source/saved games/player_profile.c"
SERVER = "source/networking/network_server_manager.c"

PRELUDE = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <wchar.h>
typedef int boolean;
typedef unsigned char byte;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define FLAG(bit) (1 << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define NUMBEROF(array) ((long)(sizeof(array) / sizeof((array)[0])))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define match_assert(file, line, condition) assert(condition)
#define network_event(text) ((void)0)
#define csstrncpy strncpy
#define csstrlen strlen
#define csmemcpy memcpy
#define csmemset memset
#define ustrncpy wcsncpy
#define NUMBER_OF_SINGLE_PLAYER_LEVELS 10
#define NUMBER_OF_GAME_DIFFICULTY_LEVELS 4
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
#define MAXIMUM_NETWORK_PLAYER_COUNT 16
#define NETWORK_GAME_PLAYER_SLOTS 4
#define _game_difficulty_level_easy 0
#define _game_difficulty_level_normal 1
#define CONFIG_PROFILE_LEVEL_LOAD 0
enum { _game_connection_local, _game_connection_network_client, _game_connection_network_server,
       _game_connection_film_playback };
enum { _network_game_server_state_pregame };

struct game_variant { wchar_t human_readable_game_description[24]; int game_engine_index; };
struct game_variant_options { short friendly_fire; };
struct network_player { int valid; char player_list_index; };
struct network_game {
    struct { char name[128]; long version; } map;
    struct game_variant variant; struct game_variant_options variant_options;
    short difficulty; byte maximum_players, maximum_teams; unsigned long random_seed;
    struct network_player players[NETWORK_GAME_PLAYER_SLOTS];
    struct { boolean game_objects_loaded; } local_data;
};
struct network_game_server { short state; struct network_game game; };
struct player_profile { byte single_player_map_flags[NUMBER_OF_SINGLE_PLAYER_LEVELS]; short last_single_player_map_played; };

static struct {
    boolean want_to_be_at_main_menu, won_map, saving_map, allow_persistent_storage, defer_map_change;
    short connection; char soloplayer_map_name[256], multiplayer_map_name[256];
} main_globals;
static short global_difficulty_level = 1, player_spawn_count = 1;
static struct network_game_server server_storage, *server_now;
static char network_game_server_cooperative_next_map[128];
static struct player_profile disk[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS], records[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS];
static boolean active, credits, players_run = TRUE;
static boolean next_level_is_the_apps, level_is_the_apps;
#define csstrcmp strcmp
static boolean main_level_is_the_apps(void);
void main_next_level_is_the_apps(void);
/* fake: a replay or a scripted run turns `players_run` off; the level's own half is the real one */
static boolean saved_game_run_is_the_players(void) { return players_run && !main_level_is_the_apps(); }

static short game_connection(void) { return main_globals.connection; }
static boolean game_in_editor(void) { return FALSE; }
static boolean game_in_progress(void) { return active; }
static struct network_game_server *global_network_game_server_get(void) { return server_now; }
static unsigned long network_game_get_random_seed(void) { return 1; }
static boolean network_player_is_valid(struct network_player *player) { return player->valid; }
static boolean network_game_spawn_player(struct network_player *player) { return player->valid; }
static boolean custom_edition_maps_level_campaign(char const *name) { return name != NULL; }
static void network_game_server_change_map_name(struct network_game_server *server, char const *name)
{ strcpy(server->game.map.name, name); }
static void network_game_server_change_game_variant(struct network_game_server *server, struct game_variant *variant)
{ server->game.variant = *variant; }
static boolean network_game_server_send_game_data_pregame(struct network_game_server *server) { return server != NULL; }
static void network_game_server_variant_options(struct game_variant *variant, struct game_variant_options *options)
{ (void)variant; memset(options, 0, sizeof(*options)); }
static void map_share_level_name_choose(char *name, long size) { (void)name; (void)size; }
static long cache_files_map_version(char const *name) { (void)name; return 0; }
static void cache_files_give_time_to_precache(char const *name) { (void)name; }
static void network_game_server_switch_to_postgame(struct network_game_server *server) { (void)server; }
static void network_game_server_reset_to_pregame(struct network_game_server *server);
static void network_game_server_port_set_cooperative(struct network_game_server *server, short difficulty);

static boolean game_map_loaded(void);
static void game_unload(void);

/* loading: only the names, the difficulty and what is loaded matter */
static boolean scenario_load(char const *name) { return name[0] != 0; }
static void random_seed_debug_log(boolean on) { (void)on; }
void config_profile_game_safe_point(int point);
static void halo_workload_decide(void) {}
static void halo_loading_screen_begin_network(char const *name) { (void)name; }
static void halo_loading_screen_finish(void) {}
static void halo_loading_screen_cancel(void) {}
static boolean game_precache_new_map(char const *name, boolean blocking) { (void)name; (void)blocking; return TRUE; }
static void main_menu_unload(void) {}
static void game_dispose_from_old_map(void) { active = FALSE; }
static void game_initialize_for_new_map(void) { active = TRUE; }
static void game_set_game_variant(struct game_variant *variant) { (void)variant; }
static void game_set_game_variant_options(struct game_variant_options *options) { (void)options; }
static void halo_shader_list_warm(char const *name) { (void)name; }
static void main_network_view_wait_arm(void) {}

static long player_ui_get_active_player_profile_index(short player) { return player; }
static void player_ui_get_active_player_profile(short player, struct player_profile *profile) { *profile = records[player]; }
static void player_ui_update_active_player_profile_record(short player, long index, struct player_profile *profile)
{ (void)index; records[player] = *profile; }
static void player_profile_write(long index, struct player_profile *profile, void *input) { (void)input; disk[index] = *profile; }
static void player_profile_save(long index, struct player_profile *profile) { disk[index] = *profile; }
static void main_disallow_persistent_storage(void) { main_globals.allow_persistent_storage = FALSE; }
static void main_goto_main_menu(void) {}
void benchmark_scenario_load(const char *map, const char *difficulty);
static void main_roll_credits(void) { credits = TRUE; }
/* the custom maps on this device: campaign maps but for one, and one without its resource maps */
enum { _scenario_type_solo = 0, _scenario_type_multiplayer };
enum { _error_silent = 2 };
struct scenario { short type; };
static struct scenario scenario_now;
static struct scenario *global_scenario_get(void) { return &scenario_now; }
static short cache_looks, refusals_logged;
static boolean custom_edition_cache_present(char const *name, long version, char *message, long size)
{
    static char const *const names[] = {"custom_maps\\one", "custom_maps\\two", "custom_maps\\a30", "custom_maps\\arena"};
    unsigned long index;

    assert(version == 0); cache_looks++;
    for (index = 0; index < sizeof(names) / sizeof(*names); index++) if (!strcasecmp(name, names[index])) return TRUE;
    snprintf(message, (size_t)size, "missing");
    return FALSE;
}
static boolean custom_edition_cache_campaign(char const *name) { return strcasecmp(name, "custom_maps\\arena") != 0; }
static void error(int priority, char const *format, ...) { assert(priority == _error_silent && format); refusals_logged++; }
#define csstrcpy strcpy
#define csstrcat strcat
#define csstrncmp strncmp
#define _strnicmp strncasecmp
static void strlwr(char *text) { for (; *text; text++) if (*text >= 'A' && *text <= 'Z') *text += 'a' - 'A'; }
'''

SCENES = r'''
static struct game_runtime_globals_prefix loaded;
static boolean game_map_loaded(void) { return game_globals->map_loaded; }
static void game_unload(void) { game_globals->map_loaded = FALSE; }
/* co-op is a network game on a loaded campaign scenario (the tests load nothing else in a network game) */
static boolean network_coop_active(void)
{ return main_globals.connection != _game_connection_local && game_globals->map_loaded; }
static void network_game_server_reset_to_pregame(struct network_game_server *server)
{
    /* the next round's playlist names a multiplayer map first (network_game_server_setup_game_from_playlist) */
    strcpy(server->game.map.name, "levels\\test\\chillout\\chillout");
    network_game_server_cooperative_round(server);
}

/* one step of the main loop: a map script's map_name, a win acted on, and a new solo map loaded as
main_change_map_name loads it */
static void new_map(void)
{
    main_globals.won_map = FALSE; scenario_now.type = _scenario_type_solo;
}
static void script_map_name(char const *name) { main_won_map_to_level(name); }
static void step(void) { if (main_globals.won_map) main_won_map_private(); }
static void win(void) { main_globals.won_map = TRUE; main_won_map_private(); }
static void load_solo(void)
{
    struct game_options options;
    short player;

    game_options_new(&options);
    strcpy(options.map_name, main_globals.soloplayer_map_name);
    options.difficulty = global_difficulty_level;
    main_new_map_ownership(&options);
    game_dispose_from_old_map(); game_unload();
    assert(game_load(&options)); game_initialize_for_new_map();
    main_globals.defer_map_change = FALSE; new_map();
    for (player = 0; player < player_spawn_count; player++) player_profile_save_last_level_played(player);
}
static void expect_untouched(char const *when)
{
    static unsigned char const none[10];
    if (disk[0].last_single_player_map_played == 1 && !memcmp(disk[0].single_player_map_flags, none, 10)) return;
    fprintf(stderr, "profile written: %s\n", when); exit(3);
}
static void play_solo(char const *name, short difficulty, short players)
{
    main_globals.connection = _game_connection_local; server_now = NULL;
    player_spawn_count = players; main_set_difficulty(difficulty); main_set_map_name(name); load_solo();
}
static void open_lobby(short connection)
{
    /* the multiplayer menu: one player, a fresh server, the menu's map in place of the last game's */
    player_spawn_count = 1; active = FALSE; game_unload();
    main_globals.connection = connection;
    memset(&server_storage, 0, sizeof(server_storage)); server_now = &server_storage;
    server_now->game.players[0].valid = server_now->game.players[1].valid = TRUE;
}
static void start_round(void)
{ active = FALSE; assert(network_game_create_game_objects(&server_now->game)); new_map(); }

/* the profile's flags as text, a digit (its difficulty flags in hexadecimal) for each level */
static void expect(short player, char const *flags)
{
    char actual[NUMBER_OF_SINGLE_PLAYER_LEVELS + 1] = "";
    int level;

    for (level = 0; level < NUMBER_OF_SINGLE_PLAYER_LEVELS; level++)
        snprintf(actual + level, 2, "%x", disk[player].single_player_map_flags[level]);
    if (strcmp(actual, flags)) { fprintf(stderr, "profile %d has %s, not %s\n", player, actual, flags); _Exit(1); }
    assert(!memcmp(&disk[player], &records[player], sizeof(disk[player])));
}

int main(int argc, char **argv)
{
    char const *name = argv[1];
    int level, difficulty;

    (void)argc;
    game_globals = &loaded;
    strcpy(main_globals.soloplayer_map_name, "levels\\b30\\b30"); /* main_loop's */
    if (!strcmp(name, "campaign")) {
        /* a co-op campaign from the first level: each level in turn, and the last one's next is the first */
        open_lobby(_game_connection_network_server);
        assert(ui_widget_port_cooperative_level_choose(scenario_paths[0], 2));
        start_round(); win(); expect(0, "4000000000");
        assert(!strcmp(server_now->game.map.name, scenario_paths[1]));
        start_round(); win(); expect(0, "4400000000");
        for (level = 2; level < 10; level++) { start_round(); win(); }
        expect(0, "4444444444");
        assert(!strcmp(server_now->game.map.name, scenario_paths[0]));
        assert(!strcmp(main_globals.soloplayer_map_name, "levels\\b30\\b30"));
        /* a machine's other split screen player gets nothing in a network game */
        expect(1, "0000000000");
    } else if (!strcmp(name, "any-order")) {
        /* every level from the lobby at every difficulty, last to first, after a solo level: only what was won */
        play_solo(scenario_paths[6], 0, 1);
        open_lobby(_game_connection_network_server);
        for (difficulty = 3; difficulty >= 0; difficulty--)
            for (level = 9; level >= 0; level--) {
                assert(ui_widget_port_cooperative_level_choose(scenario_paths[level], difficulty));
                start_round();
                if ((level + difficulty) % 3) win();
            }
        expect(0, "6bd6bd6bd6");
    } else if (!strcmp(name, "quit")) {
        /* a level left before its end is not recorded, nor the one the lobby had next */
        open_lobby(_game_connection_network_server);
        assert(ui_widget_port_cooperative_level_choose(scenario_paths[2], 1));
        start_round(); win(); expect(0, "0020000000");
        start_round();
        open_lobby(_game_connection_network_server); expect(0, "0020000000");
    } else if (!strcmp(name, "custom")) {
        /* a custom campaign map records nothing, whatever its name, and the round repeats it */
        open_lobby(_game_connection_network_server);
        assert(ui_widget_port_cooperative_level_choose("custom_maps\\a30", 3));
        start_round(); win(); expect(0, "0000000000");
        assert(!strcmp(server_now->game.map.name, "custom_maps\\a30"));
        play_solo("custom_maps\\a30", 3, 1); win(); expect(0, "0000000000"); assert(credits);
    } else if (!strcmp(name, "solo")) {
        /* solo: the level finished, then the next one, before and after a co-op game */
        play_solo(scenario_paths[1], 3, 1);
        assert(disk[0].last_single_player_map_played == 1);
        win(); expect(0, "0800000000"); assert(!strcmp(main_globals.soloplayer_map_name, scenario_paths[2]));
        load_solo(); win(); expect(0, "0880000000");
        open_lobby(_game_connection_network_server);
        assert(ui_widget_port_cooperative_level_choose(scenario_paths[5], 0));
        start_round(); win(); expect(0, "0880010000");
        assert(disk[0].last_single_player_map_played == 2);
        play_solo(scenario_paths[9], 1, 1); win(); expect(0, "0880010002"); assert(credits);
    } else if (!strcmp(name, "won-twice")) {
        /* a second win before the next level has loaded: the solo name is the next level's by then */
        play_solo(scenario_paths[0], 1, 1); win(); win(); expect(0, "2000000000");
        assert(!strcmp(main_globals.soloplayer_map_name, scenario_paths[1]));
    } else if (!strcmp(name, "split-screen")) {
        play_solo(scenario_paths[4], 2, 2); win(); expect(0, "0000400000"); expect(1, "0000400000"); expect(2, "0000000000");
    } else if (!strcmp(name, "script-chain")) {
        /* a custom campaign's script names the next mission: the players and the difficulty go with it, no profile
        records a stock level, and game_won in the same tick, before or after, is the same win */
        play_solo("custom_maps\\one", 3, 2);
        script_map_name("two"); main_won_map(); step();
        assert(main_globals.defer_map_change && !main_globals.want_to_be_at_main_menu && !credits);
        assert(!main_globals.allow_persistent_storage && player_spawn_count == 2 && global_difficulty_level == 3);
        assert(!strcmp(main_globals.soloplayer_map_name, "custom_maps\\two"));
        load_solo(); main_won_map(); script_map_name("levels\\one"); step();
        assert(!strcmp(main_globals.soloplayer_map_name, "custom_maps\\one") && !credits);
        /* a stock level's name is a custom map's here, and the first of two names counts */
        load_solo(); script_map_name("data/levels/A30/a30"); script_map_name("two"); step();
        assert(!strcmp(main_globals.soloplayer_map_name, "custom_maps\\a30"));
        expect(0, "0000000000"); expect(1, "0000000000");
        /* the name is not kept for a later win */
        load_solo(); main_won_map(); step(); assert(credits && !refusals_logged);
    } else if (!strcmp(name, "script-chain-coop")) {
        char other[16];

        open_lobby(_game_connection_network_server);
        assert(ui_widget_port_cooperative_level_choose("custom_maps\\one", 3));
        start_round(); script_map_name("two"); step();
        assert(!strcmp(server_now->game.map.name, "custom_maps\\two") && !main_globals.defer_map_change);
        start_round(); script_map_name("one"); step();
        assert(!strcmp(server_now->game.map.name, "custom_maps\\one"));
        start_round(); script_map_name("absent"); step(); /* (nothing won: the round goes on) */
        assert(active && !strcmp(server_now->game.map.name, "custom_maps\\one"));
        /* what one round's script asked for in vain is not held against the next round's */
        for (level = 0; level < 1000; level++) { snprintf(other, sizeof(other), "absent%d", level); script_map_name(other); }
        assert(refusals_logged == 16);
        start_round(); script_map_name("absent999"); assert(refusals_logged == 17);
        script_map_name("two"); step();
        assert(!strcmp(server_now->game.map.name, "custom_maps\\two"));
        expect(0, "0000000000");
        /* a client, or a versus game's host, is not the one to change the level */
        main_globals.connection = _game_connection_network_client;
        script_map_name("two"); assert(!main_globals.won_map);
    } else if (!strcmp(name, "script-refused")) {
        static char const *const bad[] = {
            "", ".", "..", "..\\", "maps/", ".hidden", "absent", "arena", "o:ne", "one\n", "*", "one?", "\177", "\"one\""};
        char long_name[400];
        unsigned long index;

        for (index = 0; index < sizeof(bad) / sizeof(*bad); index++) {
            play_solo("custom_maps\\one", 1, 1); script_map_name(bad[index]);
            assert(!main_globals.won_map && refusals_logged == (short)index + 1);
        }
        memset(long_name, 'x', sizeof(long_name)); long_name[sizeof(long_name) - 1] = 0; cache_looks = 0;
        play_solo("custom_maps\\one", 1, 1);
        script_map_name(long_name); script_map_name(long_name);
        long_name[128 - sizeof("custom_maps\\") + 1] = 0;
        script_map_name(long_name);
        assert(!cache_looks && !main_globals.won_map);
        long_name[128 - sizeof("custom_maps\\")] = 0;
        script_map_name(long_name); assert(cache_looks == 1);
        /* a stock level's script, and a custom multiplayer map's */
        play_solo(scenario_paths[2], 1, 1); script_map_name("two"); assert(!main_globals.won_map);
        play_solo("custom_maps\\arena", 1, 1); scenario_now.type = _scenario_type_multiplayer;
        script_map_name("two"); assert(!main_globals.won_map);
    } else if (!strcmp(name, "script-no-string")) {
        /* no name at all: refused as an empty one is, after another refusal too */
        play_solo("custom_maps\\one", 1, 1); script_map_name(NULL);
        assert(!main_globals.won_map && refusals_logged == 1); script_map_name(NULL); assert(refusals_logged == 1);
        script_map_name("absent"); script_map_name(NULL); assert(!main_globals.won_map && refusals_logged == 3);
    } else if (!strcmp(name, "script-loops")) {
        /* a script that asks every tick: one look and one line for a wrong name, and an end to many wrong names */
        char other[16];

        play_solo("custom_maps\\one", 1, 1);
        for (level = 0; level < 1000; level++) script_map_name("absent");
        assert(cache_looks == 1 && refusals_logged == 1);
        for (level = 0; level < 1000; level++) { snprintf(other, sizeof(other), "absent%d", level); script_map_name(other); }
        assert(cache_looks == 16 && refusals_logged == 16);
        play_solo("custom_maps\\one", 1, 1); cache_looks = 0;
        for (level = 0; level < 1000; level++) script_map_name("one");
        assert(cache_looks == 1); step();
        assert(!strcmp(main_globals.soloplayer_map_name, "custom_maps\\one") && main_globals.defer_map_change);
    } else if (!strcmp(name, "keeps-progress")) {
        memset(&disk[0].single_player_map_flags, 1, 10); records[0] = disk[0];
        open_lobby(_game_connection_network_server);
        assert(ui_widget_port_cooperative_level_choose(scenario_paths[7], 3));
        start_round(); win(); expect(0, "1111111911");
    } else if (!strcmp(name, "apps-level")) {
        /* a level the app starts by itself (the map-picture tour, an in-app benchmark) leaves the profile as it was,
           and so does the level after it; the same level chosen by the player counts again */
        play_solo(scenario_paths[1], 3, 1); assert(disk[0].last_single_player_map_played == 1);
        benchmark_scenario_load(scenario_paths[4], "normal");
        /* asked for, not loaded: the player's level is still the player's */
        assert(!main_level_is_the_apps());
        load_solo(); assert(main_level_is_the_apps()); expect_untouched("the app's level loaded");
        win(); expect_untouched("the app's level won");
        load_solo(); assert(main_level_is_the_apps()); expect_untouched("the level after it loaded");
        /* back at the main menu, which loads under its own name, then a co-op game */
        { struct game_options menu; game_options_new(&menu); strcpy(menu.map_name, "levels\\ui\\ui");
          main_new_map_ownership(&menu); assert(!main_level_is_the_apps()); }
        benchmark_scenario_load(scenario_paths[4], "normal"); load_solo(); assert(main_level_is_the_apps());
        play_solo(scenario_paths[4], 3, 1); assert(!main_level_is_the_apps());
        assert(disk[0].last_single_player_map_played == 4); win(); expect(0, "0000800000");
        benchmark_scenario_load(scenario_paths[6], "normal");
        open_lobby(_game_connection_network_server);
        { struct game_options coop; game_options_new(&coop); strcpy(coop.map_name, scenario_paths[6]);
          main_new_map_ownership(&coop); assert(!main_level_is_the_apps()); }
    } else if (!strcmp(name, "not-the-players-run")) {
        /* a replay or a scripted run plays a level the usual way */
        play_solo(scenario_paths[1], 3, 1); players_run = FALSE;
        play_solo(scenario_paths[4], 3, 1); expect_untouched("the replay's level loaded");
        win(); expect_untouched("the replay's level won");
    } else return 2;
    return 0;
}
'''

# the faults that fail each
CASES = {**{case: {"last-solo-map"} for case in ("campaign", "any-order", "quit", "custom", "solo", "won-twice",
                                                 "keeps-progress")},
         "split-screen": set(), "apps-level": set(), "not-the-players-run": set(), "script-refused": set(),
         "script-no-string": {"no-string-unchecked"},
         "script-chain": {"script-unheard"}, "script-loops": {"script-unheard"},
         "script-chain-coop": {"script-unheard", "last-solo-map"}}

FAULTS = {
    "fixed": (None, ""),
    "last-solo-map": (("return main_get_solo_level_from_name(game_loaded_map_name());",
                       "return main_get_solo_level_from_name(main_globals.soloplayer_map_name);"), "profile 0 has"),
    # a win as it was before a script could name the next mission
    "script-unheard": (("csstrcpy(next_mission, main_next_mission.level_name);", "next_mission[0] = 0;"), ""),
    "no-string-unchecked": (("\tif (!map_name)\n\t\tmap_name = \"\";\n", ""), "")}


def program():
    parts = [PRELUDE,
             probe_source.structure(GAME, "game_options"),
             probe_source.structure(GAME, "game_runtime_globals_prefix"),
             "static struct game_runtime_globals_prefix *game_globals;", "void main_next_mission_forget(void);",
             "static char const *" + probe_source.block(MAIN, "scenario_paths[10] =") + ";",
             '#define CUSTOM_EDITION_LEVEL_NAME_PREFIX "custom_maps\\\\"']
    parts += [probe_source.function(path, name) for path, name in (
        ("port/linux/game/custom_edition_cache.c", "custom_edition_level_name"),
        (GAME, "game_options_new"), (GAME, "game_options_verify"), (GAME, "game_difficulty_level_get"),
        (GAME, "game_loaded_map_name"), (GAME, "game_load"),
        (MAIN, "main_new_map_ownership"), (MAIN, "main_next_level_is_the_apps"), (MAIN, "main_level_is_the_apps"),
        (MAIN, "main_set_difficulty"), (MAIN, "main_set_map_name"), (MAIN, "main_set_multiplayer_map_name"),
        (MAIN, "main_get_solo_level_from_name"), (MAIN, "main_get_current_solo_level"), (MAIN, "main_get_solo_level_name"),
        ("port/linux/game/benchmark_scenario.c", "benchmark_scenario_load"),
        ("source/interface/ui_widget.c", "ui_set_next_level"),
        (PROFILE, "player_profile_save_last_level_played"), (PROFILE, "player_profile_save_level_completed"),
        ("source/networking/network_game_manager.c", "network_game_create_game_objects"),
        ("source/interface/ui_widget_event_handler_functions.c", "ui_widget_port_cooperative_level_choose"),
        (SERVER, "network_game_server_port_set_cooperative"),
        (SERVER, "network_game_server_port_cooperative_won"), (SERVER, "network_game_server_cooperative_round"))]
    scenes, driver = SCENES.split("\n/* one step of the main loop", 1)
    parts += [probe_source.enumeration(MAIN, "NEXT_MISSION_NAME_SIZE"),
              probe_source.block(MAIN, "static struct\n{\n\tchar level_name[NEXT_MISSION_NAME_SIZE];") + " main_next_mission;",
              probe_source.function(MAIN, "main_next_mission_forget")]
    return "\n".join([*parts, scenes, *(probe_source.function(MAIN, name) for name in (
                          "main_won_map", "main_next_mission_resolve", "main_won_map_to_level", "main_won_map_private")),
                      "/* one step of the main loop" + driver])


@pytest.fixture(scope="module", params=FAULTS)
def probe(request, tmp_path_factory):
    fault, _ = FAULTS[request.param]
    with probe_source.mutating(MAIN, *fault) if fault else nullcontext():
        return request.param, compile_probe(tmp_path_factory.mktemp("progress"), program())


@pytest.mark.parametrize("case", CASES)
def test_level_a_finished_game_leaves(probe, case):
    fault, binary = probe
    result = subprocess.run([str(binary), case], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    if fault in CASES[case]:
        assert result.returncode and FAULTS[fault][1] in result.stderr, result.stderr
    else:
        assert result.returncode == 0, result.stderr


LEFT_ALONE = {
    "app-level-not-marked": ("apps-level", "port/linux/game/benchmark_scenario.c", "\tmain_next_level_is_the_apps();\n", ""),
    "next-level-not-marked": ("apps-level", MAIN, "\tif (level_is_the_apps)\n", "\tif (FALSE)\n"),
    "completion-written": ("not-the-players-run", PROFILE, "level == NONE || !saved_game_run_is_the_players()", "level == NONE"),
    "last-level-written": ("not-the-players-run", PROFILE, "level != NONE && saved_game_run_is_the_players()", "level != NONE"),
}


@pytest.mark.parametrize("fault", LEFT_ALONE)
def test_a_level_the_player_did_not_start_writes_nothing(fault, tmp_path):
    """The cases above hold only while each piece of the guard is there."""
    case, path, before, after = LEFT_ALONE[fault]
    with probe_source.mutating(path, before, after):
        binary = compile_probe(tmp_path, program())
    result = subprocess.run([str(binary), case], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode != 0, "the fault went unseen"


def test_a_map_load_asks_whose_level_it_is():
    """The two things only `main_new_map` can do: settle the level's owner, and load the player's saved game."""
    body = probe_source.function(MAIN, "main_new_map")
    assert probe_source.calls_in_order(
        body, "main_new_map_ownership(options)",
        "if (main_globals.allow_persistent_storage && saved_game_run_is_the_players())",
        "game_state_try_and_load_from_persistent_storage()")
