/* Probe for halo_ui_map_tabs.h: the Map screen's chip row from every entry (a host's CREATE, a host between rounds of
a co-op or a multiplayer game, split screen, LOAD LEVEL's CUSTOM CAMPAIGN card) with 0, 1 and 9 custom maps of each
family: the tabs offered are the entry's and no others, CUSTOM's state follows the family chosen, the kind listed is
always of the family the chip says, a choice in one group leaves the other's, the family group hides only for the
custom campaign entry, only a host's CREATE remembers, and the starting selection is the remembered one where the entry
offers it, settled, else the entry's first tabs. Run by tools/test_chip_rows.py. */
#include <stdio.h>
#include <string.h>

#include "halo_ui_map_tabs.h"

static int failures;

static void check(int ok, char const *what)
{
	if (!ok)
	{
		fprintf(stderr, "menu_map_tabs_probe: %s\n", what);
		failures++;
	}
}

/* the map lists' kinds (menu_functions.c MAP_KIND_*) */
enum { KIND_CAMPAIGN, KIND_MULTIPLAYER, KIND_CUSTOM_CAMPAIGN, KIND_CUSTOM_MULTIPLAYER };

static int kind_campaign(int kind)
{
	return kind == KIND_CAMPAIGN || kind == KIND_CUSTOM_CAMPAIGN;
}

static int kind_custom(int kind)
{
	return kind >= KIND_CUSTOM_CAMPAIGN;
}

/* the families each entry offers (a bit for each), the sources, and whether the family group shows, as the spec's
table has them (2026-12-06 select map everywhere) */
static unsigned offered_families(int entry, int hosted_campaign)
{
	switch (entry)
	{
	case HALO_MAP_TABS_HOST_BETWEEN_ROUNDS: return 1u << (hosted_campaign ? HALO_MAP_TABS_CAMPAIGN : HALO_MAP_TABS_MULTIPLAYER);
	case HALO_MAP_TABS_SPLIT_SCREEN: return 1u << HALO_MAP_TABS_MULTIPLAYER;
	case HALO_MAP_TABS_CUSTOM_CAMPAIGN: return 1u << HALO_MAP_TABS_CAMPAIGN;
	default: return 3u;
	}
}

static unsigned offered_sources(int entry)
{
	return entry == HALO_MAP_TABS_CUSTOM_CAMPAIGN ? 1u << HALO_MAP_TABS_CUSTOM : 3u;
}

/* what holds after every change, from any entry, in any context */
static void check_settled(struct halo_ui_chip_row const *row, struct halo_map_tabs_context const *context, int entry,
	int hosted_campaign)
{
	int kind = halo_map_tabs_kind(row), tab;
	int customs = halo_map_tabs_campaign(row) ? context->custom_campaign : context->custom_multiplayer;
	unsigned families = offered_families(entry, hosted_campaign), sources = offered_sources(entry);

	check(halo_ui_chip_row_valid(row), "the row's invariants hold, in every entry with any custom maps or none");
	for (tab = 0; tab < 2; tab++)
		check(halo_ui_chip_tab_enabled(row, HALO_MAP_TABS_FAMILY, tab) == ((families >> tab) & 1u),
			"a family can be chosen exactly when the entry offers it");
	check(halo_ui_chip_tab_enabled(row, HALO_MAP_TABS_SOURCE, HALO_MAP_TABS_CUSTOM) ==
		(((sources >> HALO_MAP_TABS_CUSTOM) & 1u) && (customs > 0 || !(sources & 1u << HALO_MAP_TABS_ORIGINAL))),
		"CUSTOM is enabled exactly when the entry offers it and the family chosen has custom maps, or it is the entry's "
		"only source (the custom campaign entry with its maps gone: an empty list)");
	check(halo_ui_chip_tab_enabled(row, HALO_MAP_TABS_SOURCE, HALO_MAP_TABS_ORIGINAL) ==
		((sources >> HALO_MAP_TABS_ORIGINAL) & 1u), "ORIGINAL is enabled exactly when the entry offers it");
	check((families >> row->group[HALO_MAP_TABS_FAMILY].selected) & 1u, "the family selected is one the entry offers");
	check(halo_map_tabs_family_agrees(row, kind_campaign(kind)) && !halo_map_tabs_family_agrees(row, !kind_campaign(kind)),
		"the kind listed is the family the chip says");
	check(kind_custom(kind) == (row->group[HALO_MAP_TABS_SOURCE].selected == HALO_MAP_TABS_CUSTOM),
		"the kind listed is the source the chip says");
	check(halo_ui_chip_group_hidden(row, HALO_MAP_TABS_FAMILY) == (entry == HALO_MAP_TABS_CUSTOM_CAMPAIGN) &&
		!halo_ui_chip_group_hidden(row, HALO_MAP_TABS_SOURCE), "the family group hides for the custom campaign entry only");
	check(halo_map_tabs_remembers(entry) == (entry == HALO_MAP_TABS_HOST), "only a host's CREATE remembers");
}

