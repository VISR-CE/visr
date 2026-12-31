"""Catch a control held through the closing of the Duo acting when it ends, the second player heard while nobody sees
them, the game left running where no other machine is in it or paused where one is, time held after the Duo opens or
let go under a menu, a menu committed or opened unseen, the closed message over a game it does not belong to, or a
split, or a split's HUD and menus, on the outer display."""
from pathlib import Path
import subprocess

from probekit import cc
from probekit import source as probe_source

SURFACE = "port/linux/game/ui_surface.c"
WIDGET = "source/interface/ui_widget.c"
HUD = "source/interface/hud_draw.c"
ROOT = Path(__file__).resolve().parents[1]
# (the game's own functions have locals their asserts alone would use)
UNUSED = ["-Wno-unused-variable", "-Wno-unused-but-set-variable"]

PAD = r'''
#include <stdio.h>
#include <stdlib.h>
typedef struct { unsigned short wButtons; unsigned char bAnalogButtons[8]; short sThumbLX, sThumbLY, sThumbRX, sThumbRY; } XINPUT_GAMEPAD;
#include "pad_neutral.h"
static int silent(XINPUT_GAMEPAD const *pad)
{ static const XINPUT_GAMEPAD none; return !memcmp(pad, &none, sizeof(none)); }
int main(void)
{
    srand(1);
    struct pad_neutral neutral = {0};
    /* each control, followed on its own: let go of since the last held-back poll? */
    int released[16 + 8 + 2];
    for (int i = 0; i < 26; i++) released[i] = 1;
    int hold = 0;
    XINPUT_GAMEPAD hands = {0};
    for (int poll = 0; poll < 200000; poll++) {
        if (rand() % 20 == 0) hold = !hold;
        if (rand() % 3 == 0) hands.wButtons ^= (unsigned short)(1 << rand() % 16);
        if (rand() % 3 == 0) { int b = rand() % 8; hands.bAnalogButtons[b] = hands.bAnalogButtons[b] ? 0 : 255; }
        if (rand() % 3 == 0) { hands.sThumbLX = hands.sThumbLX ? 0 : -32768; }
        if (rand() % 3 == 0) { hands.sThumbRY = hands.sThumbRY ? 0 : 32767; }
        XINPUT_GAMEPAD heard = hands;
        pad_neutral_filter(&neutral, hold, &heard);
        if (hold) {
            if (!silent(&heard)) return 1;
            for (int i = 0; i < 26; i++) released[i] = 0;
            continue;
        }
        for (int i = 0; i < 16; i++) {
            int down = hands.wButtons >> i & 1;
            released[i] |= !down;
            if ((heard.wButtons >> i & 1) != (down && released[i])) return 2;
        }
        for (int i = 0; i < 8; i++) {
            released[16 + i] |= !hands.bAnalogButtons[i];
            if (heard.bAnalogButtons[i] != (released[16 + i] ? hands.bAnalogButtons[i] : 0)) return 3;
        }
        released[24] |= !hands.sThumbLX;
        released[25] |= !hands.sThumbRY;
        if (heard.sThumbLX != (released[24] ? hands.sThumbLX : 0) || heard.sThumbRY != (released[25] ? hands.sThumbRY : 0)) return 4;
    }
    return 0;
}
'''

