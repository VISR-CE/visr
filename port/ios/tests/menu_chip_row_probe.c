/* Probe for halo_ui_chip_row.h: the chip row's rules over rows with disabled members and dead groups at the start,
the middle and the end, the browser's row (one group of three tabs and an action) and the map pickers' (two groups of
two tabs, and one group each in two stacked rows). Run by tools/test_chip_rows.py. */
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "halo_ui_chip_row.h"

static int failures;

static void check(int ok, char const *what)
{
	if (!ok)
	{
		fprintf(stderr, "menu_chip_row_probe: %s\n", what);
		failures++;
	}
}

/* a row of `groups` groups of `tabs` tabs each and `actions` actions, all enabled, the first tab of each selected */
static struct halo_ui_chip_row row_of(int groups, int tabs, int actions)
{
	struct halo_ui_chip_row row;
	int group;

	memset(&row, 0, sizeof(row));
	row.groups = groups;
	for (group = 0; group < groups; group++)
	{
		row.group[group].count = tabs;
		row.group[group].enabled = (1u << tabs) - 1;
	}
	row.actions = actions;
	row.actions_enabled = (1u << actions) - 1;
	row.last_group = -1;
	return row;
}

/* the members in order, as the generator places them */
static int members_of(struct halo_ui_chip_row const *row, int *groups, int *indexes)
{
	int count = 0, group, index;

	for (group = 0; group < row->groups; group++)
	{
		for (index = 0; index < row->group[group].count; index++)
		{
			groups[count] = group;
			indexes[count++] = index;
		}
	}
	for (index = 0; index < row->actions; index++)
	{
		groups[count] = -1;
		indexes[count++] = index;
	}
	return count;
}

static void check_frames(void)
{
	/* the browser's frame index, selected + 2 * focused, unchanged; disabled its own */
	check(halo_ui_chip_frame(0, 0, 1) == 0 && halo_ui_chip_frame(1, 0, 1) == 1 && halo_ui_chip_frame(0, 1, 1) == 2 &&
		halo_ui_chip_frame(1, 1, 1) == 3, "frame is selected + 2 * focused");
	check(halo_ui_chip_frame(0, 0, 0) == HALO_UI_CHIP_FRAME_DISABLED &&
		halo_ui_chip_frame(1, 1, 0) == HALO_UI_CHIP_FRAME_DISABLED, "a disabled chip draws its own frame");
}

static void check_stepping(void)
{
	int groups[16], indexes[16], count, from, member;
	struct halo_ui_chip_row row = row_of(1, 3, 1);

	/* the browser's row: every member in turn, wrapping both ways */
	count = members_of(&row, groups, indexes);
	for (from = 0; from < count; from++)
	{
		check(halo_ui_chip_step(&row, groups, indexes, count, from, 1) == (from + 1) % count, "right steps one");
		check(halo_ui_chip_step(&row, groups, indexes, count, from, -1) == (from + count - 1) % count, "left steps one");
	}
	/* a disabled tab at the start, the middle and the end of a group of four is passed over both ways */
	for (member = 0; member < 4; member++)
	{
		row = row_of(1, 4, 0);
		row.group[0].enabled &= ~(1u << member);
		row.group[0].selected = member == 0 ? 1 : 0;
		count = members_of(&row, groups, indexes);
		for (from = 0; from < count; from++)
		{
			int right = halo_ui_chip_step(&row, groups, indexes, count, from, 1);
			int left = halo_ui_chip_step(&row, groups, indexes, count, from, -1);

			check(right != member && left != member, "a disabled tab is passed over");
			check(right == (from + 1) % count || ((from + 1) % count == member && right == (from + 2) % count),
				"right passes over exactly the disabled tab");
			check(left == (from + count - 1) % count || ((from + count - 1) % count == member &&
				left == (from + count - 2) % count), "left passes over exactly the disabled tab");
		}
	}
	/* a dead group (one enabled tab) first, in the middle and last: its tabs are passed over */
	for (member = 0; member < 3; member++)
	{
		int dead = member;

		row = row_of(3, 2, 0);
		row.group[dead].enabled = 1u;
		count = members_of(&row, groups, indexes);
		for (from = 0; from < count; from++)
		{
			int to = halo_ui_chip_step(&row, groups, indexes, count, from, 1);

			check(groups[to] != dead, "a dead group's tabs are passed over going right");
			to = halo_ui_chip_step(&row, groups, indexes, count, from, -1);
			check(groups[to] != dead, "a dead group's tabs are passed over going left");
		}
		check(!halo_ui_chip_group_live(&row, dead) && halo_ui_chip_row_live(&row), "one dead group leaves the row live");
	}
	/* a row whose members are all passed over but one does not loop: it stays put, or lands on that one */
	row = row_of(2, 2, 1);
	row.group[0].enabled = row.group[1].enabled = 1u;
	count = members_of(&row, groups, indexes);
	for (from = 0; from < count; from++)
		check(halo_ui_chip_step(&row, groups, indexes, count, from, 1) == count - 1, "only the action takes the focus");
	row.actions_enabled = 0;
	for (from = 0; from < count; from++)
		check(halo_ui_chip_step(&row, groups, indexes, count, from, 1) == from, "nothing to step to stays put");
}