static void check_contexts(void)
{
	static int const counts[] = { 0, 1, 9 };
	int entry, hosted, campaign, multiplayer, family, source;

	for (entry = HALO_MAP_TABS_HOST; entry <= HALO_MAP_TABS_CUSTOM_CAMPAIGN; entry++)
	for (hosted = 0; hosted < 2; hosted++)
	for (campaign = 0; campaign < 3; campaign++)
	for (multiplayer = 0; multiplayer < 3; multiplayer++)
	for (family = -1; family < 2; family++)
	for (source = -1; source < 2; source++)
	{
		struct halo_map_tabs_context context = halo_map_tabs_entry_context((enum halo_map_tabs_entry)entry,
			counts[campaign], counts[multiplayer], hosted);
		unsigned families = offered_families(entry, hosted);
		struct halo_ui_chip_row row;
		int tab, customs;

		/* the start: remembered where the entry offers it, settled; else the entry's first tabs (MULTIPLAYER and
		ORIGINAL for a host with nothing remembered) */
		halo_map_tabs_start(&row, &context, family, source);
		check_settled(&row, &context, entry, hosted);
		check(row.group[HALO_MAP_TABS_FAMILY].selected == (families == 3u ?
			(family == HALO_MAP_TABS_CAMPAIGN ? HALO_MAP_TABS_CAMPAIGN : HALO_MAP_TABS_MULTIPLAYER) :
			(families == 1u ? HALO_MAP_TABS_CAMPAIGN : HALO_MAP_TABS_MULTIPLAYER)),
			"the family starts as remembered, else MULTIPLAYER, or the entry's one family");
		customs = halo_map_tabs_campaign(&row) ? context.custom_campaign : context.custom_multiplayer;
		check((row.group[HALO_MAP_TABS_SOURCE].selected == HALO_MAP_TABS_CUSTOM) ==
			(entry == HALO_MAP_TABS_CUSTOM_CAMPAIGN || (source == HALO_MAP_TABS_CUSTOM && customs > 0)),
			"the source starts as remembered when it can, else ORIGINAL; CUSTOM for the custom campaign entry");
		check(row.last_group == -1, "a start is no choice");
		/* a choice in each group: the other group's selection stays unless the family leaves CUSTOM with no maps */
		for (tab = 0; tab < 2; tab++)
		{
			struct halo_ui_chip_row before = row;
			int chose = halo_ui_chip_select(&row, HALO_MAP_TABS_FAMILY, tab);

			halo_map_tabs_apply(&row, &context);
			check_settled(&row, &context, entry, hosted);
			check(chose == (tab != before.group[HALO_MAP_TABS_FAMILY].selected &&
				halo_ui_chip_tab_enabled(&before, HALO_MAP_TABS_FAMILY, tab)), "A chooses an enabled tab not chosen");
			check(row.group[HALO_MAP_TABS_SOURCE].selected == before.group[HALO_MAP_TABS_SOURCE].selected ||
				!halo_ui_chip_tab_enabled(&row, HALO_MAP_TABS_SOURCE, HALO_MAP_TABS_CUSTOM),
				"a family chosen leaves the source, but for CUSTOM with no maps");
			before = row;
			chose = halo_ui_chip_select(&row, HALO_MAP_TABS_SOURCE, tab);
			halo_map_tabs_apply(&row, &context);
			check_settled(&row, &context, entry, hosted);
			check(row.group[HALO_MAP_TABS_FAMILY].selected == before.group[HALO_MAP_TABS_FAMILY].selected,
				"a source chosen leaves the family");
			check(!chose || row.last_group == HALO_MAP_TABS_SOURCE, "a choice is the group last acted on");
		}
	}
}

