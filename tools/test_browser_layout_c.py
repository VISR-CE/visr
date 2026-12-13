"""Compile browser filtering, map lookup, and controller focus paths in isolation."""

from pathlib import Path
import subprocess
import tempfile

from probekit import cc, source as probe_source
from test_network_discovery import function


ROOT = Path(__file__).resolve().parents[1]


def test_browser_layout_c_filters_counts_and_target(tmp_path):
    source = (ROOT / "port/linux/game/menu_functions.c").read_text()
    sorting_start = source.index("static struct\n", source.index("#define BROWSER_SORT_KEY_LENGTH"))
    sorting = function(source[sorting_start:], "static struct\n") + " browser_sorting;"
    signatures = (
        "static wchar_t const *game_type_name(",
        "static void game_kind_type_text(",
        "static void browser_listing_type_text(",
        "static boolean browser_listing_cooperative(",
        "static short browser_join_block(",
        "static void browser_join_block_text(",
        "static boolean browser_listing_can_join(",
        "static boolean browser_listing_other_filters(",
        "static boolean browser_listing_in_chip(",
        "static boolean browser_listing_shown(",
        "static int browser_key_compare(",
        "static int browser_order_compare(",
        "static short browser_filter_and_sort(",
        "static long browser_target_fps(",
    )
    join_enum = source[source.index("enum\n{\n\t_browser_join_ok"):]
    join_enum = join_enum[:join_enum.index("};") + 3]
    production = join_enum + "\n".join(function(source, signature) for signature in signatures)
    harness = r'''
#define HALO_IOS 1
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include "p2p.h"
#include "halo_network_content.h"
#include "halo_network_version.h"
#include "halo_network_join.h"
int delta_legacy_joinable(unsigned version) { (void)version; return 0; }
typedef int boolean;
#define FALSE 0
#define TRUE 1
#define LOBBY_BROWSER_GAMES 16
#define BROWSER_SORT_KEY_LENGTH 48
#define ROW_TEXT_LENGTH 128
#define ustrncpy wcsncpy
#define PIN(v, lo, hi) ((v) < (lo) ? (lo) : (v) > (hi) ? (hi) : (v))
/* the engine's formatter: %s is a wide string (the host's swprintf takes %ls for that) */
static int usnprintf(wchar_t *out, size_t size, wchar_t const *format, ...)
{
    wchar_t fixed[256]; size_t n = 0; va_list arguments; int result;
    for (wchar_t const *scan = format; *scan && n < 250; scan++)
    {
        fixed[n++] = *scan;
        if (*scan == L'%' && scan[1] == L's') fixed[n++] = L'l';
    }
    fixed[n] = 0;
    va_start(arguments, format); result = vswprintf(out, size, fixed, arguments); va_end(arguments);
    return result;
}
static wchar_t const *const engine_names[] = { L"", L"CTF", L"SLAYER", L"ODDBALL", L"KING OF THE HILL", L"RACE" };
enum { _browser_sort_players, _browser_sort_name, _browser_sort_map, _browser_sort_game };
static struct { short chip_counts[3]; } lobby_browser;
static int show_full=1, show_locked=1, show_unjoinable=0, online=1;
static char const *game_type="all", *frame_rate="auto";
static char const *base_rate="30";   /* the predictable/in-force value: must never be read for the target */
static int display_refresh=0;
static int host_sdl_display_target_fps(void) { return display_refresh; }
static int config_variable_string(char const *key, char *text, size_t size)
{
    assert(!strcmp(key,"display.frame_rate")); snprintf(text,size,"%s",frame_rate); return 1;
}
/* fake: serves the browser filters the probe sets per case */
static int config_boolean(char const *key)
{
    if (!strcmp(key,"network.online")) return online;
    if (!strcmp(key,"network.browser_show_full")) return show_full;
    if (!strcmp(key,"network.browser_show_locked")) return show_locked;
    assert(!strcmp(key,"network.browser_show_unjoinable")); return show_unjoinable;
}
/* fake: serves the frame rate and game type the probe sets per case */
static char const *config_string(char const *key)
{
    if (!strcmp(key,"display.frame_rate")) return base_rate;
    assert(!strcmp(key,"network.browser_games")); return game_type;
}
static short sort_mode = _browser_sort_players;
static short browser_sort(void) { return sort_mode; }
static void text_to_wide(char const *text, wchar_t *out, short size)
{
    short i = 0;
    for (; text[i] && i < size - 1; i++) out[i] = (unsigned char)text[i];
    out[i] = 0;
}
static void map_display_name(char const *name, wchar_t *out)
{
    (void)name; (void)out; assert(0);
}
/* SORTING */
/* PRODUCTION */
static struct p2p_listing listing(unsigned engine, unsigned players)
{
    struct p2p_listing g={0};
    g.engine_type=engine; g.player_count=players; g.maximum_player_count=16;
    g.open=1;
    return g;
}
static void counts(char const *type, short shown, short all, short multiplayer, short coop)
{
    struct p2p_listing games[7]; short hidden;
    games[0]=listing(0,2); games[1]=listing(2,8); games[2]=listing(1,4);
    games[3]=listing(0,1); games[3].locked=1;
    games[4]=listing(2,16);
    games[5]=listing(0,3); games[5].failed=1;
    games[6]=listing(2,7); games[6].kind=1;
    game_type=type;
    assert(browser_filter_and_sort(games,7,&hidden)==shown);
    /* only the selected chip's games count as hidden: the other chips' games are not hidden by a filter */
    assert(hidden==(!strcmp(type,"all")?7:!strcmp(type,"coop")?3:4)-shown);
    assert(lobby_browser.chip_counts[0]==all);
    assert(lobby_browser.chip_counts[1]==multiplayer);
    assert(lobby_browser.chip_counts[2]==coop);
    for (int i=0;i<shown;i++) assert(browser_listing_shown(&games[i]));
    for (int i=1;i<shown;i++)
        assert(browser_listing_can_join(&games[i-1]) || !browser_listing_can_join(&games[i]));
}
int main(void)
{
    struct p2p_listing g=listing(2,4);
    /* Defaults retain full/password games and hide every incompatible reason. */
    assert(browser_listing_other_filters(&g) && browser_listing_shown(&g));
    assert(browser_listing_can_join(&g) && !browser_listing_cooperative(&g));
    g.engine_type=0; assert(browser_listing_cooperative(&g));
    game_type="multiplayer"; assert(!browser_listing_shown(&g));
    game_type="coop"; assert(browser_listing_shown(&g));
    g.engine_type=2; assert(!browser_listing_shown(&g));
    game_type=NULL; assert(browser_listing_shown(&g));
    game_type="all";
    g.locked=1; assert(browser_listing_shown(&g));
    show_locked=0; assert(!browser_listing_other_filters(&g));
    show_locked=1; g.locked=0;
    g.player_count=16; assert(browser_listing_other_filters(&g));
    show_full=0; assert(!browser_listing_other_filters(&g));
    g.player_count=17; assert(!browser_listing_other_filters(&g));
    g.maximum_player_count=0; assert(browser_listing_other_filters(&g));
    g.open=0; assert(!browser_listing_other_filters(&g));
    show_full=1; assert(browser_listing_other_filters(&g));
    g=listing(2,4);
    g.network_version=HALO_PORT_NETWORK_VERSION + 20; assert(!browser_listing_can_join(&g) && !browser_listing_shown(&g));
    show_unjoinable=1; assert(browser_listing_shown(&g));
    show_unjoinable=0; g.network_version=0; g.failed=1;
    assert(!browser_listing_can_join(&g) && !browser_listing_shown(&g));
    g.failed=0;
    /* one reason for every consumer: its order, and its words (the panel leaves a version to the network pill) */
    {
        wchar_t words[128];
        g=listing(2,4); g.open=1; g.failed=0; online=1;
        assert(browser_join_block(&g)==_browser_join_ok);
        g.open=0; assert(browser_join_block(&g)==_browser_join_full);
        browser_join_block_text(&g,_browser_join_full,words,128); assert(!wcscmp(words,L"This game is full or starting."));
        g.open=1; g.failed=1; assert(browser_join_block(&g)==_browser_join_failed);
        browser_join_block_text(&g,_browser_join_failed,words,128); assert(!wcscmp(words,L"Couldn't reach this game."));
        online=0; assert(browser_join_block(&g)==_browser_join_offline);
        g.network_version=HALO_PORT_NETWORK_VERSION + 20; assert(browser_join_block(&g)==_browser_join_version);
        browser_join_block_text(&g,_browser_join_version,words,128); assert(!wcscmp(words,L"Not compatible with this network version."));
        /* one explainer, from the game's real reason, tested from its own facts (its version, its kind), never
           from a flag: a kind this build does not play is not a network version problem, and a version this
           build joins never yields the version text */
        g=listing(2,4); g.network_version=HALO_PORT_NETWORK_VERSION; g.kind=3;
        assert(browser_join_block(&g)==_browser_join_kind);
        browser_join_block_text(&g,_browser_join_kind,words,128); assert(!wcscmp(words,L"Gun Game is not supported by VISR."));
        for (unsigned k=1;k<=3;k++) {
            g.kind=k; assert(browser_join_block(&g)==_browser_join_kind);
            browser_join_block_text(&g,_browser_join_kind,words,128); assert(wcsstr(words,L"not supported by VISR"));
            assert(wcscmp(words,L"Not compatible with this network version."));
        }
        g.kind=0x80; assert(browser_join_block(&g)==_browser_join_kind);
        /* the type text (row, panel header and sort key read it): the kind's name over the host's variant name, the host's name otherwise */
        {
            wchar_t type[64];
            snprintf(g.gametype,sizeof(g.gametype),"Team Slayer");
            for (unsigned k=1;k<=3;k++) {
                g.kind=k; browser_listing_type_text(&g,type,64);
                assert(!wcscmp(type,k==1?L"SWAT":k==2?L"Infection":L"Gun Game"));
            }
            g.kind=0x80; browser_listing_type_text(&g,type,64); assert(!wcscmp(type,L"Hardcore"));
            g.kind=0; browser_listing_type_text(&g,type,64); assert(!wcscmp(type,L"Team Slayer"));
        }
        /* a kind this build plays, on a version it joins: not the version's words */
        g.kind=0; assert(browser_join_block(&g)!=_browser_join_version);
        /* both at once: the version outranks the kind (nothing about a game on another contract can be trusted) */
        g.network_version=HALO_PORT_NETWORK_VERSION + 20; g.kind=3; assert(browser_join_block(&g)==_browser_join_version);
        g.network_version=HALO_PORT_NETWORK_VERSION; g.kind=3; assert(browser_join_block(&g)==_browser_join_kind);
        g.kind=0;
        online=1; g=listing(2,4); 
    }
    unsigned const unsupported[]={1,2,3,4,0x80,0xff};
    for (unsigned i=0;i<sizeof(unsupported)/sizeof(unsupported[0]);i++)
    {
        g.kind=unsupported[i]; assert(!browser_listing_can_join(&g));
        assert(!browser_listing_shown(&g));
        show_unjoinable=1; assert(browser_listing_shown(&g)); show_unjoinable=0;
    }
    /* A chip counts its prospective results, independently of the chosen type. */
    counts("all",5,5,3,2); counts("coop",2,5,3,2); counts("multiplayer",3,5,3,2);
    show_full=show_locked=0;
    counts("all",3,3,2,1); counts("coop",1,3,2,1); counts("multiplayer",2,3,2,1);
    show_unjoinable=1;
    counts("all",5,5,3,2); counts("coop",2,5,3,2); counts("multiplayer",3,5,3,2);
    /* Sorting by GAME orders by the engine's type name (the sort key is the engine's, never the host's own gametype
       text: a host naming its CTF variant "ZZZ" still sorts under CTF), and a listed kind by its capitals */
    {
        struct p2p_listing by[4]; short seen=-1;
        by[0]=listing(3,1); by[1]=listing(1,1); by[2]=listing(2,1); by[3]=listing(2,1);
        snprintf(by[1].gametype,sizeof(by[1].gametype),"ZZZ");
        snprintf(by[0].gametype,sizeof(by[0].gametype),"AAA");
        by[3].kind=1;
        show_unjoinable=1; sort_mode=_browser_sort_game;
        assert(browser_filter_and_sort(by,4,&seen)==4);
        assert(by[0].engine_type==1 && by[1].engine_type==3 && by[2].engine_type==2 && by[2].kind==0 && by[3].kind==1);
        sort_mode=_browser_sort_players; show_unjoinable=0;
    }
    /* the kind table: a title exactly when a reason exists, for every kind byte */
    for (unsigned k=0;k<=255;k++)
    {
        assert((halo_network_kind_reason(k)!=NULL) == (halo_network_kind_title(k)[0]!=0));
        assert((halo_network_kind_reason(k)!=NULL) == (halo_network_kind_label(k)[0]!=0));
    }
    struct p2p_listing empty[1]; short hidden=-1;
    assert(browser_filter_and_sort(empty,0,&hidden)==0 && hidden==0);
    assert(!lobby_browser.chip_counts[0] && !lobby_browser.chip_counts[1] && !lobby_browser.chip_counts[2]);
    /* The target is the profile's variable-workload rate, not the in-force (predictable) one. */
    frame_rate="60"; assert(browser_target_fps()==60);
    char const *rates[]={"30","60","90","120","240","1000"};
    for (unsigned i=0;i<sizeof(rates)/sizeof(rates[0]);i++)
    {
        frame_rate=rates[i]; assert(browser_target_fps()==strtol(rates[i],NULL,10));
    }
    /* "display" and "unlimited" read the display's refresh where known, else 60. */
    char const *open[]={"display","unlimited","auto","","0","29","1001","-60","60fps"};
    for (unsigned i=0;i<sizeof(open)/sizeof(open[0]);i++)
    {
        display_refresh=0; frame_rate=open[i]; assert(browser_target_fps()==60);
        display_refresh=120; assert(browser_target_fps()==120);
        display_refresh=60; assert(browser_target_fps()==60);  /* a 60 Hz display, or 120 Hz halved by Low Power Mode */
        display_refresh=30; assert(browser_target_fps()==30);  /* 60 Hz halved by Low Power Mode */
    }
    display_refresh=0;
    puts("browser layout C: filters, type chips, incompatibility reasons, empty counts, gameplay target FPS passed");
}
'''
    program = harness.replace("/* SORTING */", sorting).replace("/* PRODUCTION */", production)
    probe, binary = tmp_path / "browser_layout_c.c", tmp_path / "browser_layout_c"
    probe.write_text(program)
    cc.build([probe], output=binary, std="c11", extra_warnings=True,
             options=["-iquote", ROOT / "port/linux/src", "-iquote", ROOT / "port/linux/include"], port_stubs=True)
    subprocess.run([str(binary)], check=True)