static void check_enter_and_select(void)
{
	struct halo_ui_chip_row row = row_of(2, 2, 0);

	/* first visit: the first live group; after a choice, that group */
	check(halo_ui_chip_enter_group(&row) == 0, "enter: the first live group");
	check(halo_ui_chip_select(&row, 1, 1) && row.group[1].selected == 1 && row.last_group == 1, "A selects");
	check(halo_ui_chip_enter_group(&row) == 1, "enter: the group last acted on");
	check(row.group[0].selected == 0, "a choice in one group leaves the other's");
	check(!halo_ui_chip_select(&row, 1, 1), "A on the selected tab does nothing");
	/* the group last acted on goes dead: the first live one */
	row.group[1].enabled = 2u;
	check(halo_ui_chip_enter_group(&row) == 0, "enter: a dead last group falls back to the first live one");
	check(!halo_ui_chip_select(&row, 1, 0), "A on a disabled tab does nothing");
	/* a dead row: no group to enter and no action */
	row.group[0].enabled = 1u;
	check(!halo_ui_chip_row_live(&row) && halo_ui_chip_enter_group(&row) < 0 && halo_ui_chip_enter_action(&row) < 0,
		"a dead row takes no focus");
	/* a row of dead groups with an enabled action enters on the action */
	row.actions = 1;
	row.actions_enabled = 1u;
	check(halo_ui_chip_row_live(&row) && halo_ui_chip_enter_action(&row) == 0, "a live action keeps the row live");
}

static void check_settle(void)
{
	struct halo_ui_chip_row row = row_of(2, 2, 0);
	unsigned moved;

	/* CUSTOM selected, then its last map goes: ORIGINAL */
	row.group[1].selected = 1;
	check(halo_ui_chip_row_valid(&row), "valid as made");
	row.group[1].enabled = 1u;
	check(!halo_ui_chip_row_valid(&row), "a disabled selected tab is invalid");
	moved = halo_ui_chip_row_settle(&row);
	check(moved == 2u && row.group[1].selected == 0 && halo_ui_chip_row_valid(&row), "settle selects the first enabled tab");
	check(halo_ui_chip_row_settle(&row) == 0, "a settled row stays");
	/* the first tab disabled: the second */
	row.group[0].enabled = 2u;
	moved = halo_ui_chip_row_settle(&row);
	check(moved == 1u && row.group[0].selected == 1, "settle skips a disabled first tab");
	row.group[0].enabled = 0;
	check(!halo_ui_chip_row_valid(&row), "a group with no enabled tab is invalid");
}

static void check_hidden(void)
{
	int groups[16], indexes[16], count, from;
	struct halo_ui_chip_row row = row_of(2, 2, 0);

	/* the map pickers' row with its first group hidden: never live, passed over, never entered or held */
	row.hidden = 1u;
	count = members_of(&row, groups, indexes);
	check(!halo_ui_chip_group_live(&row, 0) && halo_ui_chip_enter_group(&row) == 1, "a hidden group is not entered");
	check(halo_ui_chip_hold_group(&row) == 1, "a hidden group does not hold the focus");
	for (from = 0; from < count; from++)
	{
		check(groups[halo_ui_chip_step(&row, groups, indexes, count, from, 1)] == 1, "right passes over a hidden group");
		check(groups[halo_ui_chip_step(&row, groups, indexes, count, from, -1)] == 1, "left passes over a hidden group");
	}
	row = row_of(2, 2, 1);
	check(halo_ui_chip_hold_group(&row) == 0, "the first group holds the focus");
}

