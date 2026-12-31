"""Run the list-and-detail component (`list_detail_*` in menu_functions.c) through a probe, once for every kind the
generator lays out: the probe's kind takes that kind's list, tabs, rows and joined outlines as the generator declares
them and supplies hooks of its own, so what is checked is the component's part of every screen of the kind (its window,
its focus, its tabs and their counts, and its joined outline)."""

from pathlib import Path
import subprocess

import pytest

import menu_geometry
from probekit import cc
from probekit import source as probe_source

MENU = "port/linux/game/menu_functions.c"
ROOT = Path(__file__).resolve().parents[1]

HARNESS = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define SOUND_FORWARD 1
#define MAX(a,b) ((a)>(b)?(a):(b))
#define MIN(a,b) ((a)<(b)?(a):(b))
#define PIN(x,a,b) MIN(MAX(x,a),b)
#define NUMBEROF(a) ((int)(sizeof(a)/sizeof((a)[0])))
#define LIST_DETAIL_MAXIMUM_ROWS 15
#define ROW_TEXT_LENGTH 256
#define ustrncmp wcsncmp
/* HEADERS */
#include "halo_ui_chip_row.h"
/* KEPT */
struct widget_instance {
    char const *name;
    long definition_tag_index;
    struct widget_instance *parent,*child,*next,*focused_child;
    struct { struct { short selected_index; } list; } parameters;
    boolean visible,disabled;
    int type;
    struct { short current_frame_index; } animation;
    wchar_t text[64];
};
/* META ENUMS */
/* fakes: what a deleted widget is also let go from, none of it on this screen */
static struct { struct widget_instance *grid_list; } map_list;
static struct { struct widget_instance *row; } text_field;
static void text_field_end(boolean keep) { (void)keep; }
static int ui_widget_port_draws_focus(enum halo_menu_focus_item kind, int focused) { (void)kind; return focused; } /* fake: a controller's */
struct halo_menu_meta { long chip_row; unsigned char chip, chip_group, chip_part, panel; };
/* the menus' data for the probe's tags: 1 to 7 a tab's parts (their chip_part), 10 the chip row (Down to 11, the list),
20 and up the tabs, 30 its action */
enum { TAG_CHIPS = 10, TAG_LIST = 11, TAG_TAB = 20, TAG_ACTION = 30 };
static struct halo_menu_meta const *pc_menu_meta(long tag)
{
    static struct halo_menu_meta metas[32];
    for (int i=0;i<32;i++) { metas[i].chip_row=NONE; metas[i].chip=i>=TAG_TAB && i<TAG_ACTION ? HALO_MENU_CHIP_TAB : i==TAG_ACTION ? HALO_MENU_CHIP_ACTION : HALO_MENU_CHIP_NONE;
        metas[i].chip_part=i>=1 && i<=HALO_MENU_CHIP_PART_VALUE_SELECTED ? (unsigned char)i : HALO_MENU_CHIP_PART_NONE; }
    metas[TAG_CHIPS].chip_row=TAG_LIST;
    return &metas[tag>=0 && tag<32 ? tag : 0];
}
static wchar_t const *pc_menu_widget_text(long tag) { return tag == TAG_ACTION ? L"ACTION" : L"CAP"; } /* fake: a plain caption on every tab, each with a count */
static void platform_log(char const *format, ...) { (void)format; assert(!"a chip row's invariants hold"); } /* fake: any log is a broken invariant */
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
static char const *tab_value = "";
static char const *written_setting = "";
static char const *config_string(char const *key) { (void)key; return tab_value; } /* fake: the tab the probe chose */
static void config_write(char const *key, char const *value) { written_setting = key; tab_value = value; } /* fake: the probe reads what a tab wrote */
static void text_set(struct widget_instance *widget, wchar_t const *text) { if (widget) wcsncpy(widget->text,text,63); }
static void visible_set(struct widget_instance *widget, boolean visible) { if (widget) widget->visible=visible; }
static void usnprintf(wchar_t *text, int size, wchar_t const *format, ...)
{
    va_list arguments;
    va_start(arguments, format); vswprintf(text, (size_t)size + 1, format, arguments); va_end(arguments);
}
static void ui_play_audio_feedback_sound(int sound) { (void)sound; }
/* PRODUCTION */