def test_browser_map_picture_lookup(tmp_path):
    source = (ROOT / "port/linux/game/menu_functions.c").read_text()
    production = "\n".join(function(source, signature) for signature in (
        "static char const *scenario_name(", "static short campaign_level_of(",
        "static void lobby_map_show(struct widget_instance *description, char const *map_name)\n{"))
    harness = r'''
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
void platform_log(char const *format, ...);
#define NONE -1
#define NUMBER_OF_SINGLE_PLAYER_LEVELS 2
#define _stricmp strcasecmp
struct widget_instance {
    int visible;
    struct { short current_frame_index; } animation;
    struct { struct { short string_list_index; } text_box; } parameters;
};
static struct widget_instance mp, sp, mp_name, sp_name;
static char const *const maps[]={"levels\\test\\bloodgulch\\bloodgulch", "levels\\test\\damnation\\damnation"};
static char const *main_get_solo_level_name(short level) {
    return level ? "levels\\b30\\b30" : "levels\\a10\\a10";
}
static int custom_edition_level_name(char const *name) { return !strncmp(name,"custom_maps",11); }
static short custom_edition_maps_display_index(char const *name) {
    return !strcmp(name,"custom_maps\\example") ? 32 : NONE;
}
static short ui_widget_port_multiplayer_maps(char const *const **names, void *unused) {
    (void)unused; *names=maps; return 2;
}
static short xbox_multiplayer_map_count(short count) { return count; }
static struct widget_instance *named(struct widget_instance *parent, char const *name, int unused) {
    (void)parent; (void)unused;
    return !strcmp(name,"lobby_map_pic") ? &mp : !strcmp(name,"replay_level_right_pic") ? &sp :
        !strcmp(name,"lobby_map_name") ? &mp_name : &sp_name;
}
static void visible_set(struct widget_instance *widget,int visible) { widget->visible=visible; }
/* PRODUCTION */
int main(void) {
    char const *bloodgulch[]={"bloodgulch","BloodGulch","levels\\test\\bloodgulch\\bloodgulch",
        "levels/test/bloodgulch/bloodgulch"};
    for (unsigned i=0;i<sizeof(bloodgulch)/sizeof(*bloodgulch);i++) {
        lobby_map_show(&mp,bloodgulch[i]);
        assert(mp.visible && !sp.visible && mp.animation.current_frame_index==0);
    }
    lobby_map_show(&mp,"damnation"); assert(mp.animation.current_frame_index==1);
    lobby_map_show(&mp,"unknown"); assert(mp.animation.current_frame_index==19);
    lobby_map_show(&mp,"b30"); assert(!mp.visible && sp.visible && sp.animation.current_frame_index==1);
    lobby_map_show(&mp,"levels/a10/a10"); assert(!mp.visible && sp.visible && sp.animation.current_frame_index==0);
    lobby_map_show(&mp,"custom_maps\\example"); assert(mp.visible && !sp.visible && mp.animation.current_frame_index==32);
    lobby_map_show(&mp,"custom_maps\\a10"); assert(mp.visible && !sp.visible && mp.animation.current_frame_index==19);
    lobby_map_show(&mp,"custom_maps\\bloodgulch"); assert(mp.visible && !sp.visible && mp.animation.current_frame_index==19);
}
'''
    _compile_probe(tmp_path, "browser_map_picture", harness.replace("/* PRODUCTION */", production))