static void check_count_looks(void)
{
	static char const *const names[HALO_UI_CHIP_COUNT_LOOKS] = { "plain", "badge", "value" };
	unsigned const captions = HALO_UI_CHIP_PART_CAPTION | HALO_UI_CHIP_PART_CAPTION_SELECTED |
		HALO_UI_CHIP_PART_ALONE | HALO_UI_CHIP_PART_ALONE_SELECTED;
	unsigned const for_selected = HALO_UI_CHIP_PART_CAPTION_SELECTED | HALO_UI_CHIP_PART_ALONE_SELECTED |
		HALO_UI_CHIP_PART_VALUE_SELECTED;
	unsigned const for_others = HALO_UI_CHIP_PART_CAPTION | HALO_UI_CHIP_PART_ALONE | HALO_UI_CHIP_PART_VALUE;
	int look, counted, selected;

	/* a setting's value names its look; no value, another word or a longer or shorter one is the chips' look */
	for (look = 0; look < HALO_UI_CHIP_COUNT_LOOKS; look++)
		check(halo_ui_chip_count_look(names[look]) == look, "a look's name chooses it");
	check(halo_ui_chip_count_look(NULL) == HALO_UI_CHIP_COUNT_PLAIN && halo_ui_chip_count_look("") ==
		HALO_UI_CHIP_COUNT_PLAIN && halo_ui_chip_count_look("badges") == HALO_UI_CHIP_COUNT_PLAIN &&
		halo_ui_chip_count_look("val") == HALO_UI_CHIP_COUNT_PLAIN && halo_ui_chip_count_look("Badge") ==
		HALO_UI_CHIP_COUNT_PLAIN, "anything else is the plain look");
	/* (one past the looks too: a look nothing names draws as a whole chip, never as no caption) */
	for (look = 0; look <= HALO_UI_CHIP_COUNT_LOOKS; look++)
		for (counted = 0; counted < 2; counted++)
			for (selected = 0; selected < 2; selected++)
			{
				unsigned parts = halo_ui_chip_count_parts(look, counted, selected);
				unsigned caption = parts & captions, count = parts & HALO_UI_CHIP_PARTS_COUNT_BOX;
				int beside = counted && look != HALO_UI_CHIP_COUNT_PLAIN;

				check(caption && !(caption & (caption - 1)), "a chip draws exactly one caption");
				check(!(parts & (selected ? for_others : for_selected)), "the selected tab's parts are its own");
				check(!(parts & ~(captions | HALO_UI_CHIP_PARTS_COUNT_BOX)), "no part but the chip's");
				check(beside ? count && !(count & (count - 1)) : !count,
					"the count stands beside the caption once, and only in a trial look of a counted chip");
				check(!(caption & (HALO_UI_CHIP_PART_ALONE | HALO_UI_CHIP_PART_ALONE_SELECTED)) == !beside,
					"the caption stands alone exactly when its count stands beside it");
			}
	check(halo_ui_chip_count_parts(HALO_UI_CHIP_COUNT_PLAIN, 1, 0) == HALO_UI_CHIP_PART_CAPTION &&
		halo_ui_chip_count_parts(HALO_UI_CHIP_COUNT_PLAIN, 1, 1) == HALO_UI_CHIP_PART_CAPTION_SELECTED,
		"plain: the count in the caption's own text");
	check(halo_ui_chip_count_parts(HALO_UI_CHIP_COUNT_BADGE, 1, 0) ==
		(HALO_UI_CHIP_PART_ALONE | HALO_UI_CHIP_PART_BADGE) &&
		halo_ui_chip_count_parts(HALO_UI_CHIP_COUNT_BADGE, 1, 1) ==
		(HALO_UI_CHIP_PART_ALONE_SELECTED | HALO_UI_CHIP_PART_BADGE), "badge: the same badge on every tab");
	check(halo_ui_chip_count_parts(HALO_UI_CHIP_COUNT_VALUE, 1, 0) ==
		(HALO_UI_CHIP_PART_ALONE | HALO_UI_CHIP_PART_VALUE) &&
		halo_ui_chip_count_parts(HALO_UI_CHIP_COUNT_VALUE, 1, 1) ==
		(HALO_UI_CHIP_PART_ALONE_SELECTED | HALO_UI_CHIP_PART_VALUE_SELECTED),
		"value: the value color, and the caption's color on the selected tab");
}

int main(void)
{
	check_frames();
	check_count_looks();
	check_stepping();
	check_enter_and_select();
	check_settle();
	check_hidden();
	if (failures)
		return 1;
	printf("menu_chip_row_probe: ok\n");
	return 0;
}