/* the probe's kind: the production table's widgets and tabs, over a list the probe scripts */
static char const *const row_names[] = { ROWS };
static char const *const joint_names[] = { JOINTS };
static char const *const tab_values[] = { TAB_VALUES };
#define TAB_COUNT NUMBEROF(tab_values)
static struct list_detail_state state;
static short entries, kept = NONE; /* how many the read finds, and the entry it keeps chosen (NONE: it keeps none) */
static short filled[LIST_DETAIL_MAXIMUM_ROWS], opened_row, asked_unavailable;
#define WINDOW NUMBEROF(row_names)
static short tab_entries = 7; /* what the read counts for every tab */
static short probe_read(void)
{
    int tab;
    for (tab = 0; tab < LIST_DETAIL_MAXIMUM_TABS; tab++)
        state.tab_counts[tab] = tab_entries;
    if (kept != NONE && kept < entries)
    {
        state.chosen = kept;
        state.first = (short)PIN(state.first, kept - (WINDOW - 1), kept);
    }
    return entries;
}
static void probe_row_fill(struct widget_instance *row, short index)
{
    int place;
    for (place = 0; strcmp(row->name, row_names[place]); place++)
        ;
    filled[place] = index;
}
static boolean probe_row_unavailable(short index) { asked_unavailable = index; return index % 2; }
static unsigned long probe_row_entry(short index) { return 100 + index; }
static void probe_detail(struct widget_instance *list, wchar_t const *status) { (void)list; (void)status; }
static void probe_bar(struct widget_instance *list) { (void)list; }
static void probe_status(wchar_t *status, short length) { (void)length; status[0] = 0; }
static boolean probe_open(struct widget_instance *widget, short controller, short row, boolean *widget_deleted,
    boolean confirmed) { (void)widget; (void)controller; (void)widget_deleted; (void)confirmed; opened_row = row; return TRUE; }
static struct list_detail_kind const kind;
static void probe_tab_chosen(struct widget_instance *row, int group, int tab) { (void)group; list_detail_tab_chosen(&kind, row, tab); }
static boolean probe_content_focus(struct widget_instance *row, struct widget_instance *list) { (void)row; return list_detail_content_focus(&kind, list); }
static struct chip_owner const chip_owner = { probe_tab_chosen, probe_content_focus };
/* (one group of the kind's tabs, all enabled, and one action) */
static struct halo_ui_chip_row chip_state = { 1, { { TAB_COUNT, 0, (1u << TAB_COUNT) - 1 } }, 1, 1u, -1, 0u };
static struct list_detail_kind const kind = {
    .list_name = LIST_NAME, .row_names = row_names, .row_count = NUMBEROF(row_names),
    .chips = &chip_state, .chip_owner = &chip_owner, .tab_setting = "the tab", .tab_values = tab_values,
    .tab_count = TAB_COUNT, .state = &state, .read = probe_read,
    .joint_names = joint_names, .row_fill = probe_row_fill, .row_unavailable = probe_row_unavailable, .row_entry = probe_row_entry,
    .detail = probe_detail, .bar = probe_bar, .open = probe_open, .status = probe_status,
};

/* the screen: the chip row (the tabs, then its action; none of them found by a name), the list (its rows, then a widget
that is not one), the detail panel and the joined outlines; made again by every call, as a screen is when a child
screen closes */
static struct widget_instance screen, sections[3], action, tabs[TAB_COUNT], rows[WINDOW], not_a_row,
    joints[NUMBEROF(joint_names)];