def _compile_probe(tmp_path, name, program):
    probe, binary = tmp_path / (name + ".c"), tmp_path / name
    probe.write_text(program)
    cc.build([probe], output=binary, std="c11", extra_warnings=True, port_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_browser_controller_navigation(tmp_path):
    """The browser on the shared chip row (LAYOUTS.md "chip row"): Up from the top game reaches the selected type tab,
    Down from the chips the chosen game, A on a tab chooses its games once (A on the selected one does nothing and
    the bar shows no SELECT), the counts are clamped to what the chip is measured for, and nothing is found by name:
    the harness's chips and panels carry the menus' data (halo_menu_meta.h), not the names the generator gives them."""
    text = (ROOT / "port/linux/game/menu_functions.c").read_text()
    signatures = (
        "static void focus_child(struct widget_instance *parent, struct widget_instance *child)\n{",
        "static void focus_chain(struct widget_instance *widget)\n{",
        "static short browser_row_index(",
        "static void lobby_browser_focus_row(",
        "static short lobby_browser_rows(",
        "static boolean browser_row_chosen(short row_index)\n{",
        "static void browser_focus(",
        "static void join_press_post(",
        "static void browser_ready_post(",
        "static void browser_first_game_focus(",
        "static boolean browser_rows_navigation(",
    )
    path = ROOT / "port/linux/game/menu_functions.c"
    chips, browser = probe_source.region(path, "chip rows"), probe_source.region(path, "browser panels")
    tabs = probe_source.region(path, "browser tabs").replace(
        "static void lobby_map_show(struct widget_instance *description, char const *map_name);", "")
    tabs += "\n" + probe_source.function(path, "browser_chip_chosen") + "\n" + probe_source.function(path, "browser_chip_content_focus")
    production = "\n".join([function(text, signature) for signature in signatures[:5]] + [chips, browser, tabs] +
                           [function(text, signature) for signature in signatures[5:]])
    harness = r"""
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include "halo_ui_chip_row.h"
typedef int boolean;
#define TRUE 1
#define FALSE 0
/* FOCUS KINDS */
static int ui_widget_port_draws_focus(enum halo_menu_focus_item kind, int focused) { (void)kind; return focused; } /* fake: a controller's (the touch rule is tools/test_chip_rows.py's) */
struct widget_instance;
static int ui_widget_list_draws_focus(struct widget_instance *list, int focused) { (void)list; return focused; } /* fake: the same controller rule, asked by a list */
#define NONE -1
#define MAX(a,b) ((a)>(b)?(a):(b))
#define MIN(a,b) ((a)<(b)?(a):(b))
#define PIN(x,a,b) MIN(MAX(x,a),b)
#define NUMBEROF(a) ((int)(sizeof(a)/sizeof((a)[0])))
#define BROWSER_ROWS 15
#define ROW_TEXT_LENGTH 256
#define BUTTON_A 7
#define SOUND_FORWARD 2
#define ustrncmp wcsncmp
struct widget_instance {
    char const *name;
    long definition_tag_index;
    struct widget_instance *parent,*child,*next,*focused_child;
    struct { struct { short selected_index; } list; } parameters;
    boolean visible,disabled;
    int type;
    short horizontal_offset;
    struct { short current_frame_index; } animation;
    wchar_t text[64];
};
/* CHIP KINDS */
/* META STRUCT */
/* the menus' data for the harness's tags: 10 the chips (Down to 11, the list), 12 the detail panel, 20-22 the type
tabs, 23 FILTER, 1-8 a counted chip's parts (each tag its enum halo_menu_chip_part) */
static struct halo_menu_meta const *pc_menu_meta(long tag)
{
    static struct halo_menu_meta metas[32];
    for (int i=0;i<32;i++) metas[i].chip_row=NONE;
    metas[10].chip_row=11; metas[12].panel=HALO_MENU_PANEL_DETAIL;
    for (int i=20;i<23;i++) metas[i].chip=HALO_MENU_CHIP_TAB;
    metas[23].chip=HALO_MENU_CHIP_ACTION;
    for (int i=HALO_MENU_CHIP_PART_CAPTION;i<=HALO_MENU_CHIP_PART_VALUE_SELECTED;i++) metas[i].chip_part=(unsigned char)i;
    return &metas[tag>=0 && tag<32 ? tag : 0];
}
static wchar_t const *pc_menu_widget_text(long tag) { (void)tag; return L"CAP"; } /* fake: every caption */
static void platform_log(char const *format, ...) { (void)format; assert(!"a chip row's invariants hold"); } /* fake: any log is a broken invariant */
static struct { short count,chosen,first,controller,chip_counts[3]; void *games; } lobby_browser;
static struct widget_instance *expected_post_row;
static short expected_post_controller;
static int posts, writes, sounds;
static char config_value[32]="all";
static struct widget_instance *screen_of(struct widget_instance *w)
{
    while (w->parent) w=w->parent;
    return w;
}
static struct widget_instance *named(struct widget_instance *w, char const *name, int unused)
{
    (void)unused;
    if (!w) return NULL;
    if (!strcmp(w->name,name)) return w;
    for (struct widget_instance *child=w->child;child;child=child->next)
    {
        struct widget_instance *result=named(child,name,0);
        if (result) return result;
    }
    return NULL;
}
static void ui_widget_port_post_button(short controller, short button)
{
    struct widget_instance *row=expected_post_row, *parent=row->parent;
    assert(controller==expected_post_controller && button==BUTTON_A);
    for (struct widget_instance *w=row;w->parent;w=w->parent)
        assert(w->parent->focused_child==w);
    assert(parent->parameters.list.selected_index==atoi(row->name+12)-1);
    posts++;
}
static char const *config_string(char const *key) { (void)key; return config_value; } /* fake: what config_write remembered */
static int config_write(char const *key, char const *value) { /* fake: remembers the browser's games */ (void)key; snprintf(config_value,sizeof(config_value),"%s",value); writes++; return 1; }
static short lobby_browser_games_read(void *games) { (void)games; return lobby_browser.count; } /* fake: the probe sets the count */
static void ui_play_audio_feedback_sound(int sound) { (void)sound; sounds++; } /* fake: counts the sounds */
static void text_set(struct widget_instance *widget, wchar_t const *text) { if (widget) wcsncpy(widget->text,text,63); }
static void visible_set(struct widget_instance *widget, boolean visible) { if (widget) widget->visible=visible; }
static void usnprintf(wchar_t *text, int size, wchar_t const *format, ...) {
    va_list arguments; va_start(arguments,format); vswprintf(text,(size_t)size+1,format,arguments); va_end(arguments);
}
/* PRODUCTION */
static void children(struct widget_instance *parent,struct widget_instance *items,int count)
{
    parent->child=items;
    for (int i=0;i<count;i++)
    {
        items[i].parent=parent;
        items[i].next=i+1<count ? &items[i+1] : NULL;
    }
}
static struct widget_instance *leaf_of(struct widget_instance *w) { while (w->focused_child) w=w->focused_child; return w; }
int main(void)
{
    struct widget_instance screen={.name="screen"};
    /* (names the code must not use: none of them is the generator's) */
    struct widget_instance sections[4]={{.name="a",.definition_tag_index=10},{.name="join_game_items_list",.definition_tag_index=11},
        {.name="b",.definition_tag_index=12},{.name="browser_actions"}};
    struct widget_instance chips[4]={{.name="c",.definition_tag_index=20},{.name="d",.definition_tag_index=21},
        {.name="e",.definition_tag_index=22},{.name="f",.definition_tag_index=23}};
    struct widget_instance captions[8];
    struct widget_instance rows[6]={{.name="server_item_1"},{.name="server_item_2"},
        {.name="server_item_3"},{.name="server_item_4"},{.name="server_item_5"},{.name="server_item_6"}};
    struct widget_instance legend[3]={{.name="browser_ip_address",.visible=TRUE},{.name="browser_create_inter",.visible=TRUE},
        {.name="browser_back",.visible=TRUE}};
    memset(captions,0,sizeof(captions));
    children(&screen,sections,4); children(&sections[0],chips,4); children(&sections[1],rows,6);
    children(&sections[3],legend,3);
    for (int i=0;i<4;i++) { captions[2*i].type=captions[2*i+1].type=1; captions[2*i].name=captions[2*i+1].name="g";
        captions[2*i].definition_tag_index=HALO_MENU_CHIP_PART_CAPTION; captions[2*i+1].definition_tag_index=HALO_MENU_CHIP_PART_CAPTION_SELECTED; children(&chips[i],&captions[2*i],2); }
    for (int i=0;i<6;i++) rows[i].visible=TRUE;
    struct widget_instance *list=&sections[1];
    assert(browser_chips(list)==&sections[0] && panel_of(&screen,HALO_MENU_PANEL_DETAIL)==&sections[2]);
    assert(lobby_browser_rows(list)==6);
    focus_chain(&rows[3]);
    assert(list->focused_child==&rows[3] && list->parameters.list.selected_index==3);
    assert(screen.focused_child==list && screen.parameters.list.selected_index==1);
    lobby_browser.count=9; lobby_browser.first=0; lobby_browser.chosen=3;
    browser_c_controls_update(list);   /* (binds the chips, as every frame does) */
    browser_rows_navigation(&rows[3],TRUE);
    assert(list->focused_child==&rows[4] && lobby_browser.chosen==4);
    focus_chain(&rows[5]); lobby_browser.chosen=5;
    for (int first=1;first<=3;first++)
    {
        browser_rows_navigation(&rows[5],TRUE);
        assert(lobby_browser.first==first && lobby_browser.chosen==first+5);
        assert(list->focused_child==&rows[5] && screen.focused_child==list);
    }
    browser_rows_navigation(&rows[5],TRUE);
    assert(screen.focused_child==list && list->focused_child==&rows[5]);
    assert(lobby_browser.first==3 && lobby_browser.chosen==8);
    focus_chain(&rows[0]);
    for (int first=2;first>=0;first--)
    {
        browser_rows_navigation(&rows[0],FALSE);
        assert(lobby_browser.first==first && lobby_browser.chosen==first);
        assert(screen.focused_child==list);
    }
    /* Up from the top game: the selected type tab */
    browser_rows_navigation(&rows[0],FALSE);
    assert(screen.focused_child==&sections[0] && leaf_of(&screen)==&chips[0]);
    lobby_browser.chip_counts[0]=1234; lobby_browser.chip_counts[1]=7;
    browser_c_controls_update(list);
    assert(chips[0].animation.current_frame_index==3);
    assert(chips[1].animation.current_frame_index==0 && chips[2].animation.current_frame_index==0);
    assert(chips[3].animation.current_frame_index==0);
    assert(!wcscmp(captions[0].text,L"CAP") && !wcscmp(captions[1].text,L"CAP") && !wcscmp(captions[2].text,L"CAP"));
    assert(!captions[0].visible && captions[1].visible && captions[2].visible && !captions[3].visible);
    /* A counted tab has, after its two captions, the caption alone in both colors and the count's box: once the count
       is known the tab shows the caption alone and its count beside it (white, blue on the selected tab). */
    {
        struct widget_instance parts[2][5];
        memset(parts,0,sizeof(parts));
        for (int chip=0;chip<2;chip++)
        {
            for (int i=0;i<5;i++) { parts[chip][i].type=1; parts[chip][i].name="g"; parts[chip][i].definition_tag_index=HALO_MENU_CHIP_PART_ALONE+i; }
            captions[2*chip+1].next=&parts[chip][0]; parts[chip][0].next=&parts[chip][1]; parts[chip][1].next=&parts[chip][2];
            parts[chip][0].parent=parts[chip][1].parent=parts[chip][2].parent=&chips[chip];
            children(&parts[chip][2],&parts[chip][3],2);
        }
        browser_c_controls_update(list);
        for (int chip=0;chip<2;chip++)
        {
            struct widget_instance *label=&captions[2*chip], *white=&captions[2*chip+1], *part=parts[chip];
            int selected=chip==0;
            assert(!label->visible && !white->visible);
            assert(part[0].visible==!selected && part[1].visible==selected);
            assert(part[2].visible && part[2].disabled);
            assert(part[3].visible==!selected && part[4].visible==selected);
            assert(!wcscmp(part[3].text,chip ? L"7" : L"999") && !wcscmp(part[4].text,part[3].text));
            assert(!wcscmp(label->text,L"CAP"));
        }
        /* A count not known yet (NONE), or no counts at all: the caption by itself, never a placeholder, and no box */
        lobby_browser.chip_counts[1]=NONE;
        for (int pass=0;pass<2;pass++)
        {
            if (pass) chip_row_update(&sections[0],&browser_chip_state,&browser_chip_owner,NULL);
            else browser_c_controls_update(list);
            for (int chip=pass ? 0 : 1;chip<2;chip++)
            {
                struct widget_instance *label=&captions[2*chip], *white=&captions[2*chip+1], *part=parts[chip];
                int selected=chip==0;
                assert(!wcscmp(label->text,L"CAP") && !wcscmp(white->text,L"CAP") && !wcschr(label->text,L'{'));
                assert(label->visible==!selected && white->visible==selected);
                assert(!part[0].visible && !part[1].visible && !part[2].visible);
            }
        }
        lobby_browser.chip_counts[1]=7;
        captions[1].next=captions[3].next=NULL;
    }
    assert(ui_widget_port_focus_is_selected_tab(&legend[0]));
    for (int i=0;i<4;i++) assert(!ui_widget_port_focus_passes_over(&chips[i]));
    browser_focus(list); /* Rendering must clear the old row's local focus. */
    assert(list->focused_child==NULL);
    for (int i=0;i<6;i++) assert(rows[i].animation.current_frame_index==(i+lobby_browser.first==lobby_browser.chosen && rows[i].visible));
    /* Down from the chips: the chosen game */
    lobby_browser.chosen=2; assert(chip_row_leave(&sections[0]));
    assert(screen.focused_child==list && list->focused_child==&rows[2] && leaf_of(&screen)==&rows[2]);
    browser_c_controls_update(list);
    assert(chips[0].animation.current_frame_index==1);
    assert(!ui_widget_port_focus_is_selected_tab(&legend[0]));
    browser_focus(list); assert(rows[2].animation.current_frame_index==1);
    /* Async completion and its retry must reach the selected row after focus moved away. */
    expected_post_row=&rows[2]; expected_post_controller=lobby_browser.controller=3;
    focus_chain(&chips[1]); browser_ready_post(list);
    assert(posts==1 && screen.focused_child==list && list->focused_child==&rows[2]);
    expected_post_controller=lobby_browser.controller=1;
    focus_chain(&legend[2]); browser_ready_post(list);
    assert(posts==2 && screen.focused_child==list && list->focused_child==&rows[2]);
    list->focused_child=NULL; lobby_browser.chosen=0; expected_post_row=&rows[0];
    focus_chain(&chips[2]); browser_ready_post(list);
    assert(posts==3 && list->focused_child==&rows[0]);
    list->focused_child=NULL; focus_chain(&sections[2]);
    browser_first_game_focus(list);
    assert(leaf_of(&screen)==&rows[0] && screen.focused_child==list);
    browser_focus(list);
    assert(list->focused_child==&rows[0]);
    /* (a player who already moved to the chips keeps them) */
    list->focused_child=NULL; focus_chain(&chips[1]);
    browser_first_game_focus(list);
    assert(screen.focused_child==&sections[0] && list->focused_child==&rows[0]);
    /* A on a type tab chooses its games from the first, once; A on the selected one does nothing */
    lobby_browser.first=2; lobby_browser.chosen=4;
    assert(chip_select(&chips[1]) && writes==1 && sounds==1 && !strcmp(config_value,"multiplayer"));
    assert(lobby_browser.first==0 && lobby_browser.chosen==0 && browser_chip_state.group[0].selected==1);
    browser_c_controls_update(list);
    assert(chips[1].animation.current_frame_index==3 && chips[0].animation.current_frame_index==0);   /* (the focus stays on the tab) */
    assert(chip_select(&chips[1]) && writes==1 && sounds==1);
    /* With no games the chips' Down stays on the chips. */
    lobby_browser.count=0; focus_chain(&chips[0]);
    assert(!chip_row_leave(&sections[0]));
    assert(screen.focused_child==&sections[0] && sections[0].focused_child==&chips[0]);
    (void)chip_row_holding;   /* (the map pickers' and the row events') */
    return 0;
}
"""
    probe, binary = tmp_path / "browser_navigation.c", tmp_path / "browser_navigation"
    header = ROOT / "port/linux/include/halo_menu_meta.h"
    focus_kinds = probe_source.enumeration(header, "HALO_MENU_FOCUS_CHIP")
    chip_kinds = "\n".join(probe_source.enumeration(header, member) for member in
                           ("HALO_MENU_CHIP_TAB", "HALO_MENU_PANEL_DETAIL", "HALO_MENU_CHIP_PART_COUNT_BOX"))
    probe.write_text(harness.replace("/* FOCUS KINDS */", focus_kinds).replace("/* CHIP KINDS */", chip_kinds)
                     .replace("/* META STRUCT */", probe_source.structure(header, "halo_menu_meta"))
                     .replace("/* PRODUCTION */", production))
    cc.build([probe], output=binary, std="c11", extra_warnings=True, port_stubs=True,
             includes=[ROOT / "port/runtime/include"])
    subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="browser-layout-c-") as temporary:
        path = Path(temporary)
        test_browser_layout_c_filters_counts_and_target(path)
        test_browser_map_picture_lookup(path)
        test_browser_controller_navigation(path)


