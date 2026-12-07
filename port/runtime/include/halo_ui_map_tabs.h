/*
HALO_UI_MAP_TABS.H

The Map screen's chip row (LAYOUTS.md "chip row"; spec 2026-12-05 chip tabs, layout 1): one row of two groups,
[CAMPAIGN | MULTIPLAYER] [ORIGINAL | CUSTOM]. The two selections name the kind of map the tile strip lists, one family
from one source, so a list never mixes families. These are the row's rules over halo_ui_chip_row.h's state; the Map
screen's code (port/linux/game/menu_functions.c) applies them, and port/ios/tests/menu_map_tabs_probe.c checks them.

- The picker opens from several places (spec 2026-12-06 select map everywhere), its entry: a host's CREATE (both
  families), the host's pick between rounds (the hosted game's family only), split screen and its pick between rounds
  (MULTIPLAYER only) and LOAD LEVEL's CUSTOM CAMPAIGN card (the family group hidden on CAMPAIGN, CUSTOM only). A tab the
  entry does not offer is grayed, as CUSTOM is with no custom maps; only a host's CREATE remembers the choice.
- CUSTOM is enabled when the chosen family has custom maps; a family chosen with none while CUSTOM is selected selects
  ORIGINAL (halo_ui_chip_row_settle). An entry that offers CUSTOM alone (the custom campaign entry) keeps it with
  none, the maps gone since its card was drawn: an empty list, whose empty line shows and where BACK leaves.
- The family chip only filters the list: the map chosen still decides whether the hosted game is co-op, and the map's
  family is checked against the chip (halo_map_tabs_family_agrees) when it is chosen.
- The starting selection is the last one made (game.map_family and game.map_source); a remembered CUSTOM that is
  disabled now falls back to ORIGINAL. With nothing remembered: MULTIPLAYER and ORIGINAL.

Pure state, no engine types.
*/
#ifndef HALO_UI_MAP_TABS_H
#define HALO_UI_MAP_TABS_H

#include <string.h>

#include "halo_ui_chip_row.h"

/* the row's groups, and each group's tabs, left to right (menu_geometry.py MAP_FAMILY_CHIPS, MAP_SOURCE_CHIPS) */
enum { HALO_MAP_TABS_FAMILY, HALO_MAP_TABS_SOURCE, HALO_MAP_TABS_GROUPS };
enum { HALO_MAP_TABS_CAMPAIGN, HALO_MAP_TABS_MULTIPLAYER };
enum { HALO_MAP_TABS_ORIGINAL, HALO_MAP_TABS_CUSTOM };

/* where the picker was opened from (halo_map_tabs_entry_context) */
enum halo_map_tabs_entry
{
	HALO_MAP_TABS_HOST,
	HALO_MAP_TABS_HOST_BETWEEN_ROUNDS,
	HALO_MAP_TABS_SPLIT_SCREEN,
	HALO_MAP_TABS_CUSTOM_CAMPAIGN
};

/* what the row's state is decided from: the custom maps of each family, the families and sources the entry offers (a
bit for each tab), and whether the family group is shown */
struct halo_map_tabs_context
{
	int custom_campaign;
	int custom_multiplayer;
	unsigned families;
	unsigned sources;
	int family_hidden;
};

/* the context of an entry: the custom maps of each family, and for a host's pick between rounds the hosted game's
family (whether it is co-op) */
static inline struct halo_map_tabs_context halo_map_tabs_entry_context(enum halo_map_tabs_entry entry,
	int custom_campaign, int custom_multiplayer, int hosted_campaign)
{
	struct halo_map_tabs_context context;

	context.custom_campaign = custom_campaign;
	context.custom_multiplayer = custom_multiplayer;
	context.families = 1u << HALO_MAP_TABS_CAMPAIGN | 1u << HALO_MAP_TABS_MULTIPLAYER;
	context.sources = 1u << HALO_MAP_TABS_ORIGINAL | 1u << HALO_MAP_TABS_CUSTOM;
	context.family_hidden = 0;
	switch (entry)
	{
	case HALO_MAP_TABS_HOST_BETWEEN_ROUNDS:
		context.families = 1u << (hosted_campaign ? HALO_MAP_TABS_CAMPAIGN : HALO_MAP_TABS_MULTIPLAYER);
		break;
	case HALO_MAP_TABS_SPLIT_SCREEN:
		context.families = 1u << HALO_MAP_TABS_MULTIPLAYER;
		break;
	case HALO_MAP_TABS_CUSTOM_CAMPAIGN:
		context.families = 1u << HALO_MAP_TABS_CAMPAIGN;
		context.sources = 1u << HALO_MAP_TABS_CUSTOM;
		context.family_hidden = 1;
		break;
	default:
		break;
	}
	return context;
}

/* LOAD LEVEL (the game's own card carousel of the campaign's levels) and its last card, CUSTOM CAMPAIGN, which opens
the picker's custom campaign entry: shown only when custom campaign maps are installed. The card draws our caption and
words (two string list indices of their own, HALO_DISPLAY_LOAD_LEVEL_CARD in halo_ui_display_indices.h) and no
picture: the level pictures have none for it (a question for its boards). */
#define HALO_LOAD_LEVEL_LEVELS 10

/* LOAD LEVEL's cards: the campaign's levels, then CUSTOM CAMPAIGN when there are custom campaign maps */
static inline int halo_load_level_cards(int custom_campaign_maps)
{
	return HALO_LOAD_LEVEL_LEVELS + (custom_campaign_maps > 0 ? 1 : 0);
}

