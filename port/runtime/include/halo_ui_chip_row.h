/*
HALO_UI_CHIP_ROW.H

A chip row's rules (LAYOUTS.md "chip row"): tabs in groups, each group with one selected tab, then trailing actions.
The screen that owns a row holds this state; port/linux/game/menu_functions.c applies these rules to the row's
widgets (frames, captions, focus) and the engine's left and right ask it which members to pass over, so every chip
row behaves alike, whatever its screen.

- A group is live when at least two of its tabs are enabled: only then is there anything in it to choose. Left and
  right on a controller or a keyboard pass over a disabled member and over every tab of a dead group.
- A group can be hidden (a context where its choice does not apply): it is drawn nowhere and is never live, so stepping
  passes over it. Every other member stays where the menus lay it out: a group placed at the row's right end stays
  there, so a row reads the same with a group hidden or not.
- A row is live when it has a live group or an enabled action; a dead row takes no focus from a controller or a
  keyboard (a finger or a mouse can still tap its enabled members).
- Entering a row focuses the selected tab of the group last acted on, if it is still live, else of the first live
  group, else the first enabled action.
- A on a tab selects it within its group; on the tab already selected, or a disabled one, nothing happens.
- Each group's selected tab is enabled and each group has an enabled tab (halo_ui_chip_row_valid); when a change
  disables a selected tab, halo_ui_chip_row_settle selects its group's first enabled tab.
- A tab can carry a count. It stands in the caption's own text (the plain look) or, in a trial look, beside the
  caption on a badge or in the value color; halo_ui_chip_count_parts says which of a chip's parts each look draws.

Pure state, shared by the menus and port/ios/tests/menu_chip_row_probe.c.
*/
#ifndef HALO_UI_CHIP_ROW_H
#define HALO_UI_CHIP_ROW_H

#define HALO_UI_CHIP_GROUPS 4
#define HALO_UI_CHIP_TABS 8
#define HALO_UI_CHIP_ACTIONS 4
/* a row's members in order (every group's tabs, then the actions): what a caller's per-member array holds */
#define HALO_UI_CHIP_MEMBERS (HALO_UI_CHIP_GROUPS * HALO_UI_CHIP_TABS + HALO_UI_CHIP_ACTIONS)
/* the most a tab's "{count}" shows (menu_geometry.py measures the caption's width with it) */
#define HALO_UI_CHIP_COUNT_MAX 999

/* a chip's art frames (menu_geometry.py CHIP_FRAMES): rest 0, selected 1, focused + 2, disabled 4 */
#define HALO_UI_CHIP_FRAME_DISABLED 4

struct halo_ui_chip_group
{
	int count;              /* its tabs, left to right */
	int selected;           /* the one selected, 0 to count - 1 */
	unsigned enabled;       /* a bit for each tab that is enabled */
};

struct halo_ui_chip_row
{
	int groups;
	struct halo_ui_chip_group group[HALO_UI_CHIP_GROUPS];
	int actions;            /* its trailing actions */
	unsigned actions_enabled;
	int last_group;         /* the group the player last chose a tab in (-1: none yet) */
	unsigned hidden;        /* a bit for each group that is hidden */
};

static inline int halo_ui_chip_group_hidden(struct halo_ui_chip_row const *row, int group)
{
	return group >= 0 && group < HALO_UI_CHIP_GROUPS && ((row->hidden >> group) & 1u);
}

static inline int halo_ui_chip_tab_enabled(struct halo_ui_chip_row const *row, int group, int tab)
{
	return group >= 0 && group < row->groups && tab >= 0 && tab < row->group[group].count &&
		((row->group[group].enabled >> tab) & 1u);
}

static inline int halo_ui_chip_group_enabled_count(struct halo_ui_chip_row const *row, int group)
{
	int tab, count = 0;

	for (tab = 0; group >= 0 && group < row->groups && tab < row->group[group].count; tab++)
		count += halo_ui_chip_tab_enabled(row, group, tab);
	return count;
}