def _png_alpha_column(path, x):
    import struct
    import zlib
    data = path.read_bytes()
    pos, idat, header = 8, b'', None
    while pos < len(data):
        length, kind = struct.unpack('>I4s', data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if kind == b'IHDR':
            header = struct.unpack('>IIBBBBB', body)
        elif kind == b'IDAT':
            idat += body
        pos += 12 + length
    width, height, depth, color, _, _, interlace = header
    assert (depth, color, interlace) == (8, 6, 0), 'expected 8-bit RGBA, not interlaced'
    stride, raw = width * 4, zlib.decompress(idat)
    rows, prev = [], bytearray(stride)
    for y in range(height):
        ft, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - 4] if i >= 4 else 0
            b = prev[i]
            c = prev[i - 4] if i >= 4 else 0
            if ft == 1:
                line[i] = (line[i] + a) & 255
            elif ft == 2:
                line[i] = (line[i] + b) & 255
            elif ft == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif ft == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pred = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 255
        rows.append(line)
        prev = line
    return [row[x * 4 + 3] for row in rows]


def test_browser_screens_use_the_discs_backdrop():
    root = Path(__file__).resolve().parents[1] / 'port/assets/menus/xbox'
    for name in ('main_menu.multiplayer_type_select.join_game.xml', 'main_menu.multiplayer_type_select.join_game.filters.xml'):
        text = (root / name).read_text()
        assert 'bitmap="xbox/bitmaps/gradient"' in text, name
        assert 'xbox/browser/backdrop' not in text and 'filters_backdrop' not in text, name