/* a tab's parts, in the menus' order: the caption with its count (blue, white), the caption alone (blue, white), and the
count's box with the count in it (blue, white); each part's tag is its chip_part, so code finds it by role */
static char const *const part_suffixes[] = { "_label", "_white", "_cap", "_capw", "_num", "_numb", "_numc" };
enum { PART_LABEL, PART_WHITE, PART_CAPTION, PART_CAPTION_WHITE, PART_COUNT, PART_VALUE, PART_CHOSEN, PARTS };
static struct widget_instance parts[TAB_COUNT][PARTS];
static char part_names[TAB_COUNT][PARTS][128];
static void adopt(struct widget_instance *parent, struct widget_instance *child)
{
    struct widget_instance **last = &parent->child;
    while (*last) last = &(*last)->next;
    *last = child;
    child->parent = parent;
    child->next = NULL;
    child->visible = TRUE;
}
static struct widget_instance *the_tabs, *the_list;
static void screen_create(void)
{
    int index;
    memset(&screen, 0, sizeof(screen)); memset(sections, 0, sizeof(sections)); memset(tabs, 0, sizeof(tabs));
    memset(rows, 0, sizeof(rows)); memset(joints, 0, sizeof(joints)); memset(&action, 0, sizeof(action));
    memset(&not_a_row, 0, sizeof(not_a_row));
    screen.name = "screen";
    the_tabs = &sections[0]; the_list = &sections[1];
    sections[0].name = "a chip row"; sections[1].name = LIST_NAME; sections[2].name = "detail";
    sections[0].definition_tag_index = TAG_CHIPS; sections[1].definition_tag_index = TAG_LIST;
    for (index = 0; index < 3; index++) adopt(&screen, &sections[index]);
    memset(parts, 0, sizeof(parts));
    for (index = 0; index < TAB_COUNT; index++)
    {
        tabs[index].name = "a tab"; tabs[index].definition_tag_index = TAG_TAB + index; adopt(the_tabs, &tabs[index]);
        for (int part = 0; part < PARTS; part++)
        {
            snprintf(part_names[index][part], sizeof(part_names[index][part]), "part%s", part_suffixes[part]);
            parts[index][part].name = part_names[index][part];
            parts[index][part].type = part == PART_COUNT ? 0 : 1;
            parts[index][part].definition_tag_index = HALO_MENU_CHIP_PART_CAPTION + part;
            adopt(part > PART_COUNT ? &parts[index][PART_COUNT] : &tabs[index], &parts[index][part]);
        }
    }
    action.name = "an action"; action.definition_tag_index = TAG_ACTION; adopt(the_tabs, &action);
    for (index = 0; index < WINDOW; index++) { rows[index].name = row_names[index]; adopt(the_list, &rows[index]); }
    not_a_row.name = "not a row"; adopt(the_list, &not_a_row);
    for (index = 0; index < NUMBEROF(joint_names); index++) { joints[index].name = joint_names[index]; adopt(&screen, &joints[index]); }
    screen.focused_child = &sections[2]; /* (a screen starts on its detail panel) */
}
static int focused_row(void)
{
    assert(screen.focused_child == the_list);
    for (int index = 0; index < WINDOW; index++)
        if (the_list->focused_child == &rows[index])
            return index;
    return NONE;
}
static int shown_rows(void)
{
    int count = 0;
    for (int index = 0; index < WINDOW; index++)
    {
        /* (the rows shown are the window's first ones, each filled from its own entry) */
        assert(!rows[index].visible || (count == index && filled[index] == state.first + index));
        count += rows[index].visible;
    }
    return count;
}
static void update(void)
{
    list_detail_window_update(&kind, the_list);
    list_detail_panels_update(&kind, the_list, L"");
}
/* the chosen entry's row takes the focus, or the tabs while the list is empty (a screen made again, Left from the panel) */
static void to_list(void)
{
    list_detail_tabs_update(&kind, the_list);
    list_detail_detail_left(&kind, the_list);
}
/* A on a tab that is not the selected one (the setting says another), as the chip row answers it */
static void choose(int tab)
{
    tab_value = tab_values[(tab + 1) % TAB_COUNT];
    list_detail_tabs_update(&kind, the_list);
    assert(the_tabs->child == &tabs[0] && chip_select(&tabs[tab]));
}
static int selected_tab(void)
{
    int tab;
    for (tab = 0; tab_value != tab_values[tab]; tab++)
        ;
    return tab;
}
/* the count the first tab's box was written with */
static int drawn_count(void)
{
    int count = NONE;
    swscanf(parts[0][PART_VALUE].text, L"%d", &count);
    return count;
}
static int joint_shown(void)
{
    int shown = NONE;
    for (int index = 0; index < NUMBEROF(joint_names); index++)
        if (joints[index].visible) { assert(shown == NONE); shown = index; }
    return shown;
}

