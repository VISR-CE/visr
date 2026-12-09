/*
HALO_MENU_META.H

What the menus' data says about a widget, one record for each tag it speaks of (port/linux/game/menu_tags.c
keeps them; pc_menu_meta finds one). The engine reads a widget's part in a screen here and nowhere else: never
off the tag's name, its place in a list or its picture.

The generator and the patches say these in the menus' files (a widget's row="tall", a list's visible_rows=, a strip's strip="fade", a picture's picture_width= and
picture_height=, a chip row's chip_row=,
its members' chip= and a panel's panel=);
menu_tags.c notes them as it builds the tags.
*/

#ifndef HALO_MENU_META_H
#define HALO_MENU_META_H

/* what the widget is in its screen */
enum halo_menu_role
{
	HALO_MENU_ROLE_NONE,
	HALO_MENU_ROLE_ROW,        /* a row of an option list */
	HALO_MENU_ROLE_TITLE,      /* the screen's title: text (title_strings), drawn with the title element's look */
	HALO_MENU_ROLE_BAR_ACTION, /* an action of the button bar */
	HALO_MENU_ROLE_ROW_ACTION  /* an action bound to a row or a panel, outside the bar */
};

/* an action's button, which is also its place in the bar: left to right X, Y, B, A */
enum halo_menu_slot
{
	HALO_MENU_SLOT_NONE,
	HALO_MENU_SLOT_X,
	HALO_MENU_SLOT_Y,
	HALO_MENU_SLOT_B,
	HALO_MENU_SLOT_A
};

/* where an action shows: a screen-wide one on every input, select and back not on touch (a tap on the item, and
the title's chevron), a pointer-only one in B's place on touch and nowhere with a controller */
enum halo_menu_scope
{
	HALO_MENU_SCOPE_NONE,
	HALO_MENU_SCOPE_GLOBAL,
	HALO_MENU_SCOPE_SELECT,
	HALO_MENU_SCOPE_BACK,
	HALO_MENU_SCOPE_POINTER
};

/* where a screen's back action goes (the <back> element): to another menu screen, which the touch BACK chevron is for,
or not: to the game in progress (the top of the pause menu), or nowhere (the title, a dialog) */
enum halo_menu_back
{
	HALO_MENU_BACK_MENU,
	HALO_MENU_BACK_GAME,
	HALO_MENU_BACK_NONE
};

/* what an action's key does while a text field is being typed in: acts, or is a letter (the keyboard's E is X), so
only a tap or a click on the action runs it */
enum halo_menu_typing
{
	HALO_MENU_TYPING_KEY,
	HALO_MENU_TYPING_POINTER
};

/* what draws focus, for the one focus rule (ui_widget.c's ui_widget_port_draws_focus). On touch, focus draws only
where other content follows it: a row of a list (its selected frame, white text, plasma; a help box or a side panel
follows it) draws it on every input, touch too; a carousel card, a map tile, a chip of a chip row and an entry of a
list that neither a help box nor a side panel follows (focus="entry" on the list: the lobby roster) draw none on touch
(a chip already shows its selection, by its white caption) */
enum halo_menu_focus_item
{
	HALO_MENU_FOCUS_ROW,
	HALO_MENU_FOCUS_CARD,
	HALO_MENU_FOCUS_CHIP,
	HALO_MENU_FOCUS_ENTRY
};

/* a member of a chip row (chip=): a tab of one of its groups, which a group's one selected tab is, or an action,
which takes the focus and A but is never selected */
enum halo_menu_chip
{
	HALO_MENU_CHIP_NONE,
	HALO_MENU_CHIP_TAB,
	HALO_MENU_CHIP_ACTION
};

/* a part of a counted chip (chip_part=): its two captions, the caption alone in both colors, the count's box and
the box's count in both colors (halo_ui_chip_row.h's HALO_UI_CHIP_PART_*); code finds a part by this, never by its
place among the chip's children */
enum halo_menu_chip_part
{
	HALO_MENU_CHIP_PART_NONE,
	HALO_MENU_CHIP_PART_CAPTION,
	HALO_MENU_CHIP_PART_CAPTION_SELECTED,
	HALO_MENU_CHIP_PART_ALONE,
	HALO_MENU_CHIP_PART_ALONE_SELECTED,
	HALO_MENU_CHIP_PART_COUNT_BOX,
	HALO_MENU_CHIP_PART_VALUE,
	HALO_MENU_CHIP_PART_VALUE_SELECTED
};
/* a map strip's tile shape (map_tile=): the narrow tiles, or the wide ones a short list shows (halo_ui_map_grid_is_wide) */
enum halo_menu_map_tile
{
	HALO_MENU_MAP_TILE_NONE,
	HALO_MENU_MAP_TILE_NARROW,
	HALO_MENU_MAP_TILE_WIDE
};
/* a map_tile_slot that is the shape's focus outline, not a tile */
#define HALO_MENU_MAP_TILE_FOCUS 0xFF

/* a panel's part in its screen (panel=) */
enum halo_menu_panel
{
	HALO_MENU_PANEL_NONE,
	HALO_MENU_PANEL_DETAIL     /* the panel showing the chosen item (the server browser's game) */
};

/* whether a focused item of the kind draws as focused (ui_widget.c) */
int ui_widget_port_draws_focus(enum halo_menu_focus_item item, int focused);

struct widget_instance;
/* whether a list draws a focused item of its own as focused, by the list's kind of item (ui_widget.c) */
int ui_widget_list_draws_focus(struct widget_instance *list, int focused);

struct halo_menu_meta
{
	long tag_index;
	unsigned char role;        /* enum halo_menu_role */
	unsigned char slot;        /* enum halo_menu_slot */
	unsigned char scope;       /* enum halo_menu_scope */
	unsigned char typing;      /* enum halo_menu_typing: a bar action's key while a text field is being typed in */
	unsigned char tall;        /* a standard tall row: the tall art, the standard tap band, the standard value kinds */
	short visible_rows;        /* a list that shows a window of its rows: how many (0: all of them) */
	unsigned char strip;       /* a strip of items that scrolls sideways (strip="fade"): its left and right bounds are the frame its children are clipped to and fade out in */
	short picture_width;       /* a picture shown cropped to the widget's shape: the part of its frame that holds the picture (0: the frame as it is) */
	short picture_height;
	long title_strings;        /* a title's text: a string list tag, one string for each frame of its picture (NONE: not a title) */
	long chip_row;             /* a chip row (chip_row=): the widget tag its Down leaves to, its content (NONE: not a chip row) */
	unsigned char chip;        /* enum halo_menu_chip: a chip row's member */
	unsigned char chip_group;  /* a tab's group in its row, from 0 at the left */
	unsigned char chip_part;   /* enum halo_menu_chip_part: a part of a counted chip */
	unsigned char panel;       /* enum halo_menu_panel */
	unsigned char back;        /* enum halo_menu_back: where a screen's back action goes */
	unsigned char edits_profile; /* the screen edits the active profile (edits_profile="true") */
	unsigned char focus;       /* enum halo_menu_focus_item: what a list's children draw focus as (focus=; 0: rows) */
	unsigned char map_tile;    /* enum halo_menu_map_tile: a map strip's tile or focus outline, of that shape */
	unsigned char map_tile_slot; /* its slot, from 0 at the strip's left (HALO_MENU_MAP_TILE_FOCUS: the focus outline) */
};

/* the record of a tag; one of nothing (every field 0, its tag, title_strings and chip_row NONE) for a tag the menus say nothing of, so a
caller reads a field without a test */
struct halo_menu_meta const *pc_menu_meta(long tag_index);

#endif