def test_deferred_error_text_is_copied_not_borrowed():
    """Bug class (the failed-join dialog read a dead stack buffer): the dialog reads the pending text on every
    frame it draws, so display_error_text_deferred must own a copy, as its main-menu twin does."""
    import re
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    source = (root / "source/interface/ui_widget.c").read_text()
    start = source.index("void display_error_text_deferred(")
    function = source[start:source.index("\n}\n", start) + 3]
    compiler = shutil.which("clang") or shutil.which("cc")
    if compiler is None:
        import pytest
        pytest.skip("A C compiler is required")
    program = r'''
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
typedef wchar_t wchar;
#define NONE (-1)
#define NUMBEROF(a) (sizeof(a) / sizeof((a)[0]))
#define VALID_INDEX(i, n) ((i) >= 0 && (i) < (n))
#define MAXIMUM_NUMBER_OF_LOCAL_PLAYERS 4
#define _error_cannot_create_saved_game_file_with_empty_name 7
#define TRUE 1
#define FALSE 0
static struct { struct { int error_code; } deferred_errors[4]; } widget_globals = { { { NONE }, { NONE }, { NONE }, { NONE } } };
static wchar_t const *ui_widget_port_error_pending_text;
static wchar_t *ustrncpy(wchar_t *d, wchar_t const *s, size_t n) { return wcsncpy(d, s, n); }
static void display_error_deferred(int code, short player, int a, int b) { (void)code; (void)player; (void)a; (void)b; }
''' + function + r'''
int main(void)
{
	wchar_t buffer[32];
	wcscpy(buffer, L"Couldn't reach it.");
	display_error_text_deferred(buffer, NONE);
	wcscpy(buffer, L"garbage garbage garbage");
	if (wcscmp(ui_widget_port_error_pending_text, L"Couldn't reach it.")) { fprintf(stderr, "borrowed\n"); return 1; }
	return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="deferred-error-") as temporary:
        path = Path(temporary) / "probe.c"
        path.write_text(program)
        cc.build([path], output=Path(temporary) / "probe", std="c11", extra_warnings=True,
                 relaxed=["unused-function"], port_stubs=True)
        subprocess.run([str(Path(temporary) / "probe")], check=True)


def test_detail_panel_pills_and_connect_line_follow_the_chosen_game(tmp_path):
    """Behavior of `browser_c_detail_update` on a stub widget tree. Bug classes: the pills went missing after the
    empty panel hid them (so every pill is set for every game, whatever came before), and another game's panel
    showed the joining game's connect line (it belongs to the joining game alone)."""
    source = (ROOT / "port/linux/game/menu_functions.c").read_text()
    join_enum = source[source.index("enum\n{\n\t_browser_join_ok"):]
    join_enum = join_enum[:join_enum.index("};") + 3]
    signatures = (
        "static boolean browser_client_join_under_way(void)",
        "static boolean browser_join_under_way(void)",
        "static short browser_join_block(",
        "static void browser_join_block_text(",
        "static wchar_t const *game_type_name(",
        "static void game_kind_type_text(",
        "static void browser_listing_type_text(",
        "static boolean browser_listing_cooperative(",
        "static void browser_listing_subtitle(",
        "static void browser_detail_gametype_set(",
        "static void browser_joint_show(",
        "static void browser_c_detail_update(",
    )
    production = join_enum + "\n".join(function(source, signature) for signature in signatures)
    harness = r'''