GAME = r'''
#define HALO_IOS 1
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define NONE -1
#define UI_WIDGET_DEFINITION_TAG 0
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
typedef int boolean;
static int closed, started, menu, players, network, paused, campaign, arena, keyboard, keyboard_player, now;
static int closes, keyboard_closes, message_dim, drawn;
static long message;
enum { _text_two_screens_open_to_continue = 40, _text_two_screens_open_for_player_2 };
static struct { void *active_widgets[4]; short pause_game_time_count; boolean sound_paused; long pause_disabled_ticks; } widget_globals;
#define holds widget_globals.pause_game_time_count
#define sound_held widget_globals.sound_paused
#define match_vassert(file, line, x, text) CHECK(x)
static boolean we_are_at_the_main_menu;
static void sound_pause(boolean value) { (void)value; }
static void main_menu_ensure_player_queues_exist(void) {}
static void game_time_dispose_from_old_map(void) {}
static void game_time_initialize_for_new_map(void) {}
static void game_time_start(void) {}
/* fake: the host's answer */
static boolean halo_view_display_closed(void) { return closed; }
static boolean game_time_initialized(void) { return started; }
static boolean game_in_progress(void) { CHECK(started); return started; }
static boolean game_time_get_paused(void) { return paused; }
static boolean main_port_main_menu_loaded(void) { return menu; }
static int others, first_pauses, second_pauses, heard_start, waits, menu_mark;
static void ui_game_time_hold(void);
static void ui_game_time_release(void);
static boolean network_game_is_active(void) { return network; }
static boolean network_game_is_shared(void) { return network && others; }
/* fake: the network client; a held split screen game must keep its own connection alive every frame */
static int client_mark, keep_alives;
struct network_game_client;
static struct network_game_client *global_network_game_client_get(void) { return network ? (struct network_game_client *)&client_mark : NULL; }
static void network_game_client_keep_alive(struct network_game_client *client) { CHECK(client == (void *)&client_mark); keep_alives++; }
static void game_time_set_paused(boolean value) { paused = value; }
static short ui_closed_pauses(void);
static boolean ui_check_for_pause_game(void);
typedef float real;
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
#define TICKS_PER_SECOND 30
#define FLOOR(x, low) ((x) < (low) ? (low) : (x))
enum { _game_connection_local, _game_connection_film_playback };
enum { _gamepad_binary_button_start };
enum { _error_silent };
struct gamepad_state { unsigned char buttons[16]; };
static struct gamepad_state untouched;
/* fake: four controllers with nothing pressed, so only the closed Duo can ask for the menu */
static boolean input_has_gamepad(short controller) { (void)controller; return TRUE; }
static struct gamepad_state *input_get_gamepad_state(short controller) { (void)controller; return &untouched; }
static boolean local_player_exists(short player) { return player == 1 || player == 3; }
/* fake: a cutscene hears no START */
static boolean cinematic_in_progress(void) { return waits; }
static short game_connection(void) { return _game_connection_local; }
/* fake: the game type lets a player pause */
static boolean game_engine_allow_pause(void) { return TRUE; }
struct network_game;
/* fake: no network game to ask about, and this machine's own index */
static struct network_game *network_game_client_get_game(struct network_game_client *client) { (void)client; return NULL; }
static short network_game_client_get_machine_index(struct network_game_client *client) { (void)client; return 0; }
static boolean network_coop_active(void) { return FALSE; }
static void error(int level, char const *format, ...) { (void)level; (void)format; CHECK(!"error"); }
/* fake: a frame at 60 a second */
static real main_get_seconds_elapsed(void) { return 1.0f / 60; }
static void ui_widget_delete(void *widget) { (void)widget; CHECK(!"deleted"); }
static void ui_widgets_close_all(void) { CHECK(!"closed them all"); }
static boolean ui_widgets_active(void) { CHECK(!"asked for any menu"); return FALSE; }
/* the pause menus a closed Duo's one whole view takes, and the split screen's, which a map may have alone */
#define WHOLE_CAMPAIGN "ui\\shell\\solo_game\\pause_game\\pause_game"
#define SPLIT_CAMPAIGN "ui\\shell\\solo_game\\pause_game\\pause_game_split_screen"
#define WHOLE_ARENA "ui\\shell\\multiplayer_game\\pause_game\\1p_pause_game"
#define SPLIT_ARENA "ui\\shell\\multiplayer_game\\pause_game\\2p_pause_game"
enum { MENU_NONE, MENU_BOTH, MENU_SPLIT_ONLY };
/* fake: the menu a pause opens; the campaign's holds the game's time and multiplayer's does not */
static void *ui_widget_load_by_name_or_tag(char const *name, long tag, void *parent, short controller, short a, short b, short c)
{
    (void)tag; (void)parent; (void)a; (void)b; (void)c;
    CHECK(!strcmp(name, network ? (arena == MENU_BOTH ? WHOLE_ARENA : SPLIT_ARENA) :
        campaign == MENU_BOTH ? WHOLE_CAMPAIGN : SPLIT_CAMPAIGN) && controller == 1);
    heard_start++; widget_globals.active_widgets[1] = (void *)&menu_mark;
    if (!network) { first_pauses = 1; ui_game_time_hold(); }
    return &menu_mark;
}
static short players_port_local_player_count(void) { return (short)players; }
static boolean halo_duo_closed(void);
static short local_player_get_next(short player) { return player < 0 ? (players ? 1 : NONE) : player == 1 && players > 1 ? 3 : NONE; }
static short halo_ui_view_of_player(short player) { return player == 1 ? 0 : 1; }
static unsigned long system_milliseconds(void) { return (unsigned long)now; }
/* fake: the displays are not separate: the views share the one a closed Duo shows */
static boolean ui_views_separate(void) { return FALSE; }
/* fake: the menus the map has: campaign's, multiplayer's, both, or neither, and each in both forms or the split one */
static long tag_loaded(long group, char const *name)
{
    (void)group;
    if (!strcmp(name, WHOLE_CAMPAIGN)) return campaign == MENU_BOTH ? 5 : NONE;
    if (!strcmp(name, SPLIT_CAMPAIGN)) return campaign ? 7 : NONE;
    if (!strcmp(name, WHOLE_ARENA)) return arena == MENU_BOTH ? 6 : NONE;
    CHECK(!strcmp(name, SPLIT_ARENA));
    return arena ? 8 : NONE;
}
static boolean virtual_keyboard_active(void) { return keyboard; }
static short virtual_keyboard_local_player(void) { return (short)keyboard_player; }
static void virtual_keyboard_close(void) { keyboard = 0; keyboard_closes++; }
static void ui_widgets_close_all_for_local_player(short player) { CHECK(player == 3); if (second_pauses) { second_pauses = 0; ui_game_time_release(); } widget_globals.active_widgets[3] = NULL; closes++; }
static int message_view = -1;
/* fake: what is drawn, and in which view */
static void ui_view_notice_draw(short view, long line, boolean dim) { drawn++; message_view = view; message = line; message_dim = dim; }
/* FUNCTIONS */
static int something;
int main(void)
{
    srand(2);
    int since = -1, was_held = 0, opened = 0, stopped_dialogs = 0, remote = 0;
    for (int frame = 0; frame < 400000; frame++) {
        if (rand() % 12 == 0) closed = !closed;
        if (rand() % 30 == 0) network = !network;
        if (rand() % 30 == 0) others = !others;
        if (rand() % 30 == 0) campaign = rand() % 3;
        if (rand() % 30 == 0) arena = rand() % 3;
        if (rand() % 30 == 0) players = rand() % 4;
        if (rand() % 30 == 0) menu = rand() % 4 == 0;
        if (rand() % 30 == 0) started = rand() % 4 != 0;
        if (rand() % 10 == 0) { keyboard = rand() % 2; keyboard_player = rand() % 2 ? 3 : 1; }
        waits = rand() % 3 == 0;
        /* each player's menu or dialog, one that pauses or not, comes and goes */
        if (rand() % 10 == 0) {
            if (first_pauses) { first_pauses = 0; ui_game_time_release(); }
            widget_globals.active_widgets[1] = rand() % 2 ? &something : NULL;
            if (widget_globals.active_widgets[1] && rand() % 2) { first_pauses = 1; ui_game_time_hold(); }
        }
        if (rand() % 10 == 0) {
            if (second_pauses) { second_pauses = 0; ui_game_time_release(); }
            widget_globals.active_widgets[3] = rand() % 2 ? &something : NULL;
            if (widget_globals.active_widgets[3] && rand() % 2) { second_pauses = 1; ui_game_time_hold(); }
        }
        now += rand() % 400;
        int in = closed && started && !menu && players == 2, alone = !(network && others);
        int had_keyboard = keyboard && keyboard_player == 3, dialog = widget_globals.active_widgets[1] == &something;
        int can_menu = (network ? arena : campaign) && !widget_globals.active_widgets[1] && !waits && !first_pauses;
        closes = keyboard_closes = heard_start = keep_alives = 0;
        ui_closed_update();
        CHECK(halo_duo_closed() == in);
        CHECK(closes == (in && since < 0));
        CHECK(keyboard_closes == (in && since < 0 && had_keyboard));
        /* only a game no other machine is in or may join stops, whatever is up, and what stopped it lets it go */
        CHECK(holds == (in && alone) + first_pauses + second_pauses);
        CHECK(paused == (holds > 0) && sound_held == paused);
        /* a held network game (split screen multiplayer) keeps its own connection alive, each frame it is held */
        CHECK(keep_alives == (in && alone && network));
        if (heard_start) CHECK(in && alone && !was_held && can_menu && widget_globals.active_widgets[1] == &menu_mark);
        if (in && alone && !was_held && can_menu && !second_pauses) CHECK(heard_start == 1);
        opened += heard_start; stopped_dialogs += in && alone && dialog; remote += in && !alone;
        was_held = in && alone;
        unsigned ports = halo_duo_neutral_ports();
        CHECK(ports == (!in ? 0u : alone && paused ? 1u << 3 | 1u << 1 : 1u << 3));
        /* a menu under the closed message hears nothing it could act on */
        CHECK(halo_ui_menus_hear_input() == !(in && alone && paused));
        if (!in) since = -1; else if (since < 0) since = now;
        for (short player = 1; player < 4; player += 2) {
            drawn = 0; message = NONE;
            boolean hides = ui_closed_draw(player);
            int shows = in && player == 1, shown = now - since;
            CHECK(hides == (shows && alone && paused));
            if (hides) CHECK(drawn == 1 && message_dim && message == (shown >= 500 ? _text_two_screens_open_to_continue : NONE));
            else if (shows && shown >= 500 && shown < 5500) CHECK(drawn == 1 && !message_dim && message == _text_two_screens_open_for_player_2);
            else CHECK(!drawn);
        }
    }
    CHECK(opened > 100 && stopped_dialogs > 100 && remote > 100);
    return 0;
}
'''


