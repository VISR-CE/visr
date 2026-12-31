"""Catch a pause menu or a dialog laid out for half a screen on a display of a player's own (its box over the top half, the
rest of the display bare), player 1's menu changing when player 2 joins on the other display, an open menu left in the
wrong form when the displays separate or rejoin, and any menu changed where the players share one display."""
import re
import subprocess

from probekit import cc
from probekit import source as probe_source

SURFACE = "port/linux/game/ui_surface.c"
WIDGET = "source/interface/ui_widget.c"
CHOICE = ("ui_widget_whole_display", "ui_widget_sharing_count", "ui_pause_menu_form", "ui_pause_menu_kind",
          "ui_pause_menu_name", "ui_widget_sharing_form")
SWAP = ("ui_widgets_active", "ui_widget_focus_path", "ui_widget_focus_path_follow", "ui_widget_sharing_update",
        "ui_closed_pauses", "ui_check_for_pause_game")

PROBE = r'''
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define NONE -1
#define UI_WIDGET_DEFINITION_TAG 0
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
#define csstrcmp strcmp
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s (network %d co-op %d players %d presser %d map %x)\n", \
    __LINE__, #x, network, coop, players, presser, map); exit(1); } } while (0)
typedef unsigned char boolean;
typedef float real;
#define TICKS_PER_SECOND 30
#define FLOOR(n, floor) ((n) < (floor) ? (floor) : (n))
enum { _game_connection_local, _game_connection_film_playback };
enum { _gamepad_binary_button_start };
enum { _error_silent };
static int network, coop, players, presser = NONE, map, separate_displays, closed, holds, longest_hold, deletes;
static boolean we_are_at_the_main_menu;

/* the menus by tag, 1 to 6, a dialog after them; map: a bit for each the map has */
enum { FULL = 1, SPLIT, ONE, TWO, FOUR, DIALOG, TAGS };
static char const *const names[TAGS] = { NULL,
    "ui\\shell\\solo_game\\pause_game\\pause_game", "ui\\shell\\solo_game\\pause_game\\pause_game_split_screen",
    "ui\\shell\\multiplayer_game\\pause_game\\1p_pause_game", "ui\\shell\\multiplayer_game\\pause_game\\2p_pause_game",
    "ui\\shell\\multiplayer_game\\pause_game\\4p_pause_game", "ui\\shell\\error\\error_modal_halfscreen" };
enum { WHOLE_MAP = 1 << FULL | 1 << SPLIT | 1 << ONE | 1 << TWO | 1 << FOUR };

struct widget_instance
{
    struct widget_instance *next, *child, *focused_child;
    long definition_tag_index;
    short type, local_player_index;
    boolean disabled, pause_game_time;
};
static struct { struct widget_instance *active_widgets[MAXIMUM_NUMBER_OF_LOCAL_PLAYERS]; short pause_disabled_ticks; boolean initialized; }
    widget_globals = { .initialized = TRUE };
/* a menu for each player: a list of four rows under it */
static struct widget_instance menus[4], lists[4], rows[4][4];
static long asked, opened;

/* fake: each view on a display of its own, and a closed Duo's one view */
static boolean ui_views_separate(void) { return (boolean)separate_displays; }
static boolean halo_duo_closed(void) { return (boolean)closed; }
static boolean network_game_is_shared(void) { return (boolean)coop; } /* fake: only online co-op has other machines */
/* fake: the game being played */
static boolean network_game_is_active(void) { return (boolean)network; }
static boolean network_coop_active(void) { return (boolean)coop; }
static short local_player_count(void) { return (short)players; }
static short local_player_get_next(short player) { return player + 1 < players ? (short)(player + 1) : NONE; }
static boolean local_player_exists(short player) { return player < players; }
static boolean game_in_progress(void) { return TRUE; }
static boolean cinematic_in_progress(void) { return FALSE; }
static short game_connection(void) { return _game_connection_local; }
static boolean game_engine_allow_pause(void) { return TRUE; }
static boolean game_time_get_paused(void) { return holds > 0; } /* fake: paused while a menu holds the time */
struct network_game_client;
struct network_game;
static struct network_game_client *global_network_game_client_get(void) { return NULL; }
static struct network_game *network_game_client_get_game(struct network_game_client *client) { (void)client; return NULL; }
static short network_game_client_get_machine_index(struct network_game_client *client) { (void)client; return 0; }
/* fake: a frame's time */
static real main_get_seconds_elapsed(void) { return 1.f / 60.f; }
/* fake: the presser holds START */
struct gamepad_state { unsigned char buttons[16]; };
static struct gamepad_state pads[4];
static boolean input_has_gamepad(short controller) { (void)controller; return TRUE; }
static struct gamepad_state *input_get_gamepad_state(short controller)
{ pads[controller].buttons[_gamepad_binary_button_start] = controller == presser; return &pads[controller]; }
/* fake: the count of a game with three or four players and no network is reported, as it always was */
static void error(int level, char const *format, ...) { (void)level; (void)format; CHECK(players > 2 && !network); }
void platform_log(char const *format, ...) { (void)format; } /* fake: the probe links no shared stubs */
/* fake: the map's tags */
static char const *tag_get_name(long tag) { CHECK(tag > 0 && tag < TAGS); return names[tag]; }
static long tag_of(char const *name)
{ for (long tag = 1; tag < TAGS; tag++) if (!strcmp(name, names[tag])) return tag; CHECK(!"a menu nobody knows"); return NONE; }
static long tag_loaded(long group, char const *name) { (void)group; long tag = tag_of(name); return map >> tag & 1 ? tag : NONE; }
/* fake: the hold on the game's time */
static void ui_game_time_hold(void) { holds++; if (holds > longest_hold) longest_hold = holds; }
static void ui_game_time_release(void) { CHECK(holds > 0); holds--; }
/* fake: a menu goes, and with it its hold on the time */
static void ui_widget_delete(struct widget_instance *widget)
{
    for (int i = 0; i < 4; i++) if (widget_globals.active_widgets[i] == widget) widget_globals.active_widgets[i] = NULL;
    if (widget->pause_game_time) ui_game_time_release();
    deletes++;
}
static void ui_widgets_close_all(void)
{ for (int i = 0; i < 4; i++) if (widget_globals.active_widgets[i]) ui_widget_delete(widget_globals.active_widgets[i]); }
static struct widget_instance *widget_instance_get_nth_child(struct widget_instance *widget, short index)
{ struct widget_instance *child = widget->child; while (child && index-- > 0) child = child->next; return child; }
static void widget_instance_give_focus_directly(struct widget_instance *top, struct widget_instance *widget)
{ CHECK(top->child); top->focused_child = top->child; top->child->focused_child = widget; }
static long ui_widget_sharing_form(long tag_index, short local_player_index);
/* fake: the game's loader, with its one line about forms (test_the_loader_and_the_dialogs_ask) */
static struct widget_instance *ui_widget_load_by_name_or_tag(char const *name, long tag, struct widget_instance *parent,
    short controller, short a, short b, short c)
{
    (void)a; (void)b; (void)c;
    CHECK(!parent);
    asked = name ? tag_of(name) : tag;
    opened = ui_widget_sharing_form(asked, controller);
    struct widget_instance *menu = &menus[controller];
    memset(menu, 0, sizeof *menu);
    menu->definition_tag_index = opened;
    menu->local_player_index = controller;
    menu->pause_game_time = opened == FULL || opened == SPLIT;
    menu->child = menu->focused_child = &lists[controller];
    lists[controller] = (struct widget_instance){ .child = rows[controller], .focused_child = rows[controller], .type = 1 };
    for (int i = 0; i < 4; i++) rows[controller][i] = (struct widget_instance){ .next = i < 3 ? &rows[controller][i + 1] : NULL, .type = 2 };
    if (menu->pause_game_time) ui_game_time_hold();
    return widget_globals.active_widgets[controller] = menu;
}
/* FUNCTIONS */

static void clear(void) { memset(widget_globals.active_widgets, 0, sizeof widget_globals.active_widgets); holds = 0; }
/* START (or nobody's, NONE), over whatever is up: the menu it opened, if any */
static long pressed_over(int player)
{
    asked = opened = NONE; presser = player;
    ui_check_for_pause_game();
    presser = NONE;
    return opened;
}
static long pressed(int player)
{
    clear();
    pressed_over(player);
    CHECK(asked != NONE);
    return opened;
}
/* the menu a START opened before any display was a player's own, for every game */
static long before(int player)
{
    if (network) return coop ? FULL : players == 1 ? ONE : players == 2 ? TWO : players == 3 ? (player == 0 ? TWO : FOUR) : FOUR;
    if (players == 1) return !(map & 1 << FULL) && map & 1 << ONE ? ONE : FULL;
    return players == 2 ? SPLIT : FULL;
}
static void shared_is_as_before(void)
{
    separate_displays = closed = 0;
    for (network = 0; network < 2; network++) for (coop = 0; coop <= network; coop++)
    for (players = 1; players <= 4; players++) for (map = 0; map < 1 << DIALOG; map += 2)
    for (int player = 0; player < players; player++)
    {
        long expected = before(player);
        CHECK(ui_widget_sharing_count((short)players) == players);
        ui_widget_sharing_update();
        CHECK(pressed(player) == expected && asked == expected);
        /* nor is an open one changed, whichever it is, nor what anything goes back to */
        for (long tag = 1; tag < TAGS; tag++)
        {
            menus[player].definition_tag_index = tag;
            deletes = 0;
            ui_widget_sharing_update();
            CHECK(!deletes && widget_globals.active_widgets[player] == &menus[player] && menus[player].definition_tag_index == tag);
            CHECK(ui_widget_sharing_form(tag, (short)player) == tag);
        }
        CHECK(!ui_whole_display_menus);
    }
}
/* two in the campaign, one time between them: START while the other has it paused opens nothing, and the START of the one
who paused closes the menu */
static void one_pause_for_two(void)
{
    network = coop = 0; players = 2; map = WHOLE_MAP;
    for (int how = 0; how < 3; how++) for (int player = 0; player < 2; player++)
    {
        separate_displays = how == 1; closed = how == 2;
        clear();
        ui_widget_sharing_update();
        CHECK(pressed(player) == (how ? FULL : SPLIT) && holds == 1);
        CHECK(pressed_over(!player) == NONE && !widget_globals.active_widgets[!player] && holds == 1);
        CHECK(pressed_over(player) == NONE && !widget_globals.active_widgets[player] && !holds);
    }
}
/* a Duo that closes pauses for the first player as if they pressed START, once, and only a game of this machine's; the
menu that waits behind the notice is the whole display's, and the shared screen's once the Duo is open */
static void a_closed_duo_pauses(void)
{
    players = 2; map = WHOLE_MAP; separate_displays = 0;
    for (network = 0; network < 2; network++) for (coop = 0; coop <= network; coop++)
    {
        closed = 0;
        clear();
        ui_widget_sharing_update();
        CHECK(pressed_over(NONE) == NONE);
        closed = 1;
        ui_widget_sharing_update();
        CHECK(pressed_over(NONE) == (coop ? NONE : network ? ONE : FULL));
        CHECK(!widget_globals.active_widgets[1] && (widget_globals.active_widgets[0] == NULL) == coop);
        CHECK(pressed_over(NONE) == NONE || coop);
        closed = 0;
        ui_widget_sharing_update();
        CHECK(coop || widget_globals.active_widgets[0]->definition_tag_index == (network ? TWO : SPLIT));
        CHECK(pressed_over(NONE) == NONE);
    }
}
/* the displays become one with a dialog over the menu (display.two_screens turned off, say): the menu it goes back to is
the shared screen's, and with that closed nothing is changed any more */
static void a_menu_outlives_the_displays(void)
{
    network = coop = 0; players = 2; map = WHOLE_MAP; closed = 0; separate_displays = 1;
    ui_widget_sharing_update();
    CHECK(pressed(1) == FULL);
    menus[1].definition_tag_index = DIALOG;
    separate_displays = 0;
    ui_widget_sharing_update();
    CHECK(menus[1].definition_tag_index == DIALOG && ui_widget_sharing_form(FULL, 1) == SPLIT);
    clear();
    ui_widget_sharing_update();
    CHECK(!ui_whole_display_menus && ui_widget_sharing_form(FULL, 1) == FULL);
}
int main(void)
{
    shared_is_as_before();

    /* each of two with a whole display: the menu one player alone has, for both, and one player's dialogs */
    for (int how = 0; how < 2; how++) for (network = 0; network < 2; network++) for (coop = 0; coop <= network; coop++)
    {
        map = WHOLE_MAP;
        separate_displays = closed = 0;
        players = 1;
        long alone = pressed(0);
        clear();
        players = 2;
        separate_displays = !how; closed = how;
        ui_widget_sharing_update();
        CHECK(alone == (network && !coop ? ONE : FULL) && ui_widget_sharing_count(2) == 1);
        CHECK(pressed(0) == alone && pressed(1) == alone);
        /* whatever goes back to a shared screen's menu gets this one; a dialog is itself */
        CHECK(ui_widget_sharing_form(SPLIT, 1) == FULL || (network && !coop));
        CHECK(ui_widget_sharing_form(DIALOG, 1) == DIALOG);
        /* a map with the shared screen's menu alone keeps it */
        map = 1 << SPLIT | 1 << TWO;
        if (!coop) CHECK(pressed(0) == (network ? TWO : SPLIT));
        map = WHOLE_MAP;

        /* three or four players share, whatever the displays */
        for (players = 3; players <= 4; players++) CHECK(ui_widget_sharing_count((short)players) == players);
        players = 2;

        /* an open menu follows the displays both ways, on the row it was on, the game's time held all through */
        for (int player = 0; player < 2; player++) for (int row = 0; row < 4; row++)
        {
            separate_displays = closed = 0;
            clear();
            ui_widget_sharing_update();
            long shared = pressed(player);
            CHECK(shared == (coop ? FULL : network ? TWO : SPLIT));
            lists[player].focused_child = &rows[player][row];
            for (int turn = 0; turn < 4; turn++)
            {
                int held = holds;
                separate_displays = !how && !(turn & 1); closed = how && !(turn & 1);
                deletes = longest_hold = 0;
                ui_widget_sharing_update();
                struct widget_instance *menu = widget_globals.active_widgets[player];
                CHECK(menu && menu->definition_tag_index == (turn & 1 ? shared : alone));
                CHECK(menu->focused_child == &lists[player] && lists[player].focused_child == &rows[player][row]);
                CHECK(deletes == (shared != alone) && holds == held && !widget_globals.active_widgets[!player]);
                CHECK(!deletes || !held || longest_hold == held + 1);
                ui_widget_sharing_update();                    /* once */
                CHECK(deletes == (shared != alone));
            }
        }
    }
    one_pause_for_two();
    a_closed_duo_pauses();
    a_menu_outlives_the_displays();
    /* and with the displays one again and the menus closed, everything is as it was */
    separate_displays = closed = 0;
    clear();
    ui_widget_sharing_update();
    shared_is_as_before();
    return 0;
}
'''