#define HALO_IOS 1
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include "p2p.h"
#include "halo_network_content.h"
#include "halo_network_version.h"
#include "halo_network_join.h"
int delta_legacy_joinable(unsigned version) { (void)version; return 0; }
typedef int boolean;
#define FALSE 0
#define TRUE 1
#define NONE (-1)
#define ROW_TEXT_LENGTH 128
#define MENU_BROWSER_ROWS 6
#define NUMBEROF(a) ((short)(sizeof(a) / sizeof((a)[0])))
#define PIN(v, lo, hi) ((v) < (lo) ? (lo) : (v) > (hi) ? (hi) : (v))
static wchar_t const *const engine_names[] = { L"", L"CTF", L"SLAYER", L"ODDBALL", L"KING OF THE HILL", L"RACE" };
#include <stdarg.h>
#define _gamepad_analog_button_a 0
struct widget_instance
{
	char name[40];
	struct widget_instance *parent, *child, *next;
	boolean visible, disabled;
	struct { short current_frame_index; } animation;
	wchar_t text[ROW_TEXT_LENGTH * 2];
};
static struct { short count, chosen, first; boolean joining; unsigned char identifier[6]; char name[P2P_LISTING_NAME_SIZE + 1];
	struct p2p_listing games[4]; } lobby_browser;