VIEWS = r'''
#define HALO_IOS 1
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define MAXIMUM_WINDOWS 4
#define PIN(x, low, high) ((x) < (low) ? (low) : (x) > (high) ? (high) : (x))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
typedef int boolean;
typedef struct { short y0, x0, y1, x1; } rectangle2d;
/* VIEW DISPLAY HEADER */
struct halo_ui_surface { long width; float insets[4], height_points, lines, x, y, columns, rows; };
static int host_closed, host_separate, started, menu, players, cinematic, postgame, forced;
static int hud_split_layout_forced;
/* fake: the host's answers, as each case sets them; the frame's latch is the real one */
_Bool host_duo_dual_closed(void) { return host_closed; }
/* fake: as each case sets it */
_Bool host_duo_dual_view_displays(struct halo_view_display *out)
{ if (host_separate) { memset(out, 0, 2 * sizeof(*out)); out[0].aspect = out[1].aspect = 1.46f; } return host_separate; }
/* fake: no hole */
int host_duo_dual_holes(float *out) { (void)out; return 0; }
/* fake: read again every time, the probe's own value */
static unsigned long config_changes(void) { static unsigned long n; return ++n; }
/* fake: two-screen play on, the probe's own value */
static const char *config_string(const char *name) { (void)name; return "auto"; }
/* VIEW DISPLAYS */
static boolean game_time_initialized(void) { return started; }
static boolean game_in_progress(void) { return started; }
static boolean main_port_main_menu_loaded(void) { return menu; }
static short players_port_local_player_count(void) { return (short)players; }
static short local_player_count(void) { return (short)players; }
static boolean game_engine_force_single_screen(void) { return postgame; }
static boolean cinematic_in_progress(void) { return cinematic; }
static boolean mp_benchmark_probe_active(void) { return FALSE; }
static short mp_benchmark_probe_windows(short count, boolean single, boolean active) { (void)active; return single ? 1 : count; }
/* fake: the probe's own value */
static boolean config_boolean(char const *name) { (void)name; return forced; }
static long fast_ftol(float x) { return (long)x; }
typedef float real;
static struct { short window_index; struct { rectangle2d viewport_bounds; } camera; } render;
/* fake: the HUD margin is automatic */
static double config_real(char const *name) { (void)name; return -1.0; }
static boolean hud_full_layout_held, hud_portrait_layout_held;
static int hud_saves, hud_fulls;
/* fake: a view wide enough for the one-player HUD as it is */
static real hud_portrait_layout_scale(rectangle2d const *view) { (void)view; return 1.0f; }
static void hud_portrait_layout_apply(real scale) { (void)scale; CHECK(!"portrait"); }
static void hud_full_layout_save(void) { hud_saves++; }
/* fake: the split HUD's size, the probe's own value */
static real hud_split_hud_scale(void) { return 0.75f; }
static void hud_full_layout_apply(real scale) { CHECK(scale == 0.75f); hud_fulls++; }
static void compute_window_bounds(short index, short count, rectangle2d *pixels, rectangle2d *window)
{ (void)window; CHECK(count == 2); *pixels = (rectangle2d){(short)(index * 240), 0, (short)(index * 240 + 240), 352}; }
/* FUNCTIONS */
int main(void)
{
    for (int bits = 0; bits < 256; bits++)
    for (players = 0; players <= 4; players++) {
        struct halo_ui_surface surface;
        host_closed = bits & 1; host_separate = bits >> 1 & 1; started = bits >> 2 & 1; menu = bits >> 3 & 1;
        cinematic = bits >> 4 & 1; postgame = bits >> 5 & 1; forced = bits >> 6 & 1; hud_split_layout_forced = bits >> 7 & 1;
        halo_view_displays_latch();
        int one = host_closed && started && !menu && players == 2;
        int viewed = one ? 1 : players;
        int windows = cinematic || postgame ? 1 : PIN(viewed, 1, 4);
        CHECK(halo_viewed_player_count() == viewed);
        CHECK(main_get_window_count() == windows);
        /* each view has a display of its own only in a frame of two views that the host shows on two */
        CHECK(halo_views_separate() == (host_separate && windows == 2));
        /* one view has the one-player HUD and the whole screen's menus, whatever the displays' state says */
        if (one) CHECK(!hud_split_screen_layout() && !hud_split_small_views() && !surface_of_view(0, &surface));
        /* and nothing else changes with the Duo's state */
        else {
            CHECK(hud_split_screen_layout() == ((forced || hud_split_layout_forced) && players > 1));
            CHECK(hud_split_small_views() == (players > 2 || (windows == 2 && host_separate)));
            CHECK(surface_of_view(0, &surface) == (windows == 2 && host_separate));
        }
        /* what is drawn: the smaller HUD, moved clear of a display's own edges, for a view among others only */
        short insets[4];
        rectangle2d view = {0, 0, 240, 352};
        boolean smaller = viewed > 1 && !hud_split_screen_layout();
        render.camera.viewport_bounds = view;
        hud_saves = hud_fulls = hud_full_layout_held = 0;
        CHECK(hud_full_layout_begin() == smaller && hud_full_layout_held == smaller);
        CHECK(hud_saves == smaller && hud_fulls == smaller && !hud_portrait_layout_held);
        CHECK(hud_split_view_insets(&view, insets) == (host_separate && windows == 2));
        CHECK(insets[0] == (hud_split_small_views() ? 12 : 7) && insets[1] == insets[0] && insets[2] == insets[0] && insets[3] == insets[0]);
    }
    return 0;
}
'''