/* a repeatable random number (the same run on every machine) */
static unsigned long random_state;
static int random_below(int limit)
{
    random_state = (random_state * 1103515245u + 12345u) & 0x7fffffffu;
    return (int)((random_state >> 16) % (unsigned)limit);
}
/* what holds after every tick, whatever was pressed and however the list changed before it */
static void invariants_check(void)
{
    int row = NONE, shown = MIN(entries, WINDOW);

    assert(state.count == entries);
    assert(state.first >= 0 && state.first <= MAX(0, entries - WINDOW));
    assert(entries ? state.chosen >= state.first && state.chosen < state.first + shown : state.chosen == 0);
    assert(shown_rows() == shown && joint_shown() != NONE);
    assert(screen.focused_child && screen.focused_child->visible && !screen.focused_child->disabled);
    if (screen.focused_child == the_list)
    {
        row = focused_row();
        if (!entries) /* (emptied under the focus, which waits on its hidden row for the entries to come back) */
            return;
        assert(row != NONE && rows[row].visible && !rows[row].disabled && state.chosen == state.first + row);
        assert(joint_shown() == row);
    }
    else if (screen.focused_child == the_tabs)
        assert(the_tabs->focused_child && the_tabs->focused_child->visible && !the_tabs->focused_child->disabled);
}
/* one input as the screen answers it: to the row focused, else to the tabs */
static void random_input(void)
{
    struct widget_instance *row = screen.focused_child == the_list ? the_list->focused_child : NULL;
    int tab;

    switch (random_below(8))
    {
    case 0: case 1: case 2:
        if (row) list_detail_rows_navigation(&kind, row, TRUE); else chip_row_leave(the_tabs);
        break;
    case 3: case 4:
        if (row) list_detail_rows_navigation(&kind, row, FALSE);
        break;
    case 5:
        tab = random_below(TAB_COUNT);
        if (row) list_detail_rows_tab_step(&kind, row, random_below(2)); else { focus_chain(&tabs[tab]); chip_select(&tabs[tab]); }
        break;
    case 6: /* (A, on a row the last tick showed) */
        opened_row = 0;
        if (row) { list_detail_open(&kind, row, 0, NULL, FALSE); assert(opened_row >= 0 && opened_row < WINDOW); }
        break;
    case 7: /* (a child screen closed, or Left from the panel) */
        if (random_below(2)) { screen_create(); list_detail_initialize(&kind, &screen); }
        else list_detail_detail_left(&kind, the_list);
        break;
    }
}

