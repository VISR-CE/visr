#!/usr/bin/env python3
"""The Xbox-look menus' shared geometry, in 640x480 menu units: the one place these numbers live.

    python3 tools/menu_geometry.py           # rewrite port/linux/include/menu_geometry.h
    python3 tools/menu_geometry.py --check   # fail when the header is stale

`tools/xbox_menus.py` builds the screens from these values; the engine reads the same values from
the generated `menu_geometry.h` (`menu_tags.c` packs and fits rows with them at load time, `ui_widget.c`
draws a row's dropdown chevron with them).
"""
from __future__ import annotations

import math
import re
import argparse
from pathlib import Path
import sys

import menu_text_metrics
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / 'port/linux/include/menu_geometry.h'

# Option rows: the first row's y, the disc's own row height, and the standard row: a 39-unit tap band with 36
# units of row art centered in it.
FIRST_ROW = 73
ROW_HEIGHT = 28
COMFORTABLE_PITCH = 39
COMFORTABLE_ROW_ART = 36
# How far a comfortable row's label and value move down inside the taller row: the game's own option_bkds art
# drawn as the 36-unit band (`xbox/bitmaps/row_36/option_bkds`) has its text line 5 units lower than the 28-unit row.
COMFORTABLE_ROW_SHIFT = 5
# Picture-list rows (the disc's list_item_bkd art, 32 units, beside a picture panel): the standard row draws the art
# 36 units tall in the same band, so the row's text moves down by half the difference.
PICTURE_ROW_HEIGHT = 32
PICTURE_ROW_SHIFT = (COMFORTABLE_ROW_ART - PICTURE_ROW_HEIGHT) // 2
# The bottom bar: legend y (glyphs and captions) and the y below which nothing of a list is drawn.
LEGEND_Y = 414
# the bottom bar's top rule (its last row); the legend's glyphs and captions hang below it
RULE_Y = 409
# A value column: the measured widest value plus this margin on each side, at least the minimum width. The margin
# keeps a centered value clear of the touch dropdown's chevron, drawn CHEVRON_INSET in from the column's right
# edge and CHEVRON_WIDTH wide.
CHEVRON_INSET = 8
CHEVRON_WIDTH = 12
CHEVRON_HEIGHT = 8
VALUE_MARGIN = CHEVRON_INSET + CHEVRON_WIDTH + 4
VALUE_MINIMUM_WIDTH = 80
# The touch switch: its art, and the gap between a row's value text and the switch.
SWITCH_WIDTH = 32
SWITCH_HEIGHT = 17
SWITCH_TEXT_GAP = 6
# What a pointer input's control takes at a value's right end, out of the value's bounds (the value is centered in
# the rest): the switch with its gap, or the dropdown's chevron with its inset and margin (VALUE_MARGIN).
TOGGLE_SLOT = SWITCH_WIDTH + SWITCH_TEXT_GAP
DROPDOWN_SLOT = VALUE_MARGIN
# Pointer dropdown option rows (at least 44 pt on the iPhone 17 Pro in landscape at the minimum menu scale).
DROPDOWN_PITCH = 52
# The least size of a tap target on a touch screen, in points (Apple's Human Interface Guidelines; the default of
# input.ui_touch_target): test_menu_tap_targets checks every touch-visible target against it at each device's scale.
MIN_TAP_POINTS = 44

# The button bar: four fixed slots, left to right X, Y, B and A, right-aligned. Each slot is as wide as the widest
# caption it ever holds, in the bar's one caption font, plus padding on each side; a touch pill fills its slot, and
# a controller glyph and its caption sit BAR_INSET inside it. The row first slides right into the screen's margin
# and then trims padding, so the four slots fit the screen.
BAR_FONT = 'ui\\large_ui'
BAR_SMALL_FONT = 'ui\\small_ui'   # a caption too wide for its slot in BAR_FONT is drawn in this (bar_caption_font)
BAR_SLOTS = 'xyba'
BAR_WIDEST = {'a': 'START GAME', 'b': 'CANCEL', 'y': 'CREATE GAME', 'x': 'IP ADDRESS'}
BAR_RIGHT = 592
BAR_SCREEN_RIGHT = 628
BAR_LEFT_MARGIN = 12
BAR_GAP = 12
BAR_PADDING = 24
BAR_INSET = 4
BAR_GLYPH_WIDTH = 21
BAR_GLYPH_HEIGHT = 26
BAR_CAPTION_OFFSET = 22
BAR_CAPTION_HEIGHT = 22
# A glyph's box is taller than its caption's, so centered in its box the glyph sits below the capitals of
# BAR_FONT's text; measured once against that font's cap height in the caption box. It raises the glyph's box
# and the clip it draws under together (controller_glyph_legend_raise).
BAR_GLYPH_RAISE = 3