static struct widget_instance screen, detail, content, widgets[32];
static short widget_count;
static boolean online = TRUE, dimmed;
enum { _client_state_searching, _client_state_joining };
static short client_state = _client_state_searching;
static void *global_network_game_client_get(void) { return &lobby_browser; }
static short network_game_client_get_state(void *c, short *d) { (void)c; (void)d; return client_state; }
/* the engine's formatter: %s is a wide string (the host's swprintf takes %ls for that) */
static int usnprintf(wchar_t *out, size_t size, wchar_t const *format, ...)
{
	wchar_t fixed[256];
	size_t n = 0;
	va_list arguments;
	int result;

	for (wchar_t const *scan = format; *scan && n < 250; scan++)
	{
		fixed[n++] = *scan;
		if (*scan == L'%' && scan[1] == L's') { fixed[n++] = L'l'; }
	}
	fixed[n] = 0;
	va_start(arguments, format);
	result = vswprintf(out, size, fixed, arguments);
	va_end(arguments);
	return result;
}
static struct widget_instance *add(struct widget_instance *parent, char const *name)
{
	struct widget_instance *w = parent == &screen && !strcmp(name, "browser_detail") ? &detail : &widgets[widget_count++];
	struct widget_instance **tail = &parent->child;

	snprintf(w->name, sizeof(w->name), "%s", name);
	w->parent = parent;
	w->visible = TRUE;
	while (*tail)
		tail = &(*tail)->next;
	*tail = w;
	return w;
}
static struct widget_instance *named(struct widget_instance *w, char const *name, int unused)
{
	(void)unused;
	if (!w) return NULL;
	if (!strcmp(w->name, name)) return w;
	for (struct widget_instance *c = w->child; c; c = c->next) { struct widget_instance *r = named(c, name, 0); if (r) return r; }
	return NULL;
}
static struct widget_instance *screen_of(struct widget_instance *w) { while (w->parent) w = w->parent; return w; }
/* (the screen's panel the menus' data marks panel="detail": the harness's detail) */
/* PANEL KINDS */
static struct widget_instance *panel_of(struct widget_instance *w, enum halo_menu_panel role) { return w == &screen && role == HALO_MENU_PANEL_DETAIL ? &detail : NULL; }
static void visible_set(struct widget_instance *w, int v) { if (w) w->visible = v; }
static void text_set(struct widget_instance *w, wchar_t const *t) { if (w) { wcsncpy(w->text, t, ROW_TEXT_LENGTH * 2 - 1); } }
static void ui_widget_port_text_ellipsize(struct widget_instance *c, wchar_t *t, int n) { (void)c; (void)t; (void)n; }
static char ellipsized[16384];
static void browser_name_set(struct widget_instance *w, wchar_t *t) { if (w) { strncat(ellipsized, w->name, 60); strcat(ellipsized, ";"); } text_set(w, t); }
static void text_to_wide(char const *t, wchar_t *o, short n) { swprintf(o, n, L"%s", t); }
static void map_display_name(char const *m, wchar_t *o) { swprintf(o, 64, L"%s", m); }
static void lobby_map_show(struct widget_instance *d, char const *m) { (void)d; (void)m; }
static void ui_widget_port_bar_dim(struct widget_instance *s, int slot, boolean d) { (void)s; (void)slot; dimmed = d; }
static int config_boolean(char const *k) { return !strcmp(k, "network.online") ? online : 1; } /* fake: online follows the probe, everything else reads on */
static long browser_target_fps(void) { return 60; }
enum p2p_server_kind p2p_listing_server_kind(const struct p2p_listing *g) { (void)g; return P2P_SERVER_PLAYER; }
static boolean player_capacity_marked(long p, long m) { (void)p; (void)m; return FALSE; }
''' + "\n" + production + r'''
static struct widget_instance *pill(char const *name) { return named(&detail, name, 0); }
int main(void)
{
	char const *const leaves[] = { "browser_detail_content", "browser_detail_name", "browser_detail_type",
		"browser_rules_label", "browser_detail_rules", "browser_equipment_label", "browser_detail_equipment",
		"browser_host_label", "browser_detail_host", "browser_connection_status", "browser_detail_big",
		"browser_join_reason", "browser_detail_password", "browser_detail_net", "browser_detail_net_blocked",
		"browser_detail_lock", "lobby_map_pic", "browser_detail_gametype", "browser_detail_scrim" };
	struct widget_instance *list = add(&screen, "join_game_items_list");

	snprintf(screen.name, sizeof(screen.name), "screen");
	snprintf(detail.name, sizeof(detail.name), "browser_detail");
	detail.parent = &screen; screen.child = list; list->next = &detail;
	add(&screen, "browser_list_status"); add(&screen, "browser_list_hint");
	for (int i = 0; i < 6; i++) { char joint[24]; snprintf(joint, sizeof(joint), "browser_joint_%d", i); add(&screen, joint); }
	add(&screen, "browser_joint_none");
	snprintf(content.name, sizeof(content.name), "browser_detail_content");
	content.parent = &detail; detail.child = &content;
	for (unsigned i = 1; i < NUMBEROF(leaves); i++) add(&content, leaves[i]);

	for (int i = 0; i < 4; i++) { lobby_browser.games[i].network_version = HALO_PORT_NETWORK_VERSION; lobby_browser.games[i].open = 1; }
	lobby_browser.count = 4;
	lobby_browser.games[0].engine_type = 2;
	lobby_browser.games[1].locked = 1; lobby_browser.games[1].engine_type = 2;
	lobby_browser.games[2].network_version = HALO_PORT_NETWORK_VERSION + 20;
	lobby_browser.games[3].engine_type = 2;
	for (int i = 0; i < 4; i++) lobby_browser.games[i].identifier[0] = (unsigned char)(i + 1);

	/* no game chosen: everything hidden; then a game chosen must show its pills again */
	lobby_browser.chosen = NONE;
	browser_c_detail_update(list, L"");
	assert(!detail.visible && !pill("browser_detail_password")->visible);
	assert(!pill("browser_detail_scrim")->visible);
	assert(named(&screen, "browser_joint_none", 0)->visible); /* no game: the panel's outline alone */
	assert(!named(&screen, "browser_joint_0", 0)->visible && !named(&screen, "browser_joint_5", 0)->visible);
	lobby_browser.chosen = 0;
	ellipsized[0] = 0;
	browser_c_detail_update(list, L"");
	/* the network version's pill shows for every game, a compatible one without a password too (blue), and grays for a
	   game this build cannot join (the third: a newer network version) */
	assert(pill("browser_detail_net")->visible && !pill("browser_detail_net_blocked")->visible);
	assert(wcsstr(pill("browser_detail_net")->text, L"NET v") && pill("browser_detail_net")->animation.current_frame_index == 0);
	assert(!pill("browser_detail_password")->visible);
	lobby_browser.chosen = 2;
	browser_c_detail_update(list, L"");
	assert(pill("browser_detail_net_blocked")->visible && pill("browser_detail_net")->animation.current_frame_index == 1);
	assert(wcsstr(pill("browser_detail_net_blocked")->text, L"NET v"));
	/* class: the panel's reason and header come from the listing's own facts, as its row does. A Gun Game on a
	   network version this build joins reads as a Gun Game that VISR does not play (never "Slayer", never a
	   version problem); and its type reads as the kind in the panel header, whatever the host called the variant
	   ("Team Slayer") and whatever engine is under it. */
	lobby_browser.games[3].kind = 3; 
	snprintf(lobby_browser.games[3].gametype, sizeof(lobby_browser.games[3].gametype), "Team Slayer");
	lobby_browser.chosen = 3;
	browser_c_detail_update(list, L"");
	assert(!wcscmp(pill("browser_detail_type")->text, L"Gun Game \u00b7 "));
	assert(pill("browser_join_reason")->visible && !wcscmp(pill("browser_join_reason")->text, L"Gun Game is not supported by VISR."));
	lobby_browser.games[3].kind = 0; 
	snprintf(lobby_browser.games[3].gametype, sizeof(lobby_browser.games[3].gametype), "Slayer");
	browser_c_detail_update(list, L"");
	assert(!wcscmp(pill("browser_detail_type")->text, L"Slayer \u00b7 ") && !pill("browser_join_reason")->visible);
	lobby_browser.chosen = 2;
	browser_c_detail_update(list, L"");
	assert(!wcscmp(pill("browser_join_reason")->text, L"Not compatible with this network version."));
	lobby_browser.chosen = 0;
	browser_c_detail_update(list, L"");
	/* the chosen game's tab and the panel are one outline: exactly the chosen visible row's joint shows, also when the list is scrolled */
	{
		static char const *const joints[] = { "browser_joint_0", "browser_joint_1", "browser_joint_2", "browser_joint_3",
			"browser_joint_4", "browser_joint_5", "browser_joint_none" };
		short shown = 0, which = -1;

		for (int i = 0; i < 7; i++) if (named(&screen, joints[i], 0)->visible) { shown++; which = (short)i; }
		assert(shown == 1 && which == 0);
		lobby_browser.first = 0; lobby_browser.chosen = 3;
		browser_c_detail_update(list, L"");
		shown = 0; which = -1;
		for (int i = 0; i < 7; i++) if (named(&screen, joints[i], 0)->visible) { shown++; which = (short)i; }
		assert(shown == 1 && which == 3);
		lobby_browser.chosen = 0;
		browser_c_detail_update(list, L"");
	}
	/* the name and the gametype line are laid over the scrim, so both go through the ellipsizing setter (a long
	   server name or a long map name is cut to the width of the band, not drawn past it) and the scrim shows */
	assert(strstr(ellipsized, "browser_detail_name;") && strstr(ellipsized, "browser_detail_type;"));
	assert(pill("browser_detail_scrim")->visible);
	assert(detail.visible && !pill("browser_detail_password")->visible && !pill("browser_detail_lock")->visible);
	assert(!pill("browser_join_reason")->visible && !dimmed);
	/* a password game: the pill and its lock */
	lobby_browser.chosen = 1; browser_c_detail_update(list, L"");
	assert(pill("browser_detail_password")->visible && pill("browser_detail_lock")->visible);
	/* a game on a version this build cannot join: ONE explainer (the version's), the join action dimmed, and no
	   password pill left behind */
	lobby_browser.chosen = 2; browser_c_detail_update(list, L"");
	assert(pill("browser_join_reason")->visible && !wcscmp(pill("browser_join_reason")->text, L"Not compatible with this network version."));
	assert(!pill("browser_detail_password")->visible && dimmed);
	/* an unsupported kind on a version it joins: the kind's explainer, whether or not the listing also reads unjoinable */
	lobby_browser.games[2].kind = 1; lobby_browser.games[2].network_version = HALO_PORT_NETWORK_VERSION;
	lobby_browser.chosen = 2; browser_c_detail_update(list, L"");
	assert(!wcscmp(pill("browser_join_reason")->text, L"SWAT rules are not supported by VISR."));
	lobby_browser.games[2].kind = 0; lobby_browser.games[2].network_version = HALO_PORT_NETWORK_VERSION + 20;
	/* and back to a joinable one: nothing is left behind */
	lobby_browser.chosen = 3; browser_c_detail_update(list, L"");
	assert(!pill("browser_join_reason")->visible && !dimmed);

	/* a join the client itself has under way (started by an invite, say): JOIN is as busy as for the browser's own */
	client_state = _client_state_joining;
	lobby_browser.chosen = 3; browser_c_detail_update(list, L"");
	assert(dimmed);
	client_state = _client_state_searching;
	lobby_browser.chosen = 3; browser_c_detail_update(list, L"");
	assert(!dimmed);

	/* joining game 0: its panel carries the connect line; another chosen game's does not */
	lobby_browser.joining = TRUE; lobby_browser.identifier[0] = 1; snprintf(lobby_browser.name, sizeof(lobby_browser.name), "ALPHA");
	lobby_browser.chosen = 0; browser_c_detail_update(list, L"");
	assert(pill("browser_connection_status")->visible && !wcscmp(pill("browser_connection_status")->text, L"Connecting to ALPHA..."));
	assert(dimmed);
	lobby_browser.chosen = 3; browser_c_detail_update(list, L"");
	assert(!pill("browser_connection_status")->visible);
	puts("browser detail pills and connect line passed");
	return 0;
}
'''
    probe, binary = tmp_path / "detail.c", tmp_path / "detail"
    panel_kinds = probe_source.enumeration(ROOT / "port/linux/include/halo_menu_meta.h", "HALO_MENU_PANEL_DETAIL")
    probe.write_text(harness.replace("/* PANEL KINDS */", panel_kinds))
    cc.build([probe], output=binary, std="c11", extra_warnings=True, relaxed=["unused-function"],
             options=["-iquote", ROOT / "port/linux/src", "-iquote", ROOT / "port/linux/include"], port_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_the_browser_asks_the_join_guard_before_it_starts_a_join():
    """Bug class (the join-reentry crash): a second JOIN while one is under way reached the join assertion. Every
    path of the browser that starts a join asks `network_game_client_can_initiate_join` first and ignores the request
    when it says no, and what is shown as busy follows the client's state, not only the browser's own flag."""
    source = (ROOT / "port/linux/game/menu_functions.c").read_text()
    select = function(source, "static boolean lobby_browser_select(struct widget_instance *widget, short controller, short row,\n\tboolean *widget_deleted, boolean confirmed)\n{")
    assert select.index("network_game_client_can_initiate_join(") < select.index("prejoin_open_or_join(")
    assert "browser_join_under_way()" in select
    opener = function(source, "static boolean prejoin_open_or_join(")
    assert "ui_widget_port_join(" in opener, "the browser's join goes through the single pre-join opener"
    update = function(source, "static void lobby_browser_update(struct widget_instance *list)\n{")
    assert "!browser_client_join_under_way()" in update, "no failure dialog over a join the client has under way"