static inline int halo_ui_chip_group_live(struct halo_ui_chip_row const *row, int group)
{
	return !halo_ui_chip_group_hidden(row, group) && halo_ui_chip_group_enabled_count(row, group) >= 2;
}

static inline int halo_ui_chip_action_enabled(struct halo_ui_chip_row const *row, int action)
{
	return action >= 0 && action < row->actions && ((row->actions_enabled >> action) & 1u);
}

/* the group whose selected tab entering the row focuses, else -1 (then the first enabled action, if any) */
static inline int halo_ui_chip_enter_group(struct halo_ui_chip_row const *row)
{
	int group;

	if (halo_ui_chip_group_live(row, row->last_group))
		return row->last_group;
	for (group = 0; group < row->groups; group++)
	{
		if (halo_ui_chip_group_live(row, group))
			return group;
	}
	return -1;
}

/* the first enabled action, else -1 */
static inline int halo_ui_chip_enter_action(struct halo_ui_chip_row const *row)
{
	int action;

	for (action = 0; action < row->actions; action++)
	{
		if (halo_ui_chip_action_enabled(row, action))
			return action;
	}
	return -1;
}

/* the group whose selected tab holds the focus when neither the row nor its content can take it: the first shown
group, else -1 */
static inline int halo_ui_chip_hold_group(struct halo_ui_chip_row const *row)
{
	int group;

	for (group = 0; group < row->groups; group++)
	{
		if (!halo_ui_chip_group_hidden(row, group))
			return group;
	}
	return -1;
}

static inline int halo_ui_chip_row_live(struct halo_ui_chip_row const *row)
{
	return halo_ui_chip_enter_group(row) >= 0 || halo_ui_chip_enter_action(row) >= 0;
}

/* whether a controller's or a keyboard's left and right pass over a member: a tab (`group` 0 and up) that is
disabled or in a dead group, or an action (`group` -1, `index` its place among the actions) that is disabled */
static inline int halo_ui_chip_passes_over(struct halo_ui_chip_row const *row, int group, int index)
{
	if (group < 0)
		return !halo_ui_chip_action_enabled(row, index);
	return !halo_ui_chip_tab_enabled(row, group, index) || !halo_ui_chip_group_live(row, group);
}

/* the frame a member draws */
static inline int halo_ui_chip_frame(int selected, int focused, int enabled)
{
	return enabled ? (selected ? 1 : 0) + (focused ? 2 : 0) : HALO_UI_CHIP_FRAME_DISABLED;
}

/* How a tab with a count shows its count. Plain is the chips' look; the others are trials for comparison pictures
(debug.menu_chip_count, development builds only). */
enum
{
	HALO_UI_CHIP_COUNT_PLAIN, /* in the caption's own text and color, after a space */
	HALO_UI_CHIP_COUNT_BADGE, /* in a filled badge beside the caption */
	HALO_UI_CHIP_COUNT_VALUE, /* beside the caption in the other color: white (the value color) beside a blue caption,
	                             blue beside the selected tab's white caption */
	HALO_UI_CHIP_COUNT_LOOKS
};

/* a counted chip's parts (menu_geometry.py chip_parts; each widget names its part with chip_part=, enum
halo_menu_chip_part): the caption with its count in both colors, the caption alone in both colors, then the count's
box holding the count on a badge, in white (the value color) and in blue (the selected tab's count) */
enum
{
	HALO_UI_CHIP_PART_CAPTION = 1 << 0,
	HALO_UI_CHIP_PART_CAPTION_SELECTED = 1 << 1,
	HALO_UI_CHIP_PART_ALONE = 1 << 2,
	HALO_UI_CHIP_PART_ALONE_SELECTED = 1 << 3,
	HALO_UI_CHIP_PART_BADGE = 1 << 4,
	HALO_UI_CHIP_PART_VALUE = 1 << 5,
	HALO_UI_CHIP_PART_VALUE_SELECTED = 1 << 6
};
#define HALO_UI_CHIP_PARTS_COUNT_BOX \
	(HALO_UI_CHIP_PART_BADGE | HALO_UI_CHIP_PART_VALUE | HALO_UI_CHIP_PART_VALUE_SELECTED)