def build(tmp_path, change=lambda text: text):
    text = probe_source.read(WIDGET)
    body = [probe_source.enumeration(WIDGET, "UI_PAUSE_MENU_MAXIMUM_SHARING"), "static boolean ui_whole_display_menus;",
            "static struct ui_closed_state " + probe_source.structures_in(text)["ui_closed_state"] + " ui_closed;",
            probe_source.function(SURFACE, "halo_duo_closed_holds")]
    body += [probe_source.function(WIDGET, name) for name in CHOICE]
    body += [probe_source.enumeration(WIDGET, "UI_FOCUS_PATH_DEPTH"),
             probe_source.structures_in(text)["ui_focus_path"]]
    body[-1] = body[-1] if body[-1].startswith("struct") else "struct ui_focus_path " + body[-1]
    body[-1] = body[-1].rstrip().rstrip(";") + ";"
    body += [probe_source.function(WIDGET, name) for name in SWAP]
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(PROBE.replace("/* FUNCTIONS */", change("\n".join(body))))
    cc.build([source], output=binary, relaxed=["unused-variable", "unused-but-set-variable"])
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_a_menu_fits_the_share_of_a_display_its_player_has(tmp_path):
    result = build(tmp_path)
    assert result.returncode == 0, result.stderr


def test_the_probe_sees_the_form_chosen_from_the_player_count_alone(tmp_path):
    result = build(tmp_path, lambda text: probe_source.mutated(
        text, "return local_player_count == 2 && ui_widget_whole_display() ? 1 : local_player_count;",
        "return local_player_count;"))
    assert result.returncode != 0


