/*
HALO_UI_DISPLAY_INDICES.H

The reserved ranges of the menus' string list and display indices. A menu's text box or picture names a string or a
frame by an index into its own tag; the port shows things the tags do not have (Custom Edition maps, the stock
campaign levels in co-op, a spinner's extra items, LOAD LEVEL's CUSTOM CAMPAIGN card) through indices past the tags'
own, each kind in a range of its own, which ui_widget.c, text_group.c and custom_edition_maps.c read back. Every range
is in this one table, and the checks below fail the build if two of them meet or one leaves a short's room.

	below 0x1000        the tags' own strings and frames
	0x3000 + n          stock campaign level n (co-op)
	0x4000 + n          CE multiplayer map n
	0x6000 + n          CE campaign map n (played alone or as co-op)
	0x7000 + n          a spinner's extra item n's description (ui_widget.c)
	0x7100 + n          LOAD LEVEL's CUSTOM CAMPAIGN card: 0 its caption, 1 its words

Constants only, no engine types.
*/
#ifndef HALO_UI_DISPLAY_INDICES_H
#define HALO_UI_DISPLAY_INDICES_H

/* the tags' own strings and frames (the longest menu string list has a few hundred) */
#define HALO_DISPLAY_TAGS_FIRST 0
#define HALO_DISPLAY_TAGS_COUNT 0x1000

#define HALO_DISPLAY_CAMPAIGN_LEVELS_FIRST 0x3000
#define HALO_DISPLAY_CAMPAIGN_LEVELS_COUNT 0x100

/* (CUSTOM_EDITION_MAPS_MAXIMUM: the most CE multiplayer maps the menus list) */
#define HALO_DISPLAY_CUSTOM_MULTIPLAYER_FIRST 0x4000
#define HALO_DISPLAY_CUSTOM_MULTIPLAYER_COUNT 8192

/* (MAXIMUM_CUSTOM_EDITION_CAMPAIGNS) */
#define HALO_DISPLAY_CUSTOM_CAMPAIGN_FIRST 0x6000
#define HALO_DISPLAY_CUSTOM_CAMPAIGN_COUNT 1024

#define HALO_DISPLAY_SPINNER_EXTRAS_FIRST 0x7000
#define HALO_DISPLAY_SPINNER_EXTRAS_COUNT 0x40

#define HALO_DISPLAY_LOAD_LEVEL_CARD_FIRST 0x7100
#define HALO_DISPLAY_LOAD_LEVEL_CARD_COUNT 2

#define HALO_DISPLAY_END(range) (HALO_DISPLAY_##range##_FIRST + HALO_DISPLAY_##range##_COUNT)
/* whether an index is in a range */
#define HALO_DISPLAY_IN(range, index) \
	((long)(index) >= HALO_DISPLAY_##range##_FIRST && (long)(index) < HALO_DISPLAY_END(range))

/* the ranges in order, each ending at or before the next one starts, the last within a short (string list and
display indices are shorts) */
typedef char halo_display_ranges_apart[
	HALO_DISPLAY_END(TAGS) <= HALO_DISPLAY_CAMPAIGN_LEVELS_FIRST &&
	HALO_DISPLAY_END(CAMPAIGN_LEVELS) <= HALO_DISPLAY_CUSTOM_MULTIPLAYER_FIRST &&
	HALO_DISPLAY_END(CUSTOM_MULTIPLAYER) <= HALO_DISPLAY_CUSTOM_CAMPAIGN_FIRST &&
	HALO_DISPLAY_END(CUSTOM_CAMPAIGN) <= HALO_DISPLAY_SPINNER_EXTRAS_FIRST &&
	HALO_DISPLAY_END(SPINNER_EXTRAS) <= HALO_DISPLAY_LOAD_LEVEL_CARD_FIRST &&
	HALO_DISPLAY_END(LOAD_LEVEL_CARD) <= 0x7FFF ? 1 : -1];

#endif
