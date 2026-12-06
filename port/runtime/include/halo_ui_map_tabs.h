/*
HALO_UI_MAP_TABS.H

The Map screen's chip row (LAYOUTS.md "chip row"; spec 2026-12-05 chip tabs, layout 1): one row of two groups,
[CAMPAIGN | MULTIPLAYER] [ORIGINAL | CUSTOM]. The two selections name the kind of map the tile strip lists, one family
from one source, so a list never mixes families. These are the row's rules over halo_ui_chip_row.h's state; the Map
screen's code (port/linux/game/menu_functions.c) applies them, and port/ios/tests/menu_map_tabs_probe.c checks them.

- CAMPAIGN is enabled only while this machine hosts a network game (co-op needs one); elsewhere the family group is
  shown with CAMPAIGN disabled, or hidden (debug.map_picker_chips 1 or 2: both go on the boards for a decision).
- CUSTOM is enabled when the chosen family has custom maps; a family chosen with none while CUSTOM is selected selects
  ORIGINAL (halo_ui_chip_row_settle).
- The family chip only filters the list: the map chosen still decides whether the hosted game is co-op, and the map's
  family is checked against the chip (halo_map_tabs_family_agrees) when it is chosen.
- The starting selection is the last one made while hosting (game.map_family and game.map_source); a remembered tab
  that is disabled now falls back to its group's first enabled tab. With nothing remembered: MULTIPLAYER and ORIGINAL.
  A visit that is not hosting never writes them.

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

/* debug.map_picker_chips: off (the map-kind chooser), or the chip row with CAMPAIGN disabled, or the family group
hidden, where this machine is not hosting */
enum { HALO_MAP_TABS_OFF, HALO_MAP_TABS_CAMPAIGN_DISABLED, HALO_MAP_TABS_FAMILY_HIDDEN };

/* what the row's state is decided from */
struct halo_map_tabs_context
{
	int hosting;                /* this machine hosts a network game */
	int variant;                /* debug.map_picker_chips */
	int custom_campaign;        /* the custom maps of each family */
	int custom_multiplayer;
};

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

/* Which tabs are enabled and whether the family group shows, from the context; a selection on a tab disabled now
moves to its group's first enabled tab, the family first (CUSTOM's state follows the family chosen). Returns a bit
for each group whose selection moved. */
static inline unsigned halo_map_tabs_apply(struct halo_ui_chip_row *row, struct halo_map_tabs_context const *context)
{
	unsigned moved;

	row->group[HALO_MAP_TABS_FAMILY].enabled = (context->hosting ? 1u << HALO_MAP_TABS_CAMPAIGN : 0u) |
		1u << HALO_MAP_TABS_MULTIPLAYER;
	row->hidden = !context->hosting && context->variant == HALO_MAP_TABS_FAMILY_HIDDEN ? 1u << HALO_MAP_TABS_FAMILY : 0u;
	/* (the source group whole while the family settles, so only the family's selection can move here) */
	row->group[HALO_MAP_TABS_SOURCE].enabled = 3u;
	moved = halo_ui_chip_row_settle(row);
	row->group[HALO_MAP_TABS_SOURCE].enabled = 1u << HALO_MAP_TABS_ORIGINAL |
		((halo_map_tabs_campaign(row) ? context->custom_campaign : context->custom_multiplayer) > 0 ?
		1u << HALO_MAP_TABS_CUSTOM : 0u);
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

/* whether a choice made in this context is remembered: only while hosting, so a visit that offers one family leaves
the hosting choice alone */
static inline int halo_map_tabs_remembers(struct halo_map_tabs_context const *context)
{
	return context->hosting;
}

/* whether a map chosen (a campaign map or not) is of the family the chip says */
static inline int halo_map_tabs_family_agrees(struct halo_ui_chip_row const *row, int campaign_map)
{
	return !campaign_map == !halo_map_tabs_campaign(row);
}

#endif