def run(tmp_path, text, *sources, **options):
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(text)
    cc.build([source, *sources], output=binary, **options)
    subprocess.run([str(binary)], check=True)


def test_a_controller_held_back_acts_again_one_released_control_at_a_time(tmp_path):
    header = (ROOT / "port/linux/src/pad_neutral.h").read_text()
    run(tmp_path, PAD.replace('#include "pad_neutral.h"', header))


def test_the_closed_game_pauses_tells_and_hears_nobody_unseen(tmp_path):
    body = probe_source.enumeration(WIDGET, "UI_CLOSED_WAIT_MILLISECONDS")
    body += "\nstatic struct ui_closed_state " + probe_source.structures_in(probe_source.read(WIDGET))["ui_closed_state"]
    body += " ui_closed;\n"
    body += "\n".join(probe_source.function(SURFACE, name) for name in ("halo_duo_closed", "halo_duo_closed_holds",
        "halo_duo_closed_paused", "halo_ui_menus_hear_input", "halo_ui_player_of_view", "halo_duo_neutral_ports"))
    body += "\n" + probe_source.enumeration(WIDGET, "UI_PAUSE_MENU_MAXIMUM_SHARING")
    body += "\n" + "\n".join(probe_source.function(WIDGET, name) for name in ("ui_game_time_hold", "ui_game_time_release",
        "ui_widget_whole_display", "ui_widget_sharing_count", "ui_pause_menu_form", "ui_pause_menu_kind",
        "ui_pause_menu_name", "ui_closed_update", "ui_closed_pauses", "ui_check_for_pause_game", "ui_closed_draw"))
    run(tmp_path, GAME.replace("/* FUNCTIONS */", body),
        flags=UNUSED)