def bar_slots():
    """Each slot's (x0, x1), from the A slot's right edge leftward."""
    widths = {slot: menu_text_metrics.text_width(BAR_FONT, text) for slot, text in BAR_WIDEST.items()}
    right, padding = BAR_RIGHT, BAR_PADDING
    overflow = sum(widths.values()) + 2 * padding * 4 + BAR_GAP * 3 - BAR_RIGHT + BAR_LEFT_MARGIN
    if overflow > 0:
        shift = min(overflow, BAR_SCREEN_RIGHT - BAR_RIGHT)
        right += shift
        overflow -= shift
        if overflow > 0:
            padding = max(8, padding - (overflow + 2 * 4 - 1) // (2 * 4))
    slots = {}
    for slot in reversed(BAR_SLOTS):
        slots[slot] = (right - widths[slot] - 2 * padding, right)
        right = slots[slot][0] - BAR_GAP
    return slots


BAR_SLOT_BOUNDS = bar_slots()

# Row lists with a geometry of their own, each exempt from the standard pitch and row height by exact name, with its
# (pitch, height) and the reason: the tests check these lists have exactly this geometry, so an exemption cannot
# hide a drift. A list-and-detail screen's rows are the approved mockup's (a list beside a detail panel).
_MP = 'xbox/main_menu/multiplayer_type_select'
# The title's rule. The title picture is 64 units high at TITLE_TOP; its capitals stand 22 units tall from 33 units
# down (ui_widget.c menu_title_icon), so they end at TITLE_CAPS_BOTTOM. The disc's screens (measured on the Direct IP
# screen) leave TITLE_RULE_GAP units between the capitals and the rule under them. Every screen's backdrop is the disc's own
# gradient, whose rule is at TITLE_RULE_Y, and a screen's content starts TITLE_RULE_Y - TITLE_RULE_LEGACY below where it did when the
# rule sat on the capitals (the server browser's and its filters'), LIST_DETAIL_CONTENT_SHIFT.
TITLE_TOP = 11
TITLE_CAPS_BOTTOM = TITLE_TOP + 33 + 22
TITLE_RULE_GAP = 4  # the disc's own: its backdrop (xbox/bitmaps/gradient) draws the rule at y 70
TITLE_RULE_Y = TITLE_CAPS_BOTTOM + TITLE_RULE_GAP
TITLE_RULE_LEGACY = 66  # where the rule was drawn before, touching the capitals
LIST_DETAIL_CONTENT_SHIFT = TITLE_RULE_Y - TITLE_RULE_LEGACY
# A chip's box is CHIP_HEIGHT tall (its tap area) and its art is drawn from CHIP_ART_TOP down (the chip row, below).
CHIP_HEIGHT, CHIP_ART_TOP = 54, 22
# Where a chip row sits on every screen that has one: its chips' art is CHIP_ROW_MARGIN under the title's rule, and
# the screen's content starts CHIP_ROW_MARGIN under the art, so the row has the same gap above it as below it. The
# chip row (xbox_menus.chip_row) places its chips at CHIP_ROW_Y itself; a screen takes CHIP_ROW_CONTENT_TOP for its content's top.
CHIP_ROW_MARGIN = 6
CHIP_ROW_Y = TITLE_RULE_Y + CHIP_ROW_MARGIN - CHIP_ART_TOP
CHIP_ROW_CONTENT_TOP = CHIP_ROW_Y + CHIP_HEIGHT + CHIP_ROW_MARGIN
LIST_DETAIL_ROW_PITCH, LIST_DETAIL_ROW_HEIGHT = 46, 43
# A list-and-detail screen's rows are tabs, as the gametype editor's: the tab (LIST_DETAIL_TAB_WIDTH wide) is outlined all around
# and the chosen entry's reaches LIST_DETAIL_TAB_REACH, over the detail panel's left border, in the panel's own fill, so
# tab and panel are one shape. The panel is drawn first so the tab lies over it.
LIST_DETAIL_LIST_X, LIST_DETAIL_PANEL_LEFT = 24, 304
LIST_DETAIL_BORDER = 2  # the joined outline's stroke: the disc's own panel outline (sel_list_desc_bkd)
# The tab and the panel are ONE shape: browser_assets.joined_outline_path draws the panel with the chosen game's tab
# merged into its left side, as a single outlined, singly filled path (the "joint" art, one per visible row, plus one
# for no chosen game). The tab's own widget draws nothing while chosen, so no outline or fill is drawn twice and the
# translucent fill cannot double up where the two meet.
LIST_DETAIL_ROWS = 6
LIST_DETAIL_TAB_WIDTH, LIST_DETAIL_TAB_REACH = 270, 282
LIST_DETAIL_PANEL_WIDTH, LIST_DETAIL_PANEL_RADIUS, LIST_DETAIL_TAB_RADIUS = 312, 9, 7
LIST_DETAIL_PANEL_TOP = CHIP_ROW_CONTENT_TOP  # the panel starts where the content under the chip row does
LIST_DETAIL_PANEL_HEIGHT = 273  # the panel's height: the six rows end at its bottom (the assert below)
# Every list-and-detail screen's rows: {kind: the leaf stem of a row and of its cells}. A row's widget is the stem and
# its place in the window, from 1; the port reads the names from the header (MENU_<KIND>_ROWS), never from a number.
LIST_DETAIL_ROW_STEMS = {
    'browser': 'server_item',
}


def list_detail_row_names(kind):
    """One kind's row widgets' leaves, in window order."""
    return tuple(f'{LIST_DETAIL_ROW_STEMS[kind]}_{index + 1}' for index in range(LIST_DETAIL_ROWS))
# The chip row above a list-and-detail list (LIST_DETAIL_CHIP_GROUPS, below): the right end of FILTER, its action.
LIST_DETAIL_CHIP_RIGHT = 616
# A chip row (the shared frame's optional row of tabs under the title, LAYOUTS.md "chip row"): tabs in groups, each
# group with one selected tab, then trailing actions, which take the focus and A but are never selected. A chip's box
# is CHIP_HEIGHT tall (its tap area); its art is drawn from CHIP_ART_TOP down and its caption sits at CHIP_LABEL_Y.
# A chip is as wide as its caption in CHIP_FONT (with its widest count, for a caption that has one) plus CHIP_PADDING
# on each side, rounded up to an even unit. A group is one segmented control: its chips touch inside one thin outline
# (CHIP_GROUP_OUTLINE units of STANDARD_OUTLINE), each drawing its part of it by its place in the group
# (chip_position: solo, left, mid or right). Groups and actions are CHIP_GROUP_GAP apart at least, and of two or more
# groups the last ends at the row's right end (as the browser's FILTER does).
CHIP_LABEL_Y, CHIP_LABEL_HEIGHT = 29, 23
CHIP_FONT = 'ui\\small_ui'
CHIP_PADDING, CHIP_GROUP_GAP = 9, 16
CHIP_GROUP_OUTLINE, CHIP_FOCUS_OUTLINE = 1, 2
CHIP_POSITIONS = ('solo', 'left', 'mid', 'right')
# the art's frames: rest (the bar), selected (the focus fill; its caption is the white one), focused (the bar with the
# focus outline, as a focused menu row's), selected and focused (the focus fill with the focus outline), disabled (the
# rest; a lone chip's outline in DISABLED_OUTLINE). The outline means focus; the fill and the white caption, selected.
CHIP_FRAMES = 5
CHIP_ROW_HEADER = ROOT / 'port/runtime/include/halo_ui_chip_row.h'
# the disabled frame's index is the runtime's (halo_ui_chip_row.h), the one definition code draws with
CHIP_FRAME_DISABLED = int(probe_source.constant(CHIP_ROW_HEADER, 'HALO_UI_CHIP_FRAME_DISABLED'))
# the most a count caption shows, the runtime's (halo_ui_chip_row.h) so the measured width and the code's cap agree
CHIP_COUNT_MAX = int(probe_source.constant(CHIP_ROW_HEADER, 'HALO_UI_CHIP_COUNT_MAX'))
assert CHIP_ART_TOP < CHIP_LABEL_Y < CHIP_HEIGHT, 'the caption sits inside the chip art'
# Each chip row's members: (leaf, caption, max_count). A chip with a max_count shows a count beside its plain caption,
# never more than max_count, and is measured with it. Captions are the English text of the catalog (tools/menu_catalog.py).
LIST_DETAIL_CHIP_GROUPS = {
    'browser': ((('browser_chip_all', 'ALL', CHIP_COUNT_MAX), ('browser_chip_multiplayer', 'MULTIPLAYER', CHIP_COUNT_MAX),
                 ('browser_chip_coop', 'CO-OP', CHIP_COUNT_MAX)),),
}
LIST_DETAIL_CHIP_ACTIONS = {
    'browser': (('browser_filter', 'FILTER', None),),
}
# The Map screen's two chip groups (SELECT MAP): the map family and the map source, plain captions without counts.
MAP_FAMILY_CHIPS = (('map_family_campaign', 'CAMPAIGN', None), ('map_family_multiplayer', 'MULTIPLAYER', None))
MAP_SOURCE_CHIPS = (('map_source_original', 'ORIGINAL', None), ('map_source_custom', 'CUSTOM', None))
CHIP_MEMBERS = (*(member for kind in LIST_DETAIL_CHIP_GROUPS
                  for member in (*LIST_DETAIL_CHIP_GROUPS[kind][0], *LIST_DETAIL_CHIP_ACTIONS[kind])),
                *MAP_FAMILY_CHIPS, *MAP_SOURCE_CHIPS)
# A chip's count sits in a box of its own beside the caption, in the value color (white, blue on the selected chip).
# The box holds the chip's largest count with CHIP_COUNT_PAD on each side, the count centered in it, CHIP_COUNT_GAP
# right of the caption. Caption and count fit inside the chip's width (chip_parts asserts the fit).
CHIP_COUNT_PAD, CHIP_COUNT_GAP = 3, 4


def chip_count_width(max_count):
    """The count box of a chip whose largest count is `max_count`."""
    return math.ceil(menu_text_metrics.text_width(CHIP_FONT, str(max_count))) + 2 * CHIP_COUNT_PAD


def chip_parts(caption, max_count, width):
    """Where a chip `width` wide draws its caption alone and its count's box, centered together: ``(caption x, caption
    width, count x, count width)`` from the chip's left edge."""
    caption_width = math.ceil(menu_text_metrics.text_width(CHIP_FONT, caption)) + 1
    count_width = chip_count_width(max_count)
    x = (width - (caption_width + CHIP_COUNT_GAP + count_width)) // 2
    assert x >= CHIP_PADDING // 2, f'the chip {caption} has no room for its count box'
    return x, caption_width, x + caption_width + CHIP_COUNT_GAP, count_width


def chip_width(caption, max_count=None):
    """A chip's width: its caption, and its widest count after a space if it has one, plus the padding, rounded up to
    an even unit."""
    measured = caption if max_count is None else f'{caption} {max_count}'
    width = math.ceil(menu_text_metrics.text_width(CHIP_FONT, measured)) + 2 * CHIP_PADDING
    return width + width % 2


def chip_position(index, count):
    """A chip's place in its group of `count` (an action is a group of one): the part of the group's outline it draws."""
    if count == 1:
        return 'solo'
    return 'left' if index == 0 else 'right' if index == count - 1 else 'mid'


def chip_places(x, groups, actions=(), right=None):
    """Each member's (leaf, caption, max_count, x, width, group, position), left to right: the groups' tabs (group 0,
    1, ...), each group's chips touching; then the actions (group None), each a chip alone, ending at `right` when it is
    given, else after the last group. With `right` given, the last of two or more groups ends at `right` (or
    CHIP_GROUP_GAP before the actions); the groups before it follow each other CHIP_GROUP_GAP apart."""
    widths = [[chip_width(caption, max_count) for _, caption, max_count in members] for members in groups]
    action_widths = [chip_width(caption, max_count) for _, caption, max_count in actions]
    action_x = right - sum(action_widths) - CHIP_GROUP_GAP * (len(action_widths) - 1) if actions and right is not None \
        else None
    places = []
    for group, members in enumerate(groups):
        if group and right is not None and group == len(groups) - 1:
            x = (action_x - CHIP_GROUP_GAP if action_x is not None else right) - sum(widths[group])
        elif group:
            x += CHIP_GROUP_GAP
        for index, ((leaf, caption, max_count), width) in enumerate(zip(members, widths[group])):
            places.append((leaf, caption, max_count, x, width, group, chip_position(index, len(members))))
            x += width
    x = action_x if action_x is not None else x + CHIP_GROUP_GAP
    for (leaf, caption, max_count), width in zip(actions, action_widths):
        places.append((leaf, caption, max_count, x, width, None, 'solo'))
        x += width + CHIP_GROUP_GAP
    return places


# Every chip row the menus place, as chip_row() in tools/xbox_menus.py is called: (groups, actions, x, right)
CHIP_ROWS = ()   # filled in below, once the rows' places are defined


def chip_arts():
    """Every chip art the menus use, (width, position): one bitmap each (xbox/chips/chip_<width>_<position>)."""
    return sorted({(place[4], place[6]) for groups, actions, x, right in CHIP_ROWS
                   for place in chip_places(x, groups, actions, right)})


# A row's parts: the gametype icon, the player gauge, and the lock and big-game notice in the detail panel.
BROWSER_ICON_SIZE, BROWSER_GAUGE_SIZE = 36, 42
BROWSER_BIG_HEIGHT = 20
LIST_DETAIL_JOINT_WIDTH = LIST_DETAIL_PANEL_LEFT - LIST_DETAIL_LIST_X + LIST_DETAIL_PANEL_WIDTH  # from the tab's left to the panel's right
# The browser draws with the disc's own colors, never its own: the panel and the chosen game's tab are the disc's panel
# (sel_list_desc_bkd: an opaque fill, a 2 unit outline), an unselected row is the disc's translucent bar and a focused
# one its outlined bar (option_bkds). tools/test_xbox_menus.py reads these back from the disc's art.
STANDARD_PANEL_FILL, STANDARD_OUTLINE = '#000e23', '#2995ff'
STANDARD_BAR_FILL, STANDARD_BAR_OPACITY = '#001122', 0.6
STANDARD_FOCUS_FILL, STANDARD_FOCUS_OUTLINE = '#002244', '#2299ff'
LIST_DETAIL_PANEL_FILL = STANDARD_PANEL_FILL
LIST_DETAIL_PANEL_FILL_OPACITY = 1
LIST_DETAIL_PANEL_BORDER = STANDARD_OUTLINE  # the panel's outline and the chosen tab's rules: one line where they meet
# The rest of the browser's colors, named once (the widgets in tools/xbox_menus.py and the art in tools/browser_assets.py
# read these; tools/test_xbox_menus.py fails on a color literal in either). A blocked item is the disabled rows' gray.
DISABLED_TEXT, DISABLED_OUTLINE = '#7b8794', '#4a5563'
NOTICE_FILL, NOTICE_TEXT = '#e8b520', '#0a2245'  # the big-game notice: yellow, with the HUD's dark blue on it
LOCK_COLOR = '#cfe8ff'
GAUGE_TRACK, GAUGE_FILL = '#133e75', STANDARD_OUTLINE
SCRIM_COLOR = '#030c1c'
TEXT_WHITE = '#ffffff'
TEXT_BLUE = '#ff2896ff'  # the HUD blue: an unselected chip's caption
TEAM_RED, TEAM_BLUE = '#e23c32', '#3c78ff'  # the game lobby's team squares
assert LIST_DETAIL_PANEL_TOP + (LIST_DETAIL_ROWS - 1) * LIST_DETAIL_ROW_PITCH + LIST_DETAIL_ROW_HEIGHT == LIST_DETAIL_PANEL_TOP + LIST_DETAIL_PANEL_HEIGHT, \
    'the first and last rows reach the panel top and bottom: the joint merges their edges'
assert LIST_DETAIL_LIST_X + LIST_DETAIL_TAB_WIDTH < LIST_DETAIL_PANEL_LEFT < LIST_DETAIL_LIST_X + LIST_DETAIL_TAB_REACH
# The rows' column list (the engine's scroll area for the window of rows) and, with no rows, the two lines saying why,
# as the Xbox's own empty list does: row-sized text inset from both edges of the list column, wrapping to a few lines.
LIST_DETAIL_COLUMN_WIDTH, LIST_DETAIL_COLUMN_HEIGHT = 294, 421
LIST_DETAIL_EMPTY_X, LIST_DETAIL_EMPTY_WIDTH, LIST_DETAIL_EMPTY_HEIGHT = 36, 222, 66
LIST_DETAIL_EMPTY_STATUS_TOP, LIST_DETAIL_EMPTY_HINT_TOP = 2, 76  # below the panel top
assert LIST_DETAIL_EMPTY_X * 2 + LIST_DETAIL_EMPTY_WIDTH == LIST_DETAIL_COLUMN_WIDTH, 'the empty lines are centered in the column'
# The detail panel's preview, one set of numbers for the art, the widgets, the text and the pictures the engine loads.
# The map's picture is the photo-mode frame, 2:1 and whole (its native shape: no crop), inset in the panel; the
# server name and the gametype line sit over a darkened band (the scrim) along its foot, the gametype's silhouette
# over its top right; the rules and the host follow it, then the room for the explainer and the password pill.
# Everything in the panel keeps LIST_DETAIL_PANEL_INSET units from its edges (more than the outline's stroke, LIST_DETAIL_BORDER
# 1.5): the picture's top, left and right, the rows' left, and the pills' bottom. One number, so a layout change moves all.
LIST_DETAIL_PANEL_INSET = 8
# (the room inside the inset, any list-and-detail screen's: where its panel's content starts and how wide it runs)
LIST_DETAIL_CONTENT_X = LIST_DETAIL_PANEL_LEFT + LIST_DETAIL_PANEL_INSET
LIST_DETAIL_CONTENT_Y = LIST_DETAIL_PANEL_TOP + LIST_DETAIL_PANEL_INSET
LIST_DETAIL_CONTENT_WIDTH = LIST_DETAIL_PANEL_WIDTH - 2 * LIST_DETAIL_PANEL_INSET
LIST_DETAIL_CONTENT_BOTTOM = LIST_DETAIL_PANEL_TOP + LIST_DETAIL_PANEL_HEIGHT - LIST_DETAIL_PANEL_INSET
# A detail panel's attribute lines (one attribute per line, Dec 8: the browser's RULES, EQUIPMENT, HOST): a blue label,
# then its value this far right. The widest label so far, EQUIPMENT, is 83 units of the small font, and a one-line box
# stops at the first letter that does not fit (76 drew "EQUIPMEN").
LIST_DETAIL_LABEL_COLUMN = 92
LIST_DETAIL_LINE = 18  # the pitch of the attribute lines
# A detail panel's picture: the panel's content width, 2:1.
LIST_DETAIL_PICTURE_X = LIST_DETAIL_CONTENT_X
LIST_DETAIL_PICTURE_Y = LIST_DETAIL_CONTENT_Y
LIST_DETAIL_PICTURE_WIDTH = LIST_DETAIL_CONTENT_WIDTH
LIST_DETAIL_PICTURE_HEIGHT = LIST_DETAIL_PICTURE_WIDTH // 2  # the picture is 2:1
assert LIST_DETAIL_PANEL_INSET > LIST_DETAIL_BORDER, 'the content clears the panel outline'
BROWSER_PICTURE_TEXTURE = (512, 256)  # the picture's menu copy (map_pictures_render.c writes a 512x256 BMP)
BROWSER_SCRIM_HEIGHT = 44
BROWSER_SCRIM_TOP = LIST_DETAIL_PICTURE_Y + LIST_DETAIL_PICTURE_HEIGHT - BROWSER_SCRIM_HEIGHT
BROWSER_NAME_Y, BROWSER_NAME_HEIGHT = BROWSER_SCRIM_TOP, 25
BROWSER_TYPE_Y, BROWSER_TYPE_HEIGHT = BROWSER_NAME_Y + 24, 20
BROWSER_BADGE_WIDTH, BROWSER_BADGE_HEIGHT, BROWSER_BADGE_INSET = 62, 50, 6
BROWSER_RULES_Y = LIST_DETAIL_PICTURE_Y + LIST_DETAIL_PICTURE_HEIGHT + 1
BROWSER_HOST_Y = BROWSER_RULES_Y + LIST_DETAIL_LINE
BROWSER_STATUS_Y = BROWSER_HOST_Y + LIST_DETAIL_LINE
BROWSER_NOTICE_Y, BROWSER_NOTICE_HEIGHT = BROWSER_STATUS_Y + LIST_DETAIL_LINE, 36  # the explainer (two lines) or the big-game notice
BROWSER_PILL_Y = BROWSER_NOTICE_Y + BROWSER_NOTICE_HEIGHT
BROWSER_PILL_WIDTH, BROWSER_PILL_HEIGHT, BROWSER_PILL_GAP = 120, 18, 8
BROWSER_NET_PILL_X = LIST_DETAIL_PICTURE_X  # the network version's pill, then the password's beside it
BROWSER_PASSWORD_PILL_X = BROWSER_NET_PILL_X + BROWSER_PILL_WIDTH + BROWSER_PILL_GAP
BROWSER_LOCK_WIDTH, BROWSER_LOCK_HEIGHT = 12, 14  # the padlock in the password pill, centered in it like any row's icon
BROWSER_LOCK_Y = BROWSER_PILL_Y + (BROWSER_PILL_HEIGHT - BROWSER_LOCK_HEIGHT) // 2
assert BROWSER_PASSWORD_PILL_X + BROWSER_PILL_WIDTH <= LIST_DETAIL_PICTURE_X + LIST_DETAIL_PICTURE_WIDTH, 'both pills fit the panel'
assert LIST_DETAIL_PICTURE_WIDTH * BROWSER_PICTURE_TEXTURE[1] == LIST_DETAIL_PICTURE_HEIGHT * BROWSER_PICTURE_TEXTURE[0], \
    'the preview shows the picture whole, at its own shape'
assert BROWSER_NAME_Y + BROWSER_NAME_HEIGHT <= BROWSER_TYPE_Y + 1 and BROWSER_TYPE_Y + BROWSER_TYPE_HEIGHT \
    <= LIST_DETAIL_PICTURE_Y + LIST_DETAIL_PICTURE_HEIGHT, 'the name and the gametype line sit inside the scrim'
assert BROWSER_PILL_Y + BROWSER_PILL_HEIGHT + LIST_DETAIL_PANEL_INSET <= LIST_DETAIL_PANEL_TOP + LIST_DETAIL_PANEL_HEIGHT, \
    'the pills keep the panel inset above its bottom edge'
# The game lobby (layout kind K12, approved Dec 6): a game strip across the top (the map's picture, the game's name, its
# mode and map, its rules and player count; the status and the host's join code at the right), then the roster panels
# (RED TEAM and BLUE TEAM side by side, or one PLAYERS panel for free-for-all) down to the bar. One set of numbers for
# the art (tools/browser_assets.py), the widgets (tools/xbox_menus.py) and the run-time layout (menu_functions.c).
K12_LEFT, K12_RIGHT = LIST_DETAIL_LIST_X, LIST_DETAIL_CHIP_RIGHT
K12_WIDTH = K12_RIGHT - K12_LEFT
K12_STRIP_Y, K12_STRIP_HEIGHT = TITLE_RULE_Y + 8, 66
K12_PICTURE_X, K12_PICTURE_Y, K12_PICTURE_WIDTH, K12_PICTURE_HEIGHT = K12_LEFT + 7, K12_STRIP_Y + 7, 104, 52
K12_TEXT_X = K12_PICTURE_X + K12_PICTURE_WIDTH + 10
K12_NAME_Y, K12_NAME_HEIGHT = K12_STRIP_Y + 4, 22
K12_MODE_Y, K12_RULES_Y, K12_LINE_HEIGHT = K12_STRIP_Y + 24, K12_STRIP_Y + 42, 18
K12_STATUS_RIGHT = K12_RIGHT - 10
K12_STATUS_WIDTH = 200
K12_STATUS_Y, K12_CODE_Y = K12_STRIP_Y + 6, K12_STRIP_Y + 30
K12_TEXT_WIDTH = K12_STATUS_RIGHT - K12_STATUS_WIDTH - K12_TEXT_X  # the left lines stop short of the status column
K12_PANEL_TOP = K12_STRIP_Y + K12_STRIP_HEIGHT + 8
K12_PANEL_BOTTOM = RULE_Y - 9
K12_PANEL_HEIGHT = K12_PANEL_BOTTOM - K12_PANEL_TOP
K12_PANEL_GAP = 8
K12_TEAM_WIDTH = (K12_WIDTH - K12_PANEL_GAP) // 2
K12_RED_X, K12_BLUE_X = K12_LEFT, K12_LEFT + K12_TEAM_WIDTH + K12_PANEL_GAP
K12_HEADER_HEIGHT = 32
K12_SQUARE = 12
K12_SQUARE_INSET = 10  # the team square, in from the panel's left and top
K12_TITLE_INSET = K12_SQUARE_INSET + K12_SQUARE + 6
K12_ENTRY_INSET = 8
K12_TITLE_HEIGHT = 22  # a panel's header title (one large_ui line), centered in the header
K12_ENTRY_TEXT_Y, K12_ENTRY_TEXT_HEIGHT = 1, 22  # an entry's name line, within the entry
K12_ENTRY_TOP = K12_PANEL_TOP + K12_HEADER_HEIGHT + 2
K12_ENTRY_PITCH, K12_ENTRY_HEIGHT = 26, 24
K12_ENTRY_ROWS = 8
K12_TEAM_ENTRY_WIDTH = K12_TEAM_WIDTH - 2 * K12_ENTRY_INSET
K12_COLUMN_GAP = 8
K12_TEAM_COLUMN_WIDTH = (K12_TEAM_ENTRY_WIDTH - K12_COLUMN_GAP) // 2  # a team of more than K12_ENTRY_ROWS: two columns
K12_FFA_COLUMNS = 3
K12_FFA_COLUMN_GAP = 9
K12_FFA_COLUMN_WIDTH = (K12_WIDTH - 2 * K12_ENTRY_INSET - (K12_FFA_COLUMNS - 1) * K12_FFA_COLUMN_GAP) // K12_FFA_COLUMNS
K12_TAG_POOL = 4  # tag widgets made once: P1-P4
K12_TAG_WIDTH = 34  # an own entry's tag (P1-P4), right-aligned in the entry
K12_TAG_HEIGHT = 14
K12_TAG_LABEL_Y = -2  # the tag's small_ui label, raised to center its caps in the tag
K12_TAG_GAP = 6  # between an own entry's name and its tag, and between the tag and the arrow
K12_POINTER_WIDTH, K12_POINTER_HEIGHT = 7, 10  # an own entry's team-switch arrow (controller and keyboard)
K12_RULE_INSET = 8  # the rule under a panel's header, in from the panel's sides


# entry widgets made once, one pool per entry width, each defined at its width (a widget's frame and text take the
# definition's bounds, so an entry never borrows a wider one's): the most entries of that width one frame shows
K12_TEAM_ENTRY_POOL = 2 * K12_ENTRY_ROWS  # both teams in one column each
K12_TEAM_COLUMN_POOL = 2 * 2 * K12_ENTRY_ROWS  # both teams in two columns each
K12_FFA_POOL = K12_FFA_COLUMNS * K12_ENTRY_ROWS


def k12_entry_widths():
    """The roster entry widths: a team column alone, a team's two columns, a free-for-all column."""
    return (K12_TEAM_ENTRY_WIDTH, K12_TEAM_COLUMN_WIDTH, K12_FFA_COLUMN_WIDTH)


def k12_entry_pools():
    """Each roster entry width with its pool size, in k12_entry_widths() order."""
    return tuple(zip(k12_entry_widths(), (K12_TEAM_ENTRY_POOL, K12_TEAM_COLUMN_POOL, K12_FFA_POOL)))


assert K12_TEAM_WIDTH * 2 + K12_PANEL_GAP == K12_WIDTH, 'the two team panels fill the width exactly'
assert K12_ENTRY_TOP + K12_ENTRY_ROWS * K12_ENTRY_PITCH <= K12_PANEL_BOTTOM, 'eight entries fit the panel'
assert len(set(k12_entry_widths())) == 3, 'each entry width names one pool'
assert K12_PANEL_BOTTOM < RULE_Y, 'the panels stay above the bar rule'
assert K12_TEXT_WIDTH > 200, 'the strip lines keep room beside the status'
# Every list-and-detail screen's list, by kind: its folder's and its list's leaves under the multiplayer menus. The
# lists keep the kind's own row pitch (OWN_GEOMETRY_ROW_LISTS), and each folder's `filters` folder is its FILTER screen.
LIST_DETAIL_LISTS = {
    'browser': ('join_game', 'join_game_items_list', 'server browser: the approved mockup C list'),
}
assert LIST_DETAIL_LISTS.keys() == LIST_DETAIL_ROW_STEMS.keys() == LIST_DETAIL_CHIP_GROUPS.keys() \
    == LIST_DETAIL_CHIP_ACTIONS.keys()
# The kinds the engine has no `struct list_detail_kind` for yet. The generator builds their screens (so every pass and
# test sees them) but does not write their files: a file may only name functions the engine dispatches
# (tools/test_menu_contract.py), and a title's picture must ship (tools/test_xbox_titles.py). Empty once each is wired.
LIST_DETAIL_PENDING = ()
LIST_DETAIL_SHIPPED = tuple(kind for kind in LIST_DETAIL_LISTS if kind not in LIST_DETAIL_PENDING)
OWN_GEOMETRY_ROW_LISTS = {
    f'{_MP}/{folder}/{leaf}': (LIST_DETAIL_ROW_PITCH, LIST_DETAIL_ROW_HEIGHT, why)
    for folder, leaf, why in (LIST_DETAIL_LISTS[kind] for kind in LIST_DETAIL_SHIPPED)
}


def list_detail_joint_names(kind):
    """The kind's joined outlines of panel and chosen row: one for each row of the window, in order, then the one
    drawn while no row is chosen."""
    return tuple(f'{kind}_joint_{row}' for row in range(LIST_DETAIL_ROWS)) + (f'{kind}_joint_none',)


CHIP_ROWS = tuple((LIST_DETAIL_CHIP_GROUPS[kind], LIST_DETAIL_CHIP_ACTIONS[kind], LIST_DETAIL_LIST_X, LIST_DETAIL_CHIP_RIGHT)
                  for kind in LIST_DETAIL_SHIPPED)



# The map tile strip (SELECT MAP): picture tiles in MAP_GRID_ROWS rows that scroll sideways a column at a time, filled
# column by column. MAP_GRID_COLUMNS whole columns show between MAP_GRID_X and the list's right edge; the columns
# beside them peek MAP_GRID_PEEK units into the strip's frame and fade out there, as the card carousel's peeks do
# (the engine checks MAP_GRID_PEEK against the carousel's fade width). The strip starts a small gap below the
# band of a standard tall row at FIRST_ROW, where the chip row is, and the focused map's name and facts follow it (the
# info lines).
MAP_GRID_ROWS, MAP_GRID_COLUMNS = 2, 4
MAP_GRID_TILE_WIDTH, MAP_GRID_TILE_HEIGHT, MAP_GRID_GAP = 130, 96, 8
MAP_GRID_X = 48
MAP_GRID_Y = CHIP_ROW_CONTENT_TOP
MAP_GRID_PEEK = 65
MAP_GRID_WIDTH = MAP_GRID_COLUMNS * (MAP_GRID_TILE_WIDTH + MAP_GRID_GAP) - MAP_GRID_GAP
MAP_GRID_HEIGHT = MAP_GRID_ROWS * (MAP_GRID_TILE_HEIGHT + MAP_GRID_GAP) - MAP_GRID_GAP
# tiles the engine places: every column that can have a part inside the strip's frame while it moves
MAP_GRID_SLOTS = math.ceil((MAP_GRID_WIDTH + 2 * MAP_GRID_PEEK + MAP_GRID_TILE_WIDTH)
                           / (MAP_GRID_TILE_WIDTH + MAP_GRID_GAP)) * MAP_GRID_ROWS
# The wide shape, for a short list (MAP_GRID_WIDE_MAX_ENTRIES or fewer maps): the same two rows of tiles 1.5 times as
# wide (the picture cropped to about 2:1 from the 512x256 wide picture), MAP_GRID_WIDE_COLUMNS whole columns from
# MAP_GRID_X. The column past them peeks MAP_GRID_WIDE_PEEK_FAR units, so the strip's frame is the same as the narrow
# shape's: only the tiles differ.
MAP_GRID_WIDE_MAX_ENTRIES = 10
MAP_GRID_WIDE_TILE_WIDTH, MAP_GRID_WIDE_COLUMNS = MAP_GRID_TILE_WIDTH * 3 // 2, 2
MAP_GRID_WIDE_WIDTH = MAP_GRID_WIDE_COLUMNS * (MAP_GRID_WIDE_TILE_WIDTH + MAP_GRID_GAP) - MAP_GRID_GAP
MAP_GRID_WIDE_PEEK_FAR = MAP_GRID_WIDTH + MAP_GRID_PEEK - MAP_GRID_WIDE_WIDTH
MAP_GRID_WIDE_SLOTS = math.ceil((MAP_GRID_WIDE_WIDTH + MAP_GRID_PEEK + MAP_GRID_WIDE_PEEK_FAR + MAP_GRID_WIDE_TILE_WIDTH)
                                / (MAP_GRID_WIDE_TILE_WIDTH + MAP_GRID_GAP)) * MAP_GRID_ROWS
assert MAP_GRID_WIDE_PEEK_FAR >= MAP_GRID_PEEK, "the wide shape's far peek shows at least a narrow peek"
# a tile's name: at most MAP_GRID_NAME_LINES lines of the small font (20 units a line), the last at the tile's foot
MAP_GRID_NAME_LINES = 2
# the one scale (percent of the small font) of every map name on a tile, either shape: the longest built-in name fits one
# line on the wide tile (tools/test_map_tile_strip.py); the one text below the 32 px minimum that was approved
MAP_GRID_NAME_TEXT_SCALE_PERCENT = 95
MAP_GRID_NAME_HEIGHT = MAP_GRID_NAME_LINES * 20
MAP_GRID_LABEL_HEIGHT = MAP_GRID_NAME_HEIGHT + 8  # the darkened foot of a tile, which its name is drawn over
MAP_GRID_NAME_INSET = 5  # the name's margin from the tile's left and right edges
# the wide tile's own, smaller margin: with the name scale it lets the longest built-in name stay on one line
MAP_GRID_WIDE_NAME_INSET = 3


def map_grid_name_inset(shape):
    """The name's margin from a tile's edges, by the tile's shape ('wide' or 'narrow')."""
    assert shape in ('wide', 'narrow'), shape
    return MAP_GRID_WIDE_NAME_INSET if shape == 'wide' else MAP_GRID_NAME_INSET
MAP_GRID_NAME_FOOT = 4  # the name's last line sits this far above the tile's bottom edge
# a map with no picture: its name, centered in the tile, in a box of up to two lines with a wider margin
MAP_GRID_NO_ART_NAME_INSET = 6
MAP_GRID_NO_ART_NAME_HEIGHT = 48
MAP_GRID_INFO_Y = MAP_GRID_Y + MAP_GRID_HEIGHT + MAP_GRID_GAP
# The two "?" pictures, each with its own meaning wherever a map's picture is shown (the tile strip and the server
# browser; halo_ui_map_art.h says which a place gets): a map that exists but has no picture shows the disc's
# unknown-map picture (a "?" over a gridded map), selectable like any map, with its name; a slot with no map (the strip
# padded to a page) shows the disc's unknown picture on the plain blue gradient, and is no item. (tag, frame)
MAP_UNKNOWN_PICTURE = ('ui\\shell\\bitmaps\\mp_map_grafix', 13)
MAP_EMPTY_SLOT_PICTURE = ('ui\\shell\\bitmaps\\game_type_grafix', 5)
# The Map screen's chip row (CAMPAIGN or MULTIPLAYER, then ORIGINAL or CUSTOM) in that band: its chips'
# art ends where the band ends, so the strip and the info lines stay where they are, and its tap areas end above the
# strip's. (Two stacked rows do not fit: the strip and the info lines would move down a row pitch, and the info lines
# would end at 415, past the bar's rule at 409.)
MAP_CHIP_Y = CHIP_ROW_Y
# The info lines under the strip: the focused map's name, its facts (a custom map's kind, its player counts) and its
# description, at most MAP_GRID_INFO_WORDS_LINES lines of the small font. A map with no facts has its description
# where the facts would be (the engine moves it up by MAP_GRID_INFO_WORDS_Y - MAP_GRID_INFO_FACTS_Y).
MAP_GRID_INFO_FACTS_Y = MAP_GRID_INFO_Y + 26
MAP_GRID_INFO_WORDS_Y = MAP_GRID_INFO_FACTS_Y + 18
MAP_GRID_INFO_WORDS_LINES = 2
MAP_GRID_INFO_WORDS_HEIGHT = MAP_GRID_INFO_WORDS_LINES * 20
MAP_GRID_INFO_HEIGHT = MAP_GRID_INFO_WORDS_Y + MAP_GRID_INFO_WORDS_HEIGHT - MAP_GRID_INFO_Y
# The card carousel's two large arrows, as ui.map's carousel lists bound them (their list header and footer bounds):
# the left 18 units wide, the right 35, both 170 high. The map tile strip draws the same arrows, centered on its
# height; where they sit across follows the columns in view (halo_ui_strip_arrows.h).
CAROUSEL_ARROW_LEFT_WIDTH, CAROUSEL_ARROW_RIGHT_WIDTH, CAROUSEL_ARROW_HEIGHT = 18, 35, 170
MAP_GRID_ARROW_Y = MAP_GRID_Y + (MAP_GRID_HEIGHT - CAROUSEL_ARROW_HEIGHT) // 2
assert MAP_GRID_X + MAP_GRID_WIDTH == 592, "the whole columns end at the lists' right edge"
assert MAP_GRID_INFO_Y + MAP_GRID_INFO_HEIGHT <= RULE_Y, "the info lines end above the bar's rule"
assert MAP_CHIP_Y + CHIP_HEIGHT <= MAP_GRID_Y, "the Map screen's chips' tap areas end above the strip's"
CHIP_ROWS += (((MAP_FAMILY_CHIPS, MAP_SOURCE_CHIPS), (), MAP_GRID_X, MAP_GRID_X + MAP_GRID_WIDTH),)


def bar_caption_room(slot):
    x0, x1 = BAR_SLOT_BOUNDS[slot]
    return x1 - x0 - 2 * BAR_INSET - BAR_CAPTION_OFFSET


def bar_caption_font(slot, captions):
    """'large', or 'small' when a caption (any a run-time one can show) does not fit the slot in the large font; the
    one rule for every bar caption. A caption that fits in neither is an error."""
    for font, name in ((BAR_FONT, 'large'), (BAR_SMALL_FONT, 'small')):
        if all(menu_text_metrics.text_width(font, caption) <= bar_caption_room(slot) for caption in captions):
            return name
    raise ValueError(f'{captions} do not fit the {slot} slot in either font')


HEADER_VALUES = (
    ('MENU_FIRST_ROW', FIRST_ROW, "the first option row's y"),
    ('MENU_ROW_HEIGHT', ROW_HEIGHT, "the disc's option row height"),
    ('MENU_COMFORTABLE_PITCH', COMFORTABLE_PITCH, 'a comfortable option row: its tap band and pitch'),
    ('MENU_COMFORTABLE_ROW_ART', COMFORTABLE_ROW_ART, "a comfortable option row's drawn art"),
    ('MENU_COMFORTABLE_ROW_SHIFT', COMFORTABLE_ROW_SHIFT, "a comfortable row's label and value, moved down"),
    ('MENU_PICTURE_ROW_SHIFT', PICTURE_ROW_SHIFT, "a picture-list row's text, moved down in the taller row"),
    ('MENU_LEGEND_Y', LEGEND_Y, "the bottom bar's glyphs and captions"),
    ('MENU_CHEVRON_INSET', CHEVRON_INSET, "the dropdown chevron, in from the value column's right edge"),
    ('MENU_CHEVRON_WIDTH', CHEVRON_WIDTH, 'the dropdown chevron'),
    ('MENU_VALUE_MARGIN', VALUE_MARGIN, 'beside the widest value in a value column'),
    ('MENU_VALUE_MINIMUM_WIDTH', VALUE_MINIMUM_WIDTH, 'a value column at its narrowest'),
    ('MENU_DROPDOWN_PITCH', DROPDOWN_PITCH, 'a pointer dropdown option row'),
    ('MENU_SWITCH_WIDTH', SWITCH_WIDTH, "a touch row's switch"),
    ('MENU_SWITCH_HEIGHT', SWITCH_HEIGHT, "a touch row's switch"),
    ('MENU_TOGGLE_SLOT', TOGGLE_SLOT, "a switch row's value is centered clear of the switch: its width and the gap"),
    ('MENU_DROPDOWN_SLOT', DROPDOWN_SLOT, "a dropdown row's value is centered clear of the chevron"),
    *((f'MENU_BAR_SLOT_{slot.upper()}_X{edge}', BAR_SLOT_BOUNDS[slot][edge], f"the bar's {slot.upper()} slot: its "
       + ('left' if edge == 0 else 'right') + ' edge') for slot in BAR_SLOTS for edge in (0, 1)),
    ('MENU_BAR_GAP', BAR_GAP, 'between two slots of the bar'),
    ('MENU_BAR_INSET', BAR_INSET, "a controller glyph and its caption, in from their slot's edges"),
    ('MENU_BAR_GLYPH_WIDTH', BAR_GLYPH_WIDTH, "a bar action's glyph"),
    ('MENU_BAR_GLYPH_HEIGHT', BAR_GLYPH_HEIGHT, "a bar action's glyph"),
    ('MENU_BAR_CAPTION_OFFSET', BAR_CAPTION_OFFSET, "a bar action's caption, right of its glyph's left edge"),
    ('MENU_BAR_CAPTION_HEIGHT', BAR_CAPTION_HEIGHT, "a bar action's caption"),
    ('MENU_BAR_GLYPH_RAISE', BAR_GLYPH_RAISE, "a bar action's glyph, up from the center of its box onto its caption's capitals"),
    ('MENU_TITLE_RULE_Y', TITLE_RULE_Y, "the rule under a screen's title"),
    ('MENU_BAR_RULE_Y', RULE_Y, "the bar's top rule"),
    ('MENU_LIST_DETAIL_ROWS', LIST_DETAIL_ROWS, "a list-detail screen's visible rows, one joined panel outline for each"),
    *((f'MENU_{kind.upper()}_ROWS', ', '.join(f'"{leaf}"' for leaf in list_detail_row_names(kind)),
       f"the {kind} list-detail screen's rows: its list's row widgets, in window order")
      for kind in LIST_DETAIL_ROW_STEMS),
    *((f'MENU_{kind.upper()}_JOINTS', ', '.join(f'"{leaf}"' for leaf in list_detail_joint_names(kind)),
       f"the {kind} list-detail screen's joined outlines: one for each row of the window, in order, then the one for no row")
      for kind in LIST_DETAIL_ROW_STEMS),
    ('MENU_BROWSER_PICTURE_WIDTH', BROWSER_PICTURE_TEXTURE[0], "the server browser's map picture, whole (2:1)"),
    ('MENU_BROWSER_PICTURE_HEIGHT', BROWSER_PICTURE_TEXTURE[1], "the server browser's map picture, whole (2:1)"),
    ('MENU_MAP_GRID_ROWS', MAP_GRID_ROWS, "the map tile strip's rows"),
    ('MENU_MAP_GRID_INFO_WORDS_RISE', MAP_GRID_INFO_WORDS_Y - MAP_GRID_INFO_FACTS_Y,
     "how far up a map's description moves when the map has no facts line"),
    ('MENU_MAP_GRID_COLUMNS', MAP_GRID_COLUMNS, "the map tile strip's whole columns in view"),
    ('MENU_MAP_GRID_TILE_WIDTH', MAP_GRID_TILE_WIDTH, 'a map tile'),
    ('MENU_MAP_GRID_TILE_HEIGHT', MAP_GRID_TILE_HEIGHT, 'a map tile'),
    ('MENU_MAP_GRID_GAP', MAP_GRID_GAP, 'between two map tiles, across and down'),
    ('MENU_MAP_GRID_X', MAP_GRID_X, "the map tile strip's first whole column"),
    ('MENU_MAP_GRID_Y', MAP_GRID_Y, "the map tile strip's first row"),
    ('MENU_MAP_GRID_PEEK', MAP_GRID_PEEK, 'how far a column beside the whole ones shows, fading out'),
    ('MENU_MAP_GRID_SLOTS', MAP_GRID_SLOTS, 'the tiles the engine places: every column that can show in the frame'),
    ('MENU_MAP_GRID_WIDE_MAX_ENTRIES', MAP_GRID_WIDE_MAX_ENTRIES, 'the most maps the strip shows as wide tiles'),
    ('MENU_MAP_GRID_WIDE_TILE_WIDTH', MAP_GRID_WIDE_TILE_WIDTH, "a wide tile's width"),
    ('MENU_MAP_GRID_WIDE_COLUMNS', MAP_GRID_WIDE_COLUMNS, 'the whole columns of wide tiles in view'),
    ('MENU_MAP_GRID_WIDE_PEEK_FAR', MAP_GRID_WIDE_PEEK_FAR, 'how far the column past the wide ones shows'),
    ('MENU_MAP_GRID_WIDE_SLOTS', MAP_GRID_WIDE_SLOTS, 'the wide tiles the engine places'),
    ('MENU_MAP_UNKNOWN_FRAME', MAP_UNKNOWN_PICTURE[1], "a map with no picture: the map pictures' unknown-map frame"),
    ('MENU_MAP_EMPTY_SLOT_FRAME', MAP_EMPTY_SLOT_PICTURE[1], "a slot with no map: the gametype pictures' unknown frame"),
    ('MENU_CHIP_FRAME_DISABLED', CHIP_FRAME_DISABLED, "a chip's disabled frame (rest 0, selected 1, focused + 2)"),
    ('MENU_DISABLED_TEXT', '0x' + DISABLED_TEXT[1:].upper(), "a disabled chip's caption (RGB)"),
    *((f'MENU_{name}', globals()[name], 'the game lobby (K12)') for name in (
        'K12_LEFT', 'K12_RIGHT', 'K12_STRIP_Y', 'K12_STRIP_HEIGHT', 'K12_STATUS_RIGHT', 'K12_STATUS_WIDTH',
        'K12_PANEL_TOP', 'K12_PANEL_BOTTOM', 'K12_TEAM_WIDTH', 'K12_RED_X', 'K12_BLUE_X', 'K12_HEADER_HEIGHT',
        'K12_ENTRY_INSET', 'K12_ENTRY_TOP', 'K12_ENTRY_PITCH', 'K12_ENTRY_HEIGHT', 'K12_ENTRY_ROWS',
        'K12_TEAM_ENTRY_WIDTH', 'K12_COLUMN_GAP', 'K12_TEAM_COLUMN_WIDTH', 'K12_FFA_COLUMNS', 'K12_FFA_COLUMN_GAP',
        'K12_FFA_COLUMN_WIDTH', 'K12_TEAM_ENTRY_POOL', 'K12_TEAM_COLUMN_POOL', 'K12_FFA_POOL', 'K12_TAG_POOL', 'K12_TAG_WIDTH', 'K12_TAG_HEIGHT', 'K12_TAG_GAP',
        'K12_POINTER_WIDTH', 'K12_POINTER_HEIGHT')),
)


def header():
    width = max(len(name) for name, _, _ in HEADER_VALUES)
    lines = ['/* Generated by tools/menu_geometry.py; edit that file. The Xbox-look menus\' shared geometry,',
             '   in 640x480 menu units. */',
             '#ifndef MENU_GEOMETRY_H', '#define MENU_GEOMETRY_H', '']
    lines += [f'#define {name.ljust(width)} {value} /* {comment} */' for name, value, comment in HEADER_VALUES]
    lines += ['', '#endif', '']
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true', help='fail when the header is stale')
    args = parser.parse_args(argv)
    if args.check:
        if not HEADER.exists() or HEADER.read_text(encoding='utf-8') != header():
            print(f'{HEADER.relative_to(ROOT)} is stale; run tools/menu_geometry.py', file=sys.stderr)
            return 1
        return 0
    HEADER.write_text(header(), encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