int main(void)
{
    int step, last;

    assert(WINDOW == MENU_LIST_DETAIL_ROWS && NUMBEROF(joint_names) == WINDOW + 1 && TAB_COUNT >= 2);

    /* a list longer than its window, opened and driven by the component: only the list's rows take focus, and the
    first entry found takes the whole focus once */
    screen_create();
    entries = (short)(WINDOW + 3); last = entries - 1;
    assert(list_detail_rows(&kind, the_list) == WINDOW);
    list_detail_initialize(&kind, &screen);
    assert(not_a_row.disabled && !rows[0].disabled && !rows[WINDOW - 1].disabled);
    list_detail_update(&kind, the_list);
    assert(state.shown && focused_row() == 0 && state.chosen == 0);
    list_detail_update(&kind, the_list);
    update();
    assert(focused_row() == 0 && state.chosen == 0 && state.first == 0 && shown_rows() == WINDOW);
    assert(rows[0].animation.current_frame_index == 1 && rows[1].animation.current_frame_index == 0);

    /* down to the last entry: the focus moves to the window's last row, then the window scrolls; no further */
    for (step = 1; step <= last + 2; step++)
    {
        int entry = MIN(step, last);
        list_detail_rows_navigation(&kind, the_list->focused_child, TRUE);
        update();
        assert(state.chosen == entry && focused_row() == MIN(entry, WINDOW - 1) && state.first == MAX(0, entry - (WINDOW - 1)));
        assert(shown_rows() == WINDOW && rows[focused_row()].animation.current_frame_index == 1);
    }
    /* the entry a row shows is asked about and opened by its place in the window */
    assert(list_detail_row_unavailable(&kind, &rows[1]) == ((state.first + 1) % 2) && asked_unavailable == state.first + 1);
    assert(!list_detail_row_unavailable(&kind, &not_a_row));
    assert(list_detail_row_entry(&kind, &rows[1]) == 100ul + state.first + 1 && !list_detail_row_entry(&kind, &not_a_row));
    list_detail_open(&kind, &rows[2], 0, NULL, FALSE);
    assert(opened_row == 2);
    list_detail_open(&kind, &not_a_row, 0, NULL, TRUE);
    assert(opened_row == NONE);

    /* a screen opened from here and closed: the screen is made again, and the chosen entry's row has the focus in the
    window as it was left */
    screen_create();
    list_detail_rows_fill(&kind, the_list);
    to_list();
    update();
    assert(state.chosen == last && state.first == last - (WINDOW - 1) && focused_row() == WINDOW - 1);

    /* up to the first entry: the focus moves to the window's first row, then the window scrolls; then the selected tab */
    for (step = 1; step <= last; step++)
    {
        int entry = last - step;
        list_detail_rows_navigation(&kind, the_list->focused_child, FALSE);
        update();
        assert(state.chosen == entry && focused_row() == MAX(0, WINDOW - 1 - step));
        assert(state.first == MIN(last - (WINDOW - 1), entry));
    }
    list_detail_rows_navigation(&kind, the_list->focused_child, FALSE);
    assert(screen.focused_child == the_tabs && the_tabs->focused_child == &tabs[0]);
    update();
    assert(tabs[0].animation.current_frame_index >= 2 && tabs[1].animation.current_frame_index < 2);
    assert(the_list->focused_child == NULL && state.chosen == 0);
    /* and back down: the chosen entry's row, as before a button posted to the list while the tabs have the focus */
    assert(chip_row_leave(the_tabs));
    assert(focused_row() == 0);
    focus_chain(&tabs[1]);
    update();
    list_detail_ready_focus(&kind, the_list);
    assert(focused_row() == 0);

    /* a tab chosen writes its value; the list starts from its first entry unless the kind's read keeps one, whose row
    then has the focus */
    for (step = 0; step < TAB_COUNT; step++)
    {
        kept = NONE;
        state.first = 2; state.chosen = 4;
        choose(step);
        assert(!strcmp(written_setting, "the tab") && tab_value == tab_values[step]);
        assert(state.first == 0 && state.chosen == 0 && the_list->focused_child == &rows[0]);
        update();
        assert(tabs[step].animation.current_frame_index % 2 == 1);
        assert(tabs[(step + 1) % TAB_COUNT].animation.current_frame_index % 2 == 0);
        for (kept = 0; kept < entries; kept++)
        {
            choose(step);
            assert(state.chosen == kept && state.first <= kept && kept < state.first + WINDOW);
            assert(the_list->focused_child == &rows[kept - state.first]);
            assert(chip_row_leave(the_tabs));
            update();
            assert(state.chosen == kept && focused_row() == kept - state.first);
        }
    }
    /* A on the tab already selected, or on the row's action, writes no tab */
    kept = NONE; written_setting = "";
    chip_select(&tabs[selected_tab()]);
    chip_select(&action);
    assert(!*written_setting);

    /* a tab with nothing: no row shows or takes the focus, which stays on the tabs */
    entries = 0;
    choose(1);
    update();
    assert(state.count == 0 && state.chosen == 0 && state.first == 0 && shown_rows() == 0);
    to_list();
    assert(screen.focused_child == the_tabs && the_tabs->focused_child == &tabs[1]);
    assert(!chip_row_leave(the_tabs) && screen.focused_child == the_tabs);
    chip_row_hold(the_tabs);
    assert(screen.focused_child == the_tabs);
    assert(chip_row_holding(&tabs[1]) == the_tabs && chip_row_holding(the_list) == NULL);
    assert(chip_row_above(&screen, the_list) == the_tabs);
    list_detail_rows_navigation(&kind, the_list, TRUE);
    update();
    assert(state.chosen == 0 && state.first == 0);
    list_detail_rows_navigation(&kind, the_list, FALSE);
    assert(screen.focused_child == the_tabs);

    /* a list shorter than its window, and one that shrinks under the window */
    entries = 2;
    choose(0);
    to_list();
    update();
    assert(shown_rows() == 2 && focused_row() == 0);
    list_detail_rows_navigation(&kind, the_list->focused_child, TRUE);
    list_detail_rows_navigation(&kind, the_list->focused_child, TRUE);
    update();
    assert(state.chosen == 1 && focused_row() == 1 && state.first == 0);
    entries = (short)(WINDOW + 3); state.first = 3; state.chosen = (short)(WINDOW + 2);
    list_detail_chosen_focus(&kind, the_list);
    update();
    assert(focused_row() == WINDOW - 1 && state.chosen == WINDOW + 2);
    entries = 4;
    update();
    assert(state.first == 0 && state.chosen == 3 && shown_rows() == 4 && focused_row() == 3 && joint_shown() == 3);
    entries = 1;
    update();
    assert(state.first == 0 && state.chosen == 0 && shown_rows() == 1 && focused_row() == 0);

    /* left and right on a row: the tab after or before the chosen one is chosen, around the ends, and the focus stays in
    the list on the entry at the same place, the window where it was */
    {
        int tab_count = TAB_COUNT, tab = 0, place, first;

        kept = NONE; entries = (short)(WINDOW + 3);
        choose(0);
        to_list();
        update();
        for (step = 0; step < WINDOW + 1; step++)
        {
            list_detail_rows_navigation(&kind, the_list->focused_child, TRUE);
            update();
        }
        place = state.chosen; first = state.first;
        assert(place == WINDOW + 1 && first == 2 && tab_value == tab_values[0]);
        for (step = 0; step < 2 * (tab_count + 1); step++)
        {
            boolean next = step < tab_count + 1;
            tab = (tab + (next ? 1 : tab_count - 1)) % tab_count;
            written_setting = "";
            list_detail_rows_tab_step(&kind, the_list->focused_child, next);
            assert(!strcmp(written_setting, "the tab") && tab_value == tab_values[tab]);
            assert(state.chosen == place && state.first == first && focused_row() == place - first);
            update();
            assert(state.chosen == place && state.first == first && focused_row() == place - first);
            assert(tabs[tab].animation.current_frame_index == 1);
            assert(tabs[(tab + 1) % tab_count].animation.current_frame_index == 0);
        }
        /* (the walk went right around the end and came back left around it) */
        assert(tab == 0);
        /* an entry the kind's read would keep does not take the place (a kind that keeps one then keeps the entry
        there) */
        kept = (short)(entries - 1); /* (one the read would scroll the window to) */
        list_detail_rows_tab_step(&kind, the_list->focused_child, TRUE);
        assert(state.chosen == place && state.first == first && focused_row() == place - first);
        kept = state.chosen;
        update();
        assert(state.chosen == place && state.first == first && focused_row() == place - first);
        kept = NONE;
        /* a shorter list in the new tab: its last entry, the window moved no further than it must */
        entries = (short)(WINDOW + 1);
        list_detail_rows_tab_step(&kind, the_list->focused_child, TRUE);
        update();
        assert(state.chosen == WINDOW && state.first == 1 && focused_row() == WINDOW - 1);
        entries = 2;
        list_detail_rows_tab_step(&kind, the_list->focused_child, FALSE);
        update();
        assert(state.chosen == 1 && state.first == 0 && focused_row() == 1 && shown_rows() == 2);
        /* a tab with nothing: the focus goes to that tab, as on any empty list */
        tab = (selected_tab() + 1) % tab_count;
        entries = 0;
        list_detail_rows_tab_step(&kind, the_list->focused_child, TRUE);
        update();
        assert(tab_value == tab_values[tab] && screen.focused_child == the_tabs && the_tabs->focused_child == &tabs[tab]);
        assert(shown_rows() == 0 && the_list->focused_child == NULL);
        /* (and a widget outside the list's screen parts changes nothing it should not: back to a list with entries) */
        entries = 1;
        choose(0);
        to_list();
        update();
        update();
        assert(state.first == 0 && state.chosen == 0 && shown_rows() == 1 && focused_row() == 0);
    }

    /* a tab's caption is written with its count, never one wider than the room the generator left beside the caption */
    update();
    assert(drawn_count() == 7);
    tab_entries = HALO_UI_CHIP_COUNT_MAX;
    update();
    assert(drawn_count() == HALO_UI_CHIP_COUNT_MAX);
    tab_entries = (short)(HALO_UI_CHIP_COUNT_MAX + 4001);
    update();
    assert(drawn_count() == HALO_UI_CHIP_COUNT_MAX);

    /* a tab's count: the caption alone and the count beside it in the count's box show, the chosen tab's in its own
    colors, and the box never takes the pointer */
    {
        static char const shown[2][PARTS + 1] = { "0010110", "0001101" };
        int chosen_tab, part;
        wchar_t count[16];

        assert(PARTS == NUMBEROF(part_suffixes));
        chosen_tab = selected_tab();
        tab_entries = 7;
        update();
        swprintf(count, NUMBEROF(count), L"%d", (int)tab_entries);
        for (step = 0; step < TAB_COUNT; step++)
        {
            for (part = 0; part < PARTS; part++)
                assert(parts[step][part].visible == (shown[step == chosen_tab][part] == '1'));
            assert(parts[step][PART_COUNT].disabled);
            assert(!wcscmp(parts[step][step == chosen_tab ? PART_CHOSEN : PART_VALUE].text, count));
        }
    }

    /* the joined outline: the one for the row, else the panel's alone */
    for (step = -1; step <= WINDOW + 1; step++)
    {
        list_detail_joint_show(&screen, joint_names, WINDOW, (short)step);
        assert(joint_shown() == (step >= 0 && step < WINDOW ? step : WINDOW));
    }

    /* a new browsing session: nothing found, the window at the top, nothing chosen, no tab counted */
    state.count = 5; state.first = 2; state.chosen = 3; state.tab_counts[1] = 4;
    list_detail_reset(&kind);
    assert(!state.count && !state.first && !state.chosen && !state.tab_counts[1]);

    /* any order of inputs, several between two ticks, over a list that grows, shrinks and empties meanwhile */
    for (step = 0; step < 200; step++)
    {
        int tick, presses;

        random_state = (unsigned long)step + 1;
        kept = NONE; entries = (short)random_below(3 * WINDOW); tab_value = tab_values[0];
        list_detail_reset(&kind);
        screen_create();
        list_detail_initialize(&kind, &screen);
        for (tick = 0; tick < 200; tick++)
        {
            list_detail_update(&kind, the_list);
            invariants_check();
            for (presses = random_below(4); presses; presses--)
                random_input();
            if (!random_below(6))
                entries = (short)(random_below(3) ? random_below(3 * WINDOW) : 0);
        }
        /* and a way out is always left: Up reaches the tabs from any row */
        entries = (short)(1 + random_below(3 * WINDOW));
        list_detail_update(&kind, the_list);
        for (tick = 0; tick <= 3 * WINDOW && screen.focused_child == the_list; tick++)
        {
            list_detail_rows_navigation(&kind, the_list->focused_child, FALSE);
            list_detail_update(&kind, the_list);
        }
        assert(screen.focused_child != the_list);
    }
    puts("ok");
    return 0;
}
'''


def component():
    """The component, with the two focus helpers it calls and the shared chip row its tabs are."""
    return "\n".join((probe_source.function(MENU, "focus_child"), probe_source.function(MENU, "focus_chain"),
                      probe_source.region(MENU, "chip rows"), probe_source.region(MENU, "list_detail_component")))


@pytest.mark.parametrize("kind", sorted(menu_geometry.LIST_DETAIL_LISTS))
def test_the_component_serves_every_kind(tmp_path, kind):
    (tabs,) = menu_geometry.LIST_DETAIL_CHIP_GROUPS[kind]
    stem = f"MENU_{kind.upper()}"
    defines = {"ROWS": f"{stem}_ROWS", "JOINTS": f"{stem}_JOINTS",
               "TAB_VALUES": ", ".join(f'"value {index}"' for index in range(len(tabs))),
               "LIST_NAME": f'"{menu_geometry.LIST_DETAIL_LISTS[kind][1]}"'}
    meta = ROOT / "port/linux/include/halo_menu_meta.h"
    enums = "\n".join(probe_source.enumeration(meta, member) for member in
                      ("HALO_MENU_FOCUS_ROW", "HALO_MENU_CHIP_TAB", "HALO_MENU_CHIP_PART_VALUE",
                                     "HALO_MENU_PANEL_DETAIL"))
    program = (HARNESS.replace("/* META ENUMS */", enums).replace("/* HEADERS */", menu_geometry.header())
               .replace("/* KEPT */", probe_source.read("port/linux/include/ui_widget_kept.h"))
               .replace("/* PRODUCTION */", component()))
    program = "".join(f"#define {key} {value}\n" for key, value in defines.items()) + program
    source, binary = tmp_path / "list_detail_probe.c", tmp_path / "list_detail_probe"
    source.write_text(program)
    cc.build([source], output=binary, std="c11", includes=[ROOT / "port/runtime/include"])
    assert subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout == "ok\n"