OTHERS = r'''
#include <stdio.h>
#include <stdlib.h>
#define TRUE 1
#define FALSE 0
#define HALO_PORT_MAXIMUM_NETWORK_PLAYERS 128
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
typedef int boolean;
struct network_player { int valid, local; };
struct network_game { short machine_count; struct network_player players[HALO_PORT_MAXIMUM_NETWORK_PLAYERS]; };
static struct { void *client, *server; boolean accept_remote_connections; } bss_004566dc;
static boolean network_game_is_active(void) { return bss_004566dc.client || bss_004566dc.server; }
static struct network_game *network_game_server_get_game(void *server) { return server; }
static boolean network_player_is_valid(struct network_player *player) { return player->valid; }
static boolean network_game_player_is_local(struct network_player *player) { return player->local; }
/* FUNCTIONS */
int main(void)
{
    static struct network_game game;
    static int client;
    CHECK(!network_game_is_shared());                      /* campaign and split-screen campaign co-op */
    bss_004566dc.client = &client;
    CHECK(network_game_is_shared());                       /* somebody else's game */
    bss_004566dc.server = &game;
    game.machine_count = 1;
    game.players[0] = game.players[1] = (struct network_player){1, 1};
    CHECK(!network_game_is_shared());                      /* split-screen multiplayer */
    bss_004566dc.accept_remote_connections = TRUE;
    CHECK(network_game_is_shared());                       /* a system link or internet host nobody has come to yet */
    bss_004566dc.accept_remote_connections = FALSE;
    game.machine_count = 2;
    CHECK(network_game_is_shared());                       /* a machine that joined, its players not yet in */
    game.machine_count = 1;
    game.players[127] = (struct network_player){1, 0};
    CHECK(network_game_is_shared());                       /* a player whose machine has gone stays until removed */
    return 0;
}
'''


def test_a_game_is_local_unless_another_machine_is_in_it_or_may_join_it(tmp_path):
    run(tmp_path, OTHERS.replace("/* FUNCTIONS */",
        probe_source.function("source/networking/network_game_globals.c", "network_game_is_shared")))