static void check_rescan(void)
{
	struct halo_map_tabs_context context = halo_map_tabs_entry_context(HALO_MAP_TABS_HOST, 2, 0, 0);
	struct halo_ui_chip_row row;

	/* CUSTOM CAMPAIGN listed, then the last custom campaign map goes: ORIGINAL CAMPAIGN */
	halo_map_tabs_start(&row, &context, HALO_MAP_TABS_CAMPAIGN, HALO_MAP_TABS_CUSTOM);
	check(halo_map_tabs_kind(&row) == KIND_CUSTOM_CAMPAIGN, "custom campaign maps listed");
	context.custom_campaign = 0;
	check(halo_map_tabs_apply(&row, &context) == 1u << HALO_MAP_TABS_SOURCE &&
		halo_map_tabs_kind(&row) == KIND_CAMPAIGN, "a rescan with none left lists the campaign's levels");
	/* with no custom maps the source group is dead and entering goes to the family group */
	check(halo_ui_chip_row_live(&row) && halo_ui_chip_enter_group(&row) == HALO_MAP_TABS_FAMILY,
		"entering goes to the family group when the source has nothing to choose");
}

static void check_words(void)
{
	int group, tab;

	for (group = 0; group < HALO_MAP_TABS_GROUPS; group++)
	{
		for (tab = 0; tab < 2; tab++)
			check(halo_map_tabs_parse(group, halo_map_tabs_name(group, tab)) == tab, "a setting's word reads back");
		check(halo_map_tabs_parse(group, "") == -1 && halo_map_tabs_parse(group, NULL) == -1 &&
			halo_map_tabs_parse(group, "coop") == -1, "nothing remembered, or a word not known, is -1");
	}
	check(strcmp(halo_map_tabs_name(HALO_MAP_TABS_FAMILY, HALO_MAP_TABS_CAMPAIGN), "campaign") == 0 &&
		strcmp(halo_map_tabs_name(HALO_MAP_TABS_SOURCE, HALO_MAP_TABS_CUSTOM), "custom") == 0,
		"the words are the settings' (port_config.c game.map_family, game.map_source)");
}

/* LOAD LEVEL's cards: the ten levels, and CUSTOM CAMPAIGN last exactly when custom campaign maps are installed */
static void check_load_level(void)
{
	int customs, card;

	for (customs = 0; customs < 3; customs++)
	{
		check(halo_load_level_cards(customs) == HALO_LOAD_LEVEL_LEVELS + (customs > 0), "the card shows with custom maps only");
		for (card = 0; card <= HALO_LOAD_LEVEL_LEVELS; card++)
			check(halo_load_level_card_is_custom(card, customs) == (customs > 0 && card == HALO_LOAD_LEVEL_LEVELS),
				"the card is the last, after every level");
		/* a rescan: the count is the cards now; a selection on a card that is gone falls back to the first level */
		for (card = -1; card <= HALO_LOAD_LEVEL_LEVELS + 1; card++)
		{
			int selected = card;

			check(halo_load_level_settle(&selected, customs) == halo_load_level_cards(customs), "the count is now's");
			check(selected == (card >= 0 && card < halo_load_level_cards(customs) ? card : 0),
				"a selection stays where its card is, else goes to the first level");
		}
	}
}

int main(void)
{
	check_load_level();
	check_contexts();
	check_rescan();
	check_words();
	if (failures)
		return 1;
	printf("menu_map_tabs_probe: ok\n");
	return 0;
}
