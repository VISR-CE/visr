"""Exercise browser capacity warnings against the production selection paths.

Removing either warning gate, replay identity check, or one-shot clearing must
fail this probe before a password screen or network join can be reached.
"""
from pathlib import Path
import subprocess
import tempfile
from probekit import cc
from test_network_discovery import function

ROOT = Path(__file__).resolve().parents[1]


def test_join_warning(tmp_path):
    source = (ROOT / 'port/linux/game/menu_functions.c').read_text()
    state = function(source, 'static struct\n{\n\tboolean active, opening, returning;') + ' browser_join_big;'
    join_enum = source[source.index('enum\n{\n\t_browser_join_ok'):]
    join_enum = join_enum[:join_enum.index('};') + 3]
    signatures = (
        'static boolean browser_client_join_under_way(void)',
        'static boolean browser_join_under_way(void)',
        'static short browser_join_block(',
        'static void code_text_show(',
        'static void browser_join_block_text(',
        'static boolean browser_listing_blocked(struct p2p_listing const *game)\n{',
        'static long player_capacity(void)',
        'static boolean player_capacity_exceeded(long players)',
        'static boolean player_capacity_marked(long players, long maximum_players)',
        'static short maximum_players_start(short most)',
        'static boolean browser_join_big_ask(',
        'static boolean browser_initialize(',
        'static void lobby_browser_end(void)\n{',
        'static boolean prejoin_open_or_join(struct widget_instance *widget, short controller, struct advertised_game *game,',
        'static boolean lobby_browser_select(struct widget_instance *widget, short controller, short row,\n\tboolean *widget_deleted, boolean confirmed)\n{',
        'static boolean browser_join_big_finish(',
        'static boolean browser_filters_open(',
        'static void invite_jump(',
    )
    production = join_enum + '\n'.join(function(source, signature) for signature in signatures)
    production += '\n__attribute__((unused)) static void use_row_gray(void) { (void)browser_listing_blocked; }\n'
    harness = r'''
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include <wchar.h>
#include "p2p.h"
#include "halo_network_version.h"
#include "halo_port_limits.h"
#include "halo_network_content.h"
#define ROW_TEXT_LENGTH 128
#define usnprintf(...) swprintf(__VA_ARGS__)
#define ustrncpy wcsncpy
/* fake: the menus are not built in this probe, so the English shows */
static wchar_t const *code_text_string(int entry) { (void)entry; return NULL; }
static int halo_network_joinable(int version) { return version <= 0 || version == 38; }
static wchar_t last_error[256];
static void display_error_text_deferred(wchar_t const *text, short player) { (void)player; wcsncpy(last_error, text, 255); }
typedef int boolean;
typedef unsigned char byte;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define NUMBEROF(a) ((int)(sizeof(a)/sizeof((a)[0])))
#define LOBBY_BROWSER_GAMES 4
#define LOBBY_NAME "lobby"
#define PREVIEW_NAME "preview"
#define PASSWORD_NAME "password"
#define JOIN_BIG_NAME "warning"
#define FILTERS_NAME "filters"
#define CODE_NAME "code"
#define csmemcpy memcpy
enum { _multiplayer_mode_lan, _multiplayer_mode_server_browser, _multiplayer_mode_direct_link };
struct event_record { int unused; };
struct widget_instance { char const *name; int definition_tag_index; short row; struct widget_instance *child, *next; boolean disabled, visible; };
struct advertised_game { unsigned char key_id[8], xnaddr[12]; int player_count, maximum_player_count, open, live, valid; };
static struct { boolean invite_jump; short mode, game_count, game_chosen; struct advertised_game *games[4]; unsigned char preview_key_id[8], preview_xnaddr[12]; short preview_roster_count; struct p2p_roster_player preview_roster[P2P_LISTING_MAXIMUM_ROSTER]; } multiplayer;
struct list_detail_state { short count, first, chosen, hidden; short tab_counts[4]; };
static struct list_detail_state browser_list;
static struct { short controller; boolean ready, joining; unsigned long begin_time; struct p2p_listing games[4], password_game; short roster_count; struct p2p_roster_player roster[P2P_LISTING_MAXIMUM_ROSTER]; } lobby_browser;
static long capacity = 8, full_rate;
static short const maximum_players[] = {2, 4, 8, 12, 16, 24, 32, 48, 64, 96, 128};
static int codes, joins, passwords, warnings, previews, failures, backs, controller_seen, begins, stops;
static struct p2p_listing joined, available[4];
static int available_count;
static struct widget_instance join_button = { .name="join_game_button_join", .row=NONE };
/* the Xbox look's browser screen, which has no JOIN button (A on a row joins) */
static struct widget_instance xbox_screen = { .name="join_game_screen", .row=NONE };
static int xbox_look;
/* STATE */
static boolean browser_initialize(struct widget_instance *, struct event_record *, boolean *);
static void lobby_browser_end(void);
static void lobby_browser_begin(void) { begins++; browser_list.first=browser_list.chosen=browser_list.count=0; }
void p2p_lobby_browse(int active) { if (!active) stops++; }
static void server_browser_initialize(struct widget_instance *w) { (void)w; }
static void visible_set(struct widget_instance *w, boolean v) { (void)w; (void)v; }
static boolean browser_filters_returning;
static int filter_opens, filter_focuses;
static void browser_filters_focus(struct widget_instance *w) { (void)w; filter_focuses++; }
static void focus_chain(struct widget_instance *w) { (void)w; }
static boolean ui_widget_port_browse(struct widget_instance *w, struct event_record *e, boolean *d) { (void)w; (void)e; (void)d; return 1; }

void platform_log(char const *format, ...);
static long config_integer(char const *key) { return !strcmp(key,"network.full_rate_players") ? full_rate : capacity; } /* fake: the probe sets the full-rate and capacity values */
static int online = 1;
static int config_boolean(char const *key) { (void)key; return online; } /* fake: the probe sets the online flag */
static int campaign_fail(void) { failures++; return 0; }
static void *global_network_game_client_get(void) { return &multiplayer; }
enum { _client_state_searching };
static short client_state = _client_state_searching;
static short network_game_client_get_state(void *c, short *d) { (void)c; (void)d; return client_state; }
static int guard_allows = 1;
static int network_game_client_can_initiate_join(void *c, void *g) { (void)c; (void)g; return guard_allows; }
static int network_game_client_advertised_game_compatible(void *c, struct advertised_game *g, int tell) { (void)c; (void)tell; return g->valid; }
static int advertised_in_progress(struct advertised_game *g) { return g->live; }
static struct { boolean active; struct advertised_game game; } prejoin_fake; /* fake: development fixtures stay off here */
static boolean prejoin_fake_game(struct advertised_game const *g) { return prejoin_fake.active && g == &prejoin_fake.game; }
static boolean host_development_hooks(void) { return FALSE; }
static boolean prejoin_fake_open(struct widget_instance *w, short c, struct p2p_listing const *g, boolean *d) { (void)w; (void)c; (void)g; (void)d; return FALSE; }
static int multiplayer_player(short c) { controller_seen=c; return 1; }
static int ui_widget_port_join(struct widget_instance *w, struct advertised_game *g, char const *name, boolean *deleted) { (void)w; (void)g; (void)name; (void)deleted; joins++; return 1; }
static int ui_widget_port_open(struct widget_instance *w, char const *name, boolean *deleted) { (void)w; *deleted=1; if (!strcmp(name, JOIN_BIG_NAME)) { warnings++; lobby_browser_end(); } else if (!strcmp(name, PASSWORD_NAME)) passwords++; else if (!strcmp(name, CODE_NAME)) codes++; else if (!strcmp(name, PREVIEW_NAME)) previews++; else if (!strcmp(name, FILTERS_NAME)) { filter_opens++; lobby_browser_end(); } else assert(0); return 1; }
static void ui_widget_port_go_back(struct widget_instance *w) { boolean deleted=0; backs++; browser_initialize(w,NULL,&deleted); }
static short player_spawn_count;
/* fake: what Back from Direct Link puts back (test_invite_return.py's) */
static void invite_return_save(void) { }
static void player_ui_reset_single_player_local_player_controllers(void) { }
static int tag_loaded(unsigned long group, char const *name) { (void)group; (void)name; return 7; }
static struct widget_instance *ui_widget_port_active_screen(short p) { (void)p; return xbox_look ? &xbox_screen : &join_button; }
static struct widget_instance *named(struct widget_instance *w, char const *name, int n) { (void)w; (void)n; return !xbox_look && !strcmp(name,"join_game_button_join") ? &join_button : NULL; }
static short browser_row_index(struct widget_instance *w) { return w->row; }
/* the browser's kind, cut to its open: the row is the harness widget's own number */
struct list_detail_kind { char const *list_name; boolean (*open)(struct widget_instance *, short, short, boolean *, boolean); };
static boolean lobby_browser_select(struct widget_instance *widget, short controller, short row, boolean *widget_deleted,
    boolean confirmed);
static struct list_detail_kind const browser_kind = { .list_name = "join_game_items_list", .open = lobby_browser_select };
static void list_detail_initialize(struct list_detail_kind const *kind, struct widget_instance *screen) { (void)kind; (void)screen; }
static boolean list_detail_open(struct list_detail_kind const *kind, struct widget_instance *w, short c, boolean *d,
    boolean confirmed) { return kind->open(w, c, browser_row_index(w), d, confirmed); }
int p2p_lobby_games(struct p2p_listing *out, int max) { assert(available_count<=max); memcpy(out, available, sizeof(available)); return available_count; }
static short lobby_browser_games_read(struct p2p_listing *games) { return (short)p2p_lobby_games(games, LOBBY_BROWSER_GAMES); }
static struct advertised_game ready_game, *ready_found;
static struct advertised_game *lobby_browser_joined_game(void) { return ready_found; }
static int join_resets;
static boolean lobby_join_reset(void) { join_resets++; return 1; }
#define PIN(x, lo, hi) ((x) < (lo) ? (lo) : (x) > (hi) ? (hi) : (x))
static int lobby_browser_join(struct p2p_listing const *g, short c) { joined=*g; controller_seen=c; joins++; return 1; }
__attribute__((unused)) static unsigned long system_milliseconds(void) { return 0; }
#define SOUND_FORWARD 0
__attribute__((unused)) static void ui_play_audio_feedback_sound(int s) { (void)s; }
/* PRODUCTION */
/* (the dispatcher's "port list detail rows select": the row's game of the internet list) */
static boolean browser_select(struct widget_instance *w, struct event_record *e, short c, boolean *d) { (void)e; return list_detail_open(&browser_kind, w, c, d, FALSE); }
static void reset(int mode)
{
    memset(&browser_join_big, 0, sizeof(browser_join_big));
    memset(&multiplayer, 0, sizeof(multiplayer));
    memset(&lobby_browser, 0, sizeof(lobby_browser)); memset(&browser_list, 0, sizeof(browser_list));
    joins=passwords=warnings=previews=failures=backs=begins=stops=0; capacity=8; full_rate=0; xbox_look=0;
    multiplayer.mode=mode;
    available_count=browser_list.count=1;
    memset(available, 0, sizeof(available));
    available[0].identifier[0]=42; strcpy(available[0].invite, "original invite");
    available[0].open=1;
    available[0].player_count=4; available[0].maximum_player_count=16;
    lobby_browser.games[0]=available[0];
}
int main(void)
{
    struct widget_instance row={.name="server_item_1", .row=0}; boolean deleted=0;
    /* Losing full-rate precedence breaks both host defaults and the warning boundary. */
    capacity=128; full_rate=64;
    assert(maximum_players_start(128)==8);
    assert(maximum_players_start(16)==4);
    assert(!player_capacity_exceeded(64) && player_capacity_exceeded(65));
    assert(!player_capacity_marked(31,128) && player_capacity_marked(32,128));
    assert(!player_capacity_marked(64,64));
    capacity=0;
    assert(player_capacity_exceeded(65) && maximum_players_start(128)==8);
    full_rate=0; capacity=8;
    assert(!player_capacity_exceeded(8) && player_capacity_exceeded(9));
    assert(!player_capacity_marked(3,16) && player_capacity_marked(4,16));
    assert(maximum_players_start(128)==2);
    capacity=0;
    assert(!player_capacity_exceeded(128) && !player_capacity_marked(128,128));
    assert(maximum_players_start(128)==10);
    {
        int const mode=_multiplayer_mode_server_browser;
        reset(mode);
        struct widget_instance *pick=&row;
        assert(browser_select(pick,NULL,2,&deleted));
        assert(warnings==1 && !joins && !passwords && browser_join_big.active && !stops);
        assert(browser_join_big_finish(&join_button,&deleted,TRUE));
        assert(joins==1 && controller_seen==2 && !browser_join_big.active && !begins);
        /* a second confirm joins nothing (it only leaves the warning, if that is up again) */
        assert(browser_join_big_finish(&join_button,&deleted,TRUE)); assert(joins==1);
        assert(!strcmp(joined.invite,"original invite"));
        browser_list.count=1;
        browser_select(pick,NULL,2,&deleted); assert(warnings==2 && joins==1);
        reset(mode);
        browser_select(pick,NULL,1,&deleted);
        assert(browser_join_big_finish(&join_button,&deleted,FALSE));
        assert(!browser_join_big.active && !joins && backs==1);
        browser_select(pick,NULL,1,&deleted); assert(warnings==2);
        reset(mode);
        capacity=128; full_rate=8;
        browser_select(pick,NULL,1,&deleted); assert(warnings==1 && !joins);
        reset(mode);
        capacity=0; browser_select(pick,NULL,1,&deleted); assert(!warnings && joins==1);
        reset(mode);
        capacity=16; browser_select(pick,NULL,1,&deleted); assert(!warnings && joins==1);
        reset(mode);
        browser_select(pick,NULL,1,&deleted);
        available_count=0;
        assert(!browser_join_big_finish(&join_button,&deleted,TRUE)); assert(!joins && failures==1 && !browser_join_big.active);
    }
    /* A game that stopped being joinable while the warning was up is refused: one case per block reason (the
       confirmed join re-reads the listing, so the answer is the browser's own, not the warning's) */
    for (int reason=0; reason<5; reason++)
    {
        reset(1);
        browser_select(&row,NULL,2,&deleted); assert(warnings==1 && browser_join_big.active);
        if (reason==0) available[0].kind=3;
        if (reason==1) available[0].failed=1;
        if (reason==2) available[0].open=0;
        if (reason==3) online=0;
        if (reason==4) available[0].network_version=HALO_PORT_NETWORK_VERSION+20;
        assert(!browser_join_big_finish(&join_button,&deleted,TRUE));
        assert(!joins && failures==1 && !browser_join_big.active);
        online=1;
    }
    /* The Xbox look's browser has no JOIN button: OK still joins the game the warning asked about. */
    {
        reset(1); xbox_look=1;
        assert(browser_select(&row,NULL,2,&deleted));
        assert(warnings==1 && !joins);
        assert(browser_join_big_finish(&xbox_screen,&deleted,TRUE));
        assert(joins==1 && !failures && controller_seen==2 && !browser_join_big.active);
        assert(!strcmp(joined.invite,"original invite"));
        reset(1); xbox_look=1;
        browser_select(&row,NULL,2,&deleted);
        assert(browser_join_big_finish(&xbox_screen,&deleted,FALSE)); assert(!joins && backs==1);
    }
    reset(1); lobby_browser.games[0].locked=available[0].locked=1;
    browser_select(&row,NULL,3,&deleted); assert(warnings==1 && !passwords);
    assert(browser_join_big_finish(&join_button,&deleted,TRUE));
    assert(passwords==1 && !joins && lobby_browser.controller==3);
    assert(!strcmp(lobby_browser.password_game.invite,"original invite"));
    reset(1); browser_select(&row,NULL,1,&deleted);
    available[1]=available[0]; strcpy(available[1].invite,"changed invite"); available[0].identifier[0]=99; available_count=2;
    assert(browser_join_big_finish(&join_button,&deleted,TRUE));
    assert(joins==1 && joined.identifier[0]==42 && !strcmp(joined.invite,"original invite"));
    reset(1); browser_select(&row,NULL,1,&deleted);
    lobby_browser_end(); assert(!browser_join_big.active && stops==1);
    /* An invite taken over the warning or FILTERS opens Direct Link above it: browsing ends whatever screen of the
    browser was up, and Back from Direct Link shows a warning with nothing left to confirm, which both of its
    buttons leave without joining. */
    for (int confirmed=0; confirmed<2; confirmed++)
    {
        reset(_multiplayer_mode_server_browser); codes=0;
        browser_select(&row,NULL,1,&deleted); assert(warnings==1 && browser_join_big.active);
        invite_jump(&join_button);
        assert(codes==1 && stops==1 && !browser_join_big.active && multiplayer.mode==_multiplayer_mode_direct_link);
        deleted=0;
        assert(browser_join_big_finish(&join_button,&deleted,confirmed));
        assert(deleted && backs==1 && begins==1 && !joins && !passwords);
    }
    for (int again=0; again<2; again++)
    {
        /* (again: FILTERS over a browser in another mode, which only its own flag names) */
        reset(again ? _multiplayer_mode_direct_link : _multiplayer_mode_server_browser);
        assert(browser_filters_open(&row,&deleted) && !stops);
        invite_jump(&join_button);
        assert(stops==1 && !browser_filters_returning);
        ui_widget_port_go_back(&row); assert(begins==1);
    }
    filter_opens=0;
    /* FILTERS keeps the server browser's session: opening it neither stops browsing nor, on the way back, starts it
    again, and the focus returns to FILTERS. */
    reset(_multiplayer_mode_server_browser);
    {
        struct widget_instance filters={.name="browser_filters", .row=NONE};
        deleted=0;
        assert(!browser_filters_returning);
        assert(browser_filters_open(&filters,&deleted) && filter_opens==1 && stops==0 && browser_filters_returning);
        ui_widget_port_go_back(&filters);
        assert(begins==0 && filter_focuses==1 && !browser_filters_returning && joins==0);
        lobby_browser_end();
        assert(stops==1);
    }
    /* The pre-join lobby is never shown without players to show: a game under way opens it only with a known roster
    (copied whole for it to draw); one under way with none, or one not yet started, is joined at once. */
    {
        struct widget_instance screen={.name="browser", .row=NONE};
        for (int known=0; known<2; known++)
            for (int live=0; live<2; live++)
            {
                reset(_multiplayer_mode_server_browser);
                ready_game=(struct advertised_game){.live=live, .open=1, .valid=1};
                ready_found=&ready_game; lobby_browser.ready=1; join_resets=0;
                if (known)
                {
                    lobby_browser.roster_count=2;
                    lobby_browser.roster[0]=(struct p2p_roster_player){.team=0, .name="Alpha"};
                    lobby_browser.roster[1]=(struct p2p_roster_player){.team=1, .name="Bravo"};
                }
                deleted=0;
                assert(lobby_browser_select(&screen,1,NONE,&deleted,FALSE));
                if (known && live)
                {
                    assert(previews==1 && !joins && join_resets==1 && multiplayer.preview_roster_count==2);
                    assert(!strcmp(multiplayer.preview_roster[1].name,"Bravo") && multiplayer.preview_roster[1].team==1);
                }
                else
                    assert(!previews && joins==1);
            }
        ready_found=NULL;
        /* Direct Link names no players (no roster at all): a game under way is joined at once */
        reset(_multiplayer_mode_direct_link);
        ready_game=(struct advertised_game){.live=1, .open=1, .valid=1};
        deleted=0;
        assert(prejoin_open_or_join(&screen,0,&ready_game,NULL,0,&deleted));
        assert(!previews && joins==1);
        /* a roster that is known but holds no one: joined at once too */
        reset(_multiplayer_mode_server_browser);
        ready_game=(struct advertised_game){.live=1, .open=1, .valid=1};
        deleted=0;
        assert(prejoin_open_or_join(&screen,0,&ready_game,lobby_browser.roster,0,&deleted));
        assert(!previews && joins==1);
    }
    puts("join warning: row/Join, confirm once, cancel, capacity, password order, stale/reordered games, pre-join only with players, Direct Link, Xbox screen without JOIN, FILTERS round trip passed");
}
'''
    program = harness.replace('/* STATE */', state).replace('/* PRODUCTION */', production)
    probe, binary = tmp_path / 'join_warning.c', tmp_path / 'join_warning'
    probe.write_text(program)
    cc.build([probe], output=binary, std='c11', extra_warnings=True, options=['-iquote', ROOT / 'port/linux/src',
             '-iquote', ROOT / 'port/linux/include'], port_stubs=True)
    subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='join-warning-') as temporary:
        test_join_warning(Path(temporary))