def test_the_probe_sees_the_forms_still_chosen_after_the_menus_close(tmp_path):
    result = build(tmp_path, lambda text: probe_source.mutated(
        text, "ui_whole_display_menus = FALSE;", "ui_whole_display_menus = TRUE;"))
    assert result.returncode != 0


def test_the_probe_sees_a_closed_duo_that_pauses_nothing(tmp_path):
    result = build(tmp_path, lambda text: probe_source.mutated(
        text, "controller_index = ui_closed_pauses();", "controller_index = (short)(ui_closed_pauses() * 0 + NONE);"))
    assert result.returncode != 0


def test_the_probe_sees_a_second_menu_over_a_paused_game(tmp_path):
    result = build(tmp_path, lambda text: probe_source.mutated(
        text, "else if (!game_time_get_paused())", "else"))
    assert result.returncode != 0


def test_the_loader_and_the_dialogs_ask():
    loader = probe_source.body(WIDGET, "ui_widget_load_by_name_or_tag")
    assert probe_source.calls_in_order(loader, "ui_widget_sharing_form", "ui_widget_definition_get")
    assert probe_source.calls_in_order(probe_source.body(WIDGET, "display_error"), "ui_widget_sharing_count",
                                       "ui_widget_load_by_name_or_tag")
    assert probe_source.calls_in_order(probe_source.body(WIDGET, "process_ui_widgets"), "ui_widget_sharing_update",
                                       "ui_check_for_pause_game")


def test_one_place_names_the_pause_menus():
    text = probe_source.read(WIDGET)
    form = probe_source.function(WIDGET, "ui_pause_menu_form")
    named = re.compile(r'"[^"\n]*\\pause_game\\\\(?:\dp_)?pause_game(?:_split_screen)?"')
    assert named.findall(form)
    assert named.findall(text) == named.findall(form)