PORTS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define NONE -1
#define MAXIMUM_GAMEPADS 4
#define __cdecl
#define csmemset memset
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
#define match_assert(file, line, x) CHECK(x)
enum { _game_connection_local };
static struct { int main_menu_scenario_loaded; } main_globals;
static short wanted[4], player_spawn_count;
static long made[4];
static short player_ui_get_single_player_local_player_controller(short player) { return wanted[player]; }
static short game_connection(void) { return _game_connection_local; }
static long player_new(short machine, long squad, short controller, void *data) { (void)machine; (void)squad; (void)data; return controller; }
static void local_player_set_player_index(short local, long player) { made[local] = player; }
/* FUNCTIONS */
int main(void)
{
    /* whichever controllers the two players chose, in whichever order, a local player's index is a chosen controller */
    player_spawn_count = 2;
    for (short first = -1; first < 4; first++) for (short second = -1; second < 4; second++) {
        if (first == second && first >= 0) continue;
        memset(wanted, -1, sizeof(wanted)); memset(made, -1, sizeof(made));
        wanted[0] = first; wanted[1] = second;
        create_local_players();
        int count = 0;
        for (int index = 0; index < 4; index++) if (made[index] != NONE) { CHECK(made[index] == index); count++; }
        CHECK(count == 2);
        if (first >= 0) CHECK(made[first] == first);
        if (second >= 0 && second != (first < 0 ? 0 : first)) CHECK(made[second] == second);
    }
    return 0;
}
'''


def test_a_local_players_index_is_their_controllers(tmp_path):
    """halo_duo_neutral_ports holds back the port of a local player's index."""
    body = probe_source.function("source/main/main.c", "sort_desired_local_player_controllers") + "\n"
    body += probe_source.function("source/main/main.c", "create_local_players")
    run(tmp_path, PORTS.replace("/* FUNCTIONS */", body))


# What each path that asks about the closed Duo does with the answer: the path's own code between stand-ins.
ASKS = r"""
#define HALO_IOS 1
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define NONE -1
#define PIN(x, low, high) ((x) < (low) ? (low) : (x) > (high) ? (high) : (x))
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define MAXIMUM_LOCAL_PLAYERS 4
#define match_assert(file, line, x) CHECK(x)
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
typedef int boolean;
typedef float real;
typedef unsigned char byte;
typedef unsigned short word;
"""


def lines(path, first, last):
    """The statements from the one that starts with `first` through the next `last`."""
    text = probe_source.read(path)
    assert text.count(first) == 1, first
    start = text.index(first)
    return text[start:text.index(last, start) + len(last)]


def ask(tmp_path, stand_ins, code, main):
    run(tmp_path, ASKS + stand_ins + code + "\nint main(void)\n{" + main + "    return 0;\n}\n", flags=UNUSED)


def test_a_network_players_index_is_a_controller_only_on_their_own_machine(tmp_path):
    ask(tmp_path, r"""
#define NETWORK_GAME_PLAYER_SLOTS 128
struct network_player { int local; signed char player_list_index; short machine_index, controller_index; };
struct datum_header { short identifier; };
struct player_datum { struct datum_header header; struct { short machine_index, controller_index; } network_player_data; };
static struct player_datum slots[NETWORK_GAME_PLAYER_SLOTS];
static struct { boolean valid; short maximum_count, size, next_identifier; void *data; } players =
    { TRUE, NETWORK_GAME_PLAYER_SLOTS, sizeof(struct player_datum), 1, slots }, *player_data = &players;
static short made;
static boolean network_player_is_valid(struct network_player *player) { return player != NULL; }
static boolean network_game_player_is_local(struct network_player *player) { return player->local; }
static boolean network_game_player_slot_reusable(struct player_datum *player) { (void)player; CHECK(!"an empty slot"); return FALSE; }
static void network_game_player_give_way(long player) { (void)player; CHECK(!"an empty slot"); }
/* fake: the player made, at the slot asked for or at 5 */
static long player_new(short machine, long index, short controller, struct network_player *player)
{ (void)machine; (void)player; made = controller; return index == NONE ? 5 : index & 0xffff; }
""", probe_source.function("source/networking/network_game_manager.c", "network_game_spawn_player"), r"""
    for (short controller = 0; controller < 4; controller++) for (int local = 0; local < 2; local++) for (int slot = -1; slot < 2; slot++) {
        struct network_player player = { local, (signed char)slot, 1, controller };
        CHECK(network_game_spawn_player(&player) && player.player_list_index == (slot < 0 ? 5 : slot));
        CHECK(made == (local ? controller : NONE));
    }
""")


def test_the_unseen_player_feels_no_rumble(tmp_path):
    ask(tmp_path, r"""
#define MAXIMUM_RUMBLE_IMPULSES 2
struct rumble_player { real impulse_time[MAXIMUM_RUMBLE_IMPULSES]; };
struct rumble_motor_values { word left, right; };
static struct { struct rumble_player players[MAXIMUM_LOCAL_PLAYERS]; } globals, *rumble_globals = &globals;
static unsigned neutral, disabled, exists;
static struct { long local_player_index; } datum;
static struct rumble_motor_values felt[4];
/* fake: each player's own motors */
static struct rumble_motor_values rumble_calculate(struct rumble_player *player)
{ word n = (word)(player - globals.players + 1); return (struct rumble_motor_values){ n, (word)(n * 10) }; }
static unsigned halo_duo_neutral_ports(void) { return neutral; }
static long local_player_get_player_index(short player) { return exists >> player & 1 ? player : NONE; }
#define player_get(index) (datum.local_player_index = (index), &datum)
static short player_ui_get_single_player_local_player_from_controller(short controller) { return controller; }
static boolean player_ui_rumble_disabled(short player) { return disabled >> player & 1; }
static void input_set_gamepad_rumbler_state(short controller, word left, word right) { felt[controller] = (struct rumble_motor_values){ left, right }; }
""", probe_source.function("source/game/player_rumble.c", "rumble_update"), r"""
    for (exists = 0; exists < 16; exists++) for (neutral = 0; neutral < 16; neutral++) for (disabled = 0; disabled < 16; disabled++) {
        memset(felt, 0xff, sizeof(felt));
        rumble_update();
        for (int i = 0; i < 4; i++) {
            int feels = (exists & ~neutral & ~disabled) >> i & 1;
            CHECK(felt[i].left == (feels ? i + 1 : 0) && felt[i].right == (feels ? (i + 1) * 10 : 0));
        }
    }
""")


def test_a_view_under_the_closed_message_draws_no_menu(tmp_path):
    ask(tmp_path, r"""
static int movie, hides, asked;
static boolean bink_playback_ui_rendering_inhibited(void) { return movie; }
static boolean ui_closed_draw(short player) { CHECK(player == 3); asked++; return hides; }
static int draws_menus(short local_player_index)
{
""", lines(WIDGET, "if (bink_playback_ui_rendering_inhibited())\n", "if (ui_closed_draw(local_player_index))   /* port */\n\t\treturn;")
    .replace("return;", "return FALSE;") + "\nreturn TRUE;\n}\n", r"""
    for (movie = 0; movie < 2; movie++) for (hides = 0; hides < 2; hides++) {
        asked = 0;
        CHECK(draws_menus(3) == (!movie && !hides));
        CHECK(asked == !movie);
    }
""")


def test_menus_that_hear_nothing_take_no_pointer_and_no_events(tmp_path):
    ask(tmp_path, r"""
#define HALO_UI_CAROUSEL_PITCH 1
static int hears, keyboard, moved, finger, taken, flushed, went_on;
struct halo_ui_pointer { int x, down; short radius; };
static struct halo_ui_pointer pointer;
struct widget { struct { struct { short number_of_items; } list; } parameters; };
static struct carousel { int drag; struct widget *widget; } *ui_carousel_capture;
static struct { boolean open; } ui_dropdown;
static int ui_dropdown_selection, ui_slider_selection, ui_mouse_press_count;
static void *ui_slider_widget;
static short ui_mouse_radius;
static boolean ui_slider_was_held, ui_mouse_menu_drawn, ui_carousel_pointer_was_down, ui_mouse_hover_pending, ui_mouse_click_pending;
static boolean ui_touch_pressing;
static void *ui_touch_chosen_widget;
static boolean halo_ui_menus_hear_input(void) { return hears; }
static boolean virtual_keyboard_active(void) { return keyboard; }
static boolean ui_mouse_menus_active(void) { return TRUE; }
static boolean halo_ui_pointer_update(boolean active, struct halo_ui_pointer *out) { CHECK(active && out == &pointer); return moved; }
static boolean ui_dropdown_owner_valid(void) { return TRUE; }
static void halo_ui_drag_cancel(int *drag, float pitch, float low, float high) { (void)pitch; (void)low; (void)high; *drag = 0; }
static float halo_ui_carousel_max_first(short items) { return items; }
static void event_manager_flush(void) { flushed++; }
""", probe_source.function(WIDGET, "ui_pointer_is_finger") + "\nstatic void process_mouse(void)\n{\nboolean pointer_read;\n" + lines(WIDGET, "pointer_read = halo_ui_pointer_update(", "&pointer) != 0;")
    + probe_source.block(WIDGET, "if (!pointer_read ||")
    + "\nelse taken++;\n}\nstatic void process_widgets(void)\n{\n" + probe_source.block(WIDGET, "if (!halo_ui_menus_hear_input())") + "\nwent_on++;\n}\n", r"""
    for (int bits = 0; bits < 32; bits++) {
        struct widget list = {{{3}}};
        struct carousel dragged = { 1, &list };
        hears = bits & 1; keyboard = bits >> 1 & 1; moved = bits >> 2 & 1;
        finger = bits >> 3 & 1; pointer.down = bits >> 4 & 1; pointer.radius = finger ? 22 : 0;
        ui_mouse_radius = 0; /* as an earlier frame that heard nothing left it */
        taken = flushed = went_on = 0;
        ui_mouse_hover_pending = ui_mouse_click_pending = ui_slider_was_held = TRUE;
        ui_mouse_press_count = 2; ui_carousel_capture = &dragged;
        ui_touch_pressing = TRUE; ui_touch_chosen_widget = &dragged;
        process_mouse();
        CHECK(taken == (hears && moved && !keyboard));
        /* a press or a drag begun before it is dropped, not kept for when the menus hear again */
        if (!hears) CHECK(!ui_mouse_hover_pending && !ui_mouse_click_pending && !ui_slider_was_held && !ui_mouse_press_count);
        if (!hears) CHECK(!ui_carousel_capture && !dragged.drag);
        /* what a touch chose is dropped; a finger still down stays the same press until the pointer says it lifted */
        if (!hears) CHECK(!ui_touch_chosen_widget && ui_touch_pressing == (moved ? finger && pointer.down : TRUE));
        process_widgets();
        CHECK(flushed == !hears && went_on == hears);
    }
""")


def test_only_the_unseen_players_controller_is_held_back(tmp_path):
    header = (ROOT / "port/linux/src/pad_neutral.h").read_text()
    ask(tmp_path, r"""
#define PORT_COUNT 4
#define ERROR_SUCCESS 0
typedef struct { unsigned short wButtons; unsigned char bAnalogButtons[8]; short sThumbLX, sThumbLY, sThumbRX, sThumbRY; } XINPUT_GAMEPAD;
typedef struct { unsigned long dwPacketNumber; XINPUT_GAMEPAD Gamepad; } XINPUT_STATE;
""" + header + r"""
static struct { struct pad_neutral neutral; XINPUT_GAMEPAD previous; unsigned long packet_number; } controllers[PORT_COUNT];
static unsigned neutral;
static unsigned halo_duo_neutral_ports(void) { return neutral; }
static unsigned long finish(int port, XINPUT_STATE *state)
{
""", lines("port/linux/src/xinput_sdl.c", "pad_neutral_filter(&controllers[port].neutral,", "return ERROR_SUCCESS;") + "\n}\n", r"""
    static const XINPUT_GAMEPAD none;
    XINPUT_GAMEPAD pressed = none;
    pressed.wButtons = 0x10; pressed.sThumbLY = 30000;
    for (neutral = 0; neutral < 16; neutral++) for (int port = 0; port < PORT_COUNT; port++) {
        XINPUT_STATE state = { 0, none };
        CHECK(finish(port, &state) == ERROR_SUCCESS);   /* let go of, so the last case holds nothing back */
        unsigned long packet = state.dwPacketNumber;
        state.Gamepad = pressed;
        finish(port, &state);
        int held = neutral >> port & 1;
        CHECK(!memcmp(&state.Gamepad, held ? &none : &pressed, sizeof(none)));
        CHECK(state.dwPacketNumber == packet + !held);
    }
""")


def test_a_frame_draws_the_views_of_one_answer(tmp_path):
    """The Duo may close at any moment: the frame's answer is taken once, before its windows are counted."""
    ask(tmp_path, r"""
static int closed, latched, players, cinematic, single, seeded, sounded;
static void halo_view_displays_latch(void) { CHECK(!seeded && !sounded); latched = closed; }
static void lock_global_random_seed(void) { seeded = 1; }
static void halo_render_random_begin(void) {}
static void collision_log_continue_period(boolean value) { (void)value; }
static void sound_render(void) { sounded = 1; }
static boolean game_engine_force_single_screen(void) { return single; }
static boolean cinematic_in_progress(void) { return cinematic; }
/* fake: a closed Duo's one view, from the latched answer */
static short halo_viewed_player_count(void) { return latched ? 1 : (short)players; }
static boolean mp_benchmark_probe_active(void) { return FALSE; }
static long mp_benchmark_probe_windows(long count, boolean one, boolean active) { (void)active; return one ? 1 : count; }
static long windows(void)
{
    boolean force_single_screen; long player_window_count, window_count; short last_local_player_index;
#ifdef HALO_IOS
    """, lines("source/main/main.c", "halo_view_displays_latch(); /* port: one answer for the frame",
        "window_count = player_window_count;") + "\nreturn window_count; }\n", r"""
    for (int bits = 0; bits < 8; bits++) for (players = 0; players <= 4; players++) {
        latched = !(bits & 1); closed = bits & 1; cinematic = bits >> 1 & 1; single = bits >> 2 & 1; seeded = sounded = 0;
        CHECK(windows() == (closed || cinematic || single ? 1 : PIN(players, 1, 4)));
        CHECK(latched == closed);
    }
""")


def test_the_window_the_hud_and_the_menus_agree_on_the_one_view(tmp_path):
    body = "".join(probe_source.function(SURFACE, name) + "\n" for name in ("halo_duo_closed", "halo_viewed_player_count"))
    body += probe_source.function("source/main/main.c", "main_get_window_count") + "\n"
    body += probe_source.function(SURFACE, "surface_of_view") + "\n"
    body += "".join(probe_source.function(HUD, name) + "\n" for name in ("hud_split_screen_layout", "hud_split_small_views",
        "hud_split_view_inset", "hud_split_view_insets", "hud_full_layout_begin"))
    # (the header by its path: port/linux/include holds the guest's own stdio.h)
    header = f'#include "{ROOT / "port/linux/include/halo_view_display.h"}"'
    displays = probe_source.read("port/linux/src/halo_view_display.c").replace(
        '#include "../include/halo_view_display.h"', "").replace('#include "port_config.h"', "")
    run(tmp_path, VIEWS.replace("/* VIEW DISPLAY HEADER */", header).replace(
        "/* VIEW DISPLAYS */", "short main_get_window_count(void);\n" + displays).replace("/* FUNCTIONS */", body),
        defines=["HALO_ILP32=1", "HALO_IOS=1"])