/* the look a setting's value names; plain for no value or one that names no look */
static inline int halo_ui_chip_count_look(char const *name)
{
	static char const *const names[HALO_UI_CHIP_COUNT_LOOKS] = { "plain", "badge", "value" };
	int look, at;

	for (look = 0; name && look < HALO_UI_CHIP_COUNT_LOOKS; look++)
	{
		for (at = 0; name[at] && name[at] == names[look][at]; at++)
			;
		if (!name[at] && !names[look][at])
			return look;
	}
	return HALO_UI_CHIP_COUNT_PLAIN;
}

/* the parts a chip draws in a look: one caption, in the selected tab's color or not, and, when the count stands
beside the caption, the count one way. A chip without a count draws plain in every look. */
static inline unsigned halo_ui_chip_count_parts(int look, int counted, int selected)
{
	if (!counted || look == HALO_UI_CHIP_COUNT_PLAIN)
		return selected ? HALO_UI_CHIP_PART_CAPTION_SELECTED : HALO_UI_CHIP_PART_CAPTION;
	return (selected ? HALO_UI_CHIP_PART_ALONE_SELECTED : HALO_UI_CHIP_PART_ALONE) |
		(look == HALO_UI_CHIP_COUNT_BADGE ? HALO_UI_CHIP_PART_BADGE :
		selected ? HALO_UI_CHIP_PART_VALUE_SELECTED : HALO_UI_CHIP_PART_VALUE);
}

/* A on a tab: selects it in its group and returns 1; 0 (nothing happens) on the tab already selected or a disabled one */
static inline int halo_ui_chip_select(struct halo_ui_chip_row *row, int group, int tab)
{
	if (!halo_ui_chip_tab_enabled(row, group, tab) || row->group[group].selected == tab)
		return 0;
	row->group[group].selected = tab;
	row->last_group = group;
	return 1;
}

/* each group's selected tab moved off a disabled tab onto its group's first enabled one; returns a bit for each
group whose selection moved */
static inline unsigned halo_ui_chip_row_settle(struct halo_ui_chip_row *row)
{
	unsigned moved = 0;
	int group, tab;

	for (group = 0; group < row->groups; group++)
	{
		if (halo_ui_chip_tab_enabled(row, group, row->group[group].selected))
			continue;
		for (tab = 0; tab < row->group[group].count; tab++)
		{
			if (halo_ui_chip_tab_enabled(row, group, tab))
			{
				row->group[group].selected = tab;
				moved |= 1u << group;
				break;
			}
		}
	}
	return moved;
}

/* the invariants: every group has an enabled tab, and its selected tab is one */
static inline int halo_ui_chip_row_valid(struct halo_ui_chip_row const *row)
{
	int group;

	if (row->groups < 0 || row->groups > HALO_UI_CHIP_GROUPS || row->actions < 0 || row->actions > HALO_UI_CHIP_ACTIONS)
		return 0;
	for (group = 0; group < row->groups; group++)
	{
		if (row->group[group].count < 1 || row->group[group].count > HALO_UI_CHIP_TABS ||
			!halo_ui_chip_tab_enabled(row, group, row->group[group].selected))
			return 0;
	}
	return 1;
}

/* The member a controller's or a keyboard's step lands on, as the engine steps a menu file's column list
(ui_widget.c goto_next_item and goto_previous_item): from member `from` of the row's `count` members, left to right
(the groups' tabs, then the actions), one way (`direction` 1 or -1), wrapping at the ends and passing over what
halo_ui_chip_passes_over says, at most `count` tries. `groups[m]` and `indexes[m]` are member m's group (-1 for an
action) and its place in it. Returns `from` itself when nothing else can take the focus. */
static inline int halo_ui_chip_step(struct halo_ui_chip_row const *row, int const *groups, int const *indexes, int count,
	int from, int direction)
{
	int member = from, tries;

	for (tries = 0; tries < count; tries++)
	{
		member = (member + direction + count) % count;
		if (!halo_ui_chip_passes_over(row, groups[member], indexes[member]))
			return member;
	}
	return from;
}

#endif