/* LOAD LEVEL's cards after a rescan of the custom maps: their count, and the selection, which falls back to the first
level when the card it was on is gone (the last custom campaign map removed while the list was open) */
static inline int halo_load_level_settle(int *selected, int custom_campaign_maps)
{
	int cards = halo_load_level_cards(custom_campaign_maps);

	if (*selected < 0 || *selected >= cards)
		*selected = 0;
	return cards;
}

/* whether a LOAD LEVEL card is CUSTOM CAMPAIGN */
static inline int halo_load_level_card_is_custom(int card, int custom_campaign_maps)
{
	return card == HALO_LOAD_LEVEL_LEVELS && halo_load_level_cards(custom_campaign_maps) > HALO_LOAD_LEVEL_LEVELS;
}

/* whether the entry's choice is remembered for the next visit (game.map_family, game.map_source): a host's CREATE
only, where every tab can be chosen */
static inline int halo_map_tabs_remembers(enum halo_map_tabs_entry entry)
{
	return entry == HALO_MAP_TABS_HOST;
}

/* a row before its first visit: both groups whole, MULTIPLAYER and ORIGINAL selected */
static inline struct halo_ui_chip_row halo_map_tabs_row(void)
{
	struct halo_ui_chip_row row;

	memset(&row, 0, sizeof(row));
	row.groups = HALO_MAP_TABS_GROUPS;
	row.group[HALO_MAP_TABS_FAMILY].count = row.group[HALO_MAP_TABS_SOURCE].count = 2;
	row.group[HALO_MAP_TABS_FAMILY].enabled = row.group[HALO_MAP_TABS_SOURCE].enabled = 3u;
	row.group[HALO_MAP_TABS_FAMILY].selected = HALO_MAP_TABS_MULTIPLAYER;
	row.group[HALO_MAP_TABS_SOURCE].selected = HALO_MAP_TABS_ORIGINAL;
	row.last_group = -1;
	return row;
}

static inline int halo_map_tabs_campaign(struct halo_ui_chip_row const *row)
{
	return row->group[HALO_MAP_TABS_FAMILY].selected == HALO_MAP_TABS_CAMPAIGN;
}

/* Which tabs are enabled, from the context: the families the entry offers, and its sources, CUSTOM only when the
family chosen has custom maps (or when it is all the entry offers: its list is empty then); a selected tab that is
disabled now moves to its group's first enabled one (the family first, so the source follows the family it settles
on). Returns a bit for each group whose selection moved. */
static inline unsigned halo_map_tabs_apply(struct halo_ui_chip_row *row, struct halo_map_tabs_context const *context)
{
	unsigned moved, sources;

	row->hidden = context->family_hidden ? 1u << HALO_MAP_TABS_FAMILY : 0u;
	row->group[HALO_MAP_TABS_FAMILY].enabled = context->families & 3u;
	row->group[HALO_MAP_TABS_SOURCE].enabled = 0u;
	moved = halo_ui_chip_row_settle(row);
	sources = context->sources & (1u << HALO_MAP_TABS_ORIGINAL |
		((halo_map_tabs_campaign(row) ? context->custom_campaign : context->custom_multiplayer) > 0 ?
		1u << HALO_MAP_TABS_CUSTOM : 0u));
	row->group[HALO_MAP_TABS_SOURCE].enabled = sources ? sources : context->sources & 3u;
	return moved | halo_ui_chip_row_settle(row);
}

/* The kind of map the strip lists, in the map lists' order (menu_functions.c MAP_KIND_*): the campaign's levels, the
original multiplayer maps, custom campaign maps, custom multiplayer maps. */
static inline int halo_map_tabs_kind(struct halo_ui_chip_row const *row)
{
	return (row->group[HALO_MAP_TABS_SOURCE].selected == HALO_MAP_TABS_CUSTOM ? 2 : 0) +
		(halo_map_tabs_campaign(row) ? 0 : 1);
}

/* the setting's word for a group's tab (game.map_family, game.map_source) */
static inline char const *halo_map_tabs_name(int group, int tab)
{
	if (group == HALO_MAP_TABS_FAMILY)
		return tab == HALO_MAP_TABS_CAMPAIGN ? "campaign" : "multiplayer";
	return tab == HALO_MAP_TABS_CUSTOM ? "custom" : "original";
}

/* the tab a setting's word names, else -1 (nothing remembered) */
static inline int halo_map_tabs_parse(int group, char const *text)
{
	int tab;

	for (tab = 0; text && tab < 2; tab++)
	{
		if (!strcmp(text, halo_map_tabs_name(group, tab)))
			return tab;
	}
	return -1;
}

/* The starting selection: the remembered tabs (-1 where nothing is remembered: MULTIPLAYER, ORIGINAL), then settled
for the context. */
static inline void halo_map_tabs_start(struct halo_ui_chip_row *row, struct halo_map_tabs_context const *context,
	int family, int source)
{
	*row = halo_map_tabs_row();
	if (family >= 0 && family < 2)
		row->group[HALO_MAP_TABS_FAMILY].selected = family;
	if (source >= 0 && source < 2)
		row->group[HALO_MAP_TABS_SOURCE].selected = source;
	halo_map_tabs_apply(row, context);
}

/* whether a map chosen (a campaign map or not) is of the family the chip says */
static inline int halo_map_tabs_family_agrees(struct halo_ui_chip_row const *row, int campaign_map)
{
	return !campaign_map == !halo_map_tabs_campaign(row);
}

#endif
