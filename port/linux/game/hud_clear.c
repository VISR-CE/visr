/*
HUD_CLEAR.C

What of the HUD keeps clear of a hole in the display (halo_view_display.h's
holes): the weapon's corner, the health, the motion sensor, the prompts, the
message list and the score lines (hud_group.c's groups) and the titles, timer
and notices over them are elements. An element that meets no hole, in a row
none of whose elements meets one, keeps the place it has on a display without
a hole.

The elements of a view's upper half are its top row and those of its lower
half its bottom row, and a row stays level: whatever moves an element up or
down moves its whole row by as much, so the weapon's corner and the health
keep one line (debug.hud_hole_rule, enum halo_hud_clear_rule: the row moves
toward the view's middle past the hole; or the element that meets the hole
moves sideways along its row; or the row's two sides move in toward each
other by as much). The older rule, each element for itself the shortest way
off the hole, stays for comparison.

d3d8_device.c measures each element's draws where they would be without a
hole, and draws them moved by what the last frame measured (an element's shape
changes with the weapon held or a line's length, not each frame).

An element that stops drawing (a prompt, a message that goes) is forgotten
after KEPT_FRAMES of the view's frames without a draw: until then it counts
where it last was, so one that flashes does not make its row hop; after, it
no longer holds its row moved.
*/

#include <string.h>
#include "../src/halo_stereo.h"
#include "../include/hud_clear.h"

#define VIEWS 2
#define SLOTS (HALO_HUD_GROUP_COUNT + HALO_HUD_CLEAR_COUNT)

static struct
{
	int active, view, hole_count, slot, center;
	float bounds[4], holes[HALO_VIEW_HOLES][4];
	float drawn[SLOTS][4], shift[SLOTS][2];
} clear;
static float kept[VIEWS][SLOTS][4];
/* the view's frames since each last drew; past this many it is gone (a flash is off for a few frames, never this long:
half a second at 120 frames a second, two at 30) */
#define KEPT_FRAMES 60
static unsigned char kept_age[VIEWS][SLOTS];
/* the view's rectangle each was measured in: the HUD and the overlays over it are measured in rectangles of their own,
and only what was measured in this one is laid out against it */
static float kept_bounds[VIEWS][SLOTS][4];
/* what each last moved by, as logged */
static float logged[VIEWS][SLOTS][2];

void platform_log(char const *format, ...);

/* (an edge on another's is not inside it, to a thousandth of a unit: a move's sum need not land on it exactly) */
static int meets(float const a[4], float const b[4])
{
	const float touch = 0.001f;

	return a[0] < b[2] - touch && b[0] < a[2] - touch && a[1] < b[3] - touch && b[1] < a[3] - touch;
}

void halo_hud_clear_shift(float const element[4], float const bounds[4], float const (*holes)[4], int count, float out[2])
{
	float best = 0.0f;
	int found = 0, hole, way, other, met = 0;

	out[0] = out[1] = 0.0f;
	if (!(element[2] > element[0]) || !(element[3] > element[1]))
		return;
	for (hole = 0; hole < count; hole++)
		met |= meets(element, holes[hole]);
	for (hole = 0; met && hole < count; hole++)
		for (way = 0; way < 4; way++)
		{
			/* right, left, down, up, past this hole's far edge */
			float by = holes[hole][way ^ 2] - element[way], moved[4], distance = by < 0.0f ? -by : by;
			int axis = way & 1, edge, fits = 1;

			for (edge = 0; edge < 4; edge++)
				moved[edge] = element[edge] + ((edge & 1) == axis ? by : 0.0f);
			fits = moved[0] >= bounds[0] && moved[1] >= bounds[1] && moved[2] <= bounds[2] && moved[3] <= bounds[3];
			for (other = 0; other < count; other++)
				fits = fits && !meets(moved, holes[other]);
			if (fits && (!found || distance < best))
			{
				found = 1;
				best = distance;
				out[axis] = by;
				out[!axis] = 0.0f;
			}
		}
}

static const char *const rule_names[HALO_HUD_CLEAR_RULES] = { "each", "down", "side", "in" };

int halo_hud_clear_rule_named(char const *name)
{
	int rule;

	for (rule = 0; name && rule < HALO_HUD_CLEAR_RULES; rule++)
		if (!strcmp(name, rule_names[rule]))
			return rule;
	return HALO_HUD_CLEAR_RULE_DEFAULT;
}

enum { ROW_TOP, ROW_BOTTOM, ROW_COUNT };

static int drawn(float const element[4])
{
	return element[2] > element[0] && element[3] > element[1];
}

static int row_of(float const element[4], float const bounds[4])
{
	return element[1] + element[3] <= bounds[1] + bounds[3] ? ROW_TOP : ROW_BOTTOM;
}

/* -1 left of the view's middle, 1 right of it, 0 across it */
static int side_of(float const element[4], float const bounds[4])
{
	float middle = (bounds[0] + bounds[2]) * 0.5f;

	return element[2] <= middle ? -1 : element[0] >= middle ? 1 : 0;
}

static void move(float const element[4], float const by[2], float moved[4])
{
	moved[0] = element[0] + by[0];
	moved[1] = element[1] + by[1];
	moved[2] = element[2] + by[0];
	moved[3] = element[3] + by[1];
}

/* clear of every hole, and its leading edge inside the safe rectangle (an element is where the HUD's layout put it
until it moves, so only the way it moves is held to the rectangle) */
static int placed(float const element[4], float const by[2], struct halo_hud_clear_layout const *layout,
	float const (*holes)[4], int count)
{
	float moved[4];
	int hole, axis;

	move(element, by, moved);
	for (axis = 0; axis < 2; axis++)
		if ((by[axis] > 0.0f && moved[2 | axis] > layout->safe[2 | axis]) ||
			(by[axis] < 0.0f && moved[axis] < layout->safe[axis]))
			return 0;
	for (hole = 0; hole < count; hole++)
		if (meets(moved, holes[hole]))
			return 0;
	return 1;
}

/* two elements apart before are apart after */
static int apart(float const a[4], float const a_by[2], float const b[4], float const b_by[2])
{
	float a_moved[4], b_moved[4];

	move(a, a_by, a_moved);
	move(b, b_by, b_moved);
	return meets(a, b) || !meets(a_moved, b_moved);
}

/* the row toward the view's middle, by the least that clears every one of its elements */
static int row_level(int row, int const rows[], float const (*elements)[4], int n,
	struct halo_hud_clear_layout const *layout, float const (*holes)[4], int count, float (*out)[2])
{
	float best = 0.0f;
	int found = 0, element, hole, other;

	for (element = 0; element < n; element++)
		for (hole = 0; rows[element] == row && hole < count; hole++)
		{
			float by[2] = {0.0f, row == ROW_TOP ? holes[hole][3] - elements[element][1] : holes[hole][1] - elements[element][3]};
			float distance = by[1] < 0.0f ? -by[1] : by[1];
			int fits = row == ROW_TOP ? by[1] > 0.0f : by[1] < 0.0f;

			for (other = 0; fits && other < n; other++)
				fits = rows[other] != row || placed(elements[other], by, layout, holes, count);
			if (fits && (!found || distance < best))
			{
				found = 1;
				best = distance;
			}
		}
	for (element = 0; element < n; element++)
		if (rows[element] == row)
		{
			out[element][0] = 0.0f;
			out[element][1] = found ? (row == ROW_TOP ? best : -best) : 0.0f;
		}
	return found;
}

/* each element of the row that meets a hole (met) along the row, the shortest way that keeps it off the row's others */
static int row_side(int row, int const rows[], float const (*elements)[4], int n,
	struct halo_hud_clear_layout const *layout, float const (*met)[4], float const (*holes)[4], int count, float (*out)[2])
{
	int element, hole, way, other;
	const float none[2] = {0.0f, 0.0f};

	for (element = 0; element < n; element++)
	{
		float best = 0.0f;
		int found = 0;

		if (rows[element] != row || placed(elements[element], none, layout, met, count))
			continue;
		for (hole = 0; hole < count; hole++)
			for (way = 0; way < 2; way++)
			{
				float by[2] = {way ? holes[hole][0] - elements[element][2] : holes[hole][2] - elements[element][0], 0.0f};
				float distance = by[0] < 0.0f ? -by[0] : by[0];
				int fits = placed(elements[element], by, layout, holes, count);

				for (other = 0; fits && other < n; other++)
					fits = other == element || rows[other] != row ||
						apart(elements[element], by, elements[other], out[other]);
				if (fits && (!found || distance < best))
				{
					found = 1;
					best = distance;
					out[element][0] = by[0];
				}
			}
		if (!found)
		{
			for (other = 0; other < n; other++)
				if (rows[other] == row)
					out[other][0] = 0.0f;
			return 0;
		}
	}
	return 1;
}

/* the row's left and right elements toward each other by the same, the least that clears every one of them */
static int row_in(int row, int const rows[], float const (*elements)[4], int n,
	struct halo_hud_clear_layout const *layout, float const (*holes)[4], int count, float (*out)[2])
{
	float best = 0.0f;
	int found = 0, element, hole, other, third;

	for (element = 0; element < n; element++)
		for (hole = 0; rows[element] == row && hole < count; hole++)
		{
			int side = side_of(elements[element], layout->safe);
			float in = side < 0 ? holes[hole][2] - elements[element][0] : elements[element][2] - holes[hole][0];
			int fits = side && in > 0.0f;

			for (other = 0; fits && other < n; other++)
			{
				float by[2] = {-in * side_of(elements[other], layout->safe), 0.0f};

				if (rows[other] != row)
					continue;
				fits = placed(elements[other], by, layout, holes, count);
				for (third = 0; fits && third < other; third++)
				{
					float third_by[2] = {-in * side_of(elements[third], layout->safe), 0.0f};

					fits = rows[third] != row || apart(elements[other], by, elements[third], third_by);
				}
			}
			if (fits && (!found || in < best))
			{
				found = 1;
				best = in;
			}
		}
	for (element = 0; found && element < n; element++)
		if (rows[element] == row)
			out[element][0] = -best * side_of(elements[element], layout->safe);
	return found;
}

void halo_hud_clear_shifts(struct halo_hud_clear_layout const *layout, float const (*elements)[4], int n,
	float const bounds[4], float const (*holes)[4], int count, float (*out)[2])
{
	float wide[HALO_VIEW_HOLES][4];
	int rows[SLOTS], element, hole, row, side;
	const float none[2] = {0.0f, 0.0f};

	n = n < SLOTS ? n : SLOTS;
	count = count < HALO_VIEW_HOLES ? count : HALO_VIEW_HOLES;
	for (element = 0; element < n; element++)
		out[element][0] = out[element][1] = 0.0f;
	if (!layout || layout->rule == HALO_HUD_CLEAR_EACH)
	{
		for (element = 0; element < n; element++)
			halo_hud_clear_shift(elements[element], bounds, holes, count, out[element]);
		return;
	}
	/* (an element that moves keeps the layout's gap from a hole, as from its view's edges; one that meets none stays) */
	for (hole = 0; hole < count; hole++)
		for (side = 0; side < 4; side++)
			wide[hole][side] = holes[hole][side] + (side < 2 ? -layout->gap : layout->gap);
	for (element = 0; element < n; element++)
		rows[element] = drawn(elements[element]) ? row_of(elements[element], bounds) : -1;
	for (row = 0; row < ROW_COUNT; row++)
	{
		int met = 0, solved = 0, tight;

		for (element = 0; element < n; element++)
			met |= rows[element] == row && !placed(elements[element], none, layout, holes, count);
		if (!met)
			continue;
		/* (with the gap, else right at the hole; then down, as a row with no room along itself goes: level comes first) */
		for (tight = 0; !solved && tight < 2; tight++)
		{
			float const (*around)[4] = tight ? holes : (float const (*)[4])wide;

			if (layout->rule == HALO_HUD_CLEAR_SIDE)
				solved = row_side(row, rows, elements, n, layout, holes, around, count, out);
			else if (layout->rule == HALO_HUD_CLEAR_IN)
				solved = row_in(row, rows, elements, n, layout, around, count, out);
		}
		for (tight = 0; !solved && tight < 2; tight++)
			solved = row_level(row, rows, elements, n, layout, tight ? holes : (float const (*)[4])wide, count, out);
	}
}

void halo_hud_clear_begin(int view, float const bounds[4], float const (*holes)[4], int count,
	struct halo_hud_clear_layout const *layout)
{
	float elements[SLOTS][4];
	int slot, hole, side;

	memset(&clear, 0, sizeof(clear));
	clear.slot = -1;
	if (view < 0 || view >= VIEWS || count <= 0)
		return;
	clear.active = 1;
	clear.view = view;
	clear.hole_count = count < HALO_VIEW_HOLES ? count : HALO_VIEW_HOLES;
	memcpy(clear.bounds, bounds, sizeof(clear.bounds));
	for (hole = 0; hole < clear.hole_count; hole++)
		for (side = 0; side < 4; side++)
			clear.holes[hole][side] = bounds[side & 1] + holes[hole][side] * (bounds[2 | (side & 1)] - bounds[side & 1]);
	memset(elements, 0, sizeof(elements));
	for (slot = 0; slot < SLOTS; slot++)
		if (!memcmp(kept_bounds[view][slot], bounds, sizeof(kept_bounds[view][slot])))
			memcpy(elements[slot], kept[view][slot], sizeof(elements[slot]));
	halo_hud_clear_shifts(layout, (float const (*)[4])elements, SLOTS, clear.bounds, (float const (*)[4])clear.holes,
		clear.hole_count, clear.shift);
	/* (a session's log says what moved and how far, each time that changes by a unit or more) */
	for (slot = 0; slot < SLOTS; slot++)
	{
		float dx = clear.shift[slot][0] - logged[view][slot][0], dy = clear.shift[slot][1] - logged[view][slot][1];

		if (!drawn(elements[slot]) || (dx < 1.0f && dx > -1.0f && dy < 1.0f && dy > -1.0f))
			continue;
		memcpy(logged[view][slot], clear.shift[slot], sizeof(logged[view][slot]));
		platform_log("hud hole: view %d rule %s: element %d at %.0f,%.0f to %.0f,%.0f in %.0f,%.0f to %.0f,%.0f moves %.0f,%.0f",
			view, rule_names[layout ? layout->rule : HALO_HUD_CLEAR_EACH], slot, elements[slot][0], elements[slot][1],
			elements[slot][2], elements[slot][3], bounds[0], bounds[1], bounds[2], bounds[3], clear.shift[slot][0],
			clear.shift[slot][1]);
	}
}

void halo_hud_clear_end(void)
{
	int slot;

	for (slot = 0; clear.active && slot < SLOTS; slot++)
		if (clear.drawn[slot][2] > clear.drawn[slot][0])
		{
			memcpy(kept[clear.view][slot], clear.drawn[slot], sizeof(clear.drawn[slot]));
			memcpy(kept_bounds[clear.view][slot], clear.bounds, sizeof(clear.bounds));
			kept_age[clear.view][slot] = 0;
		}
		/* (only by the frames of its own rectangle: the HUD and the overlays over it each end a span a frame) */
		else if (drawn(kept[clear.view][slot]) &&
			!memcmp(kept_bounds[clear.view][slot], clear.bounds, sizeof(clear.bounds)) &&
			++kept_age[clear.view][slot] > KEPT_FRAMES)
		{
			platform_log("hud hole: view %d: element %d gone", clear.view, slot);
			memset(kept[clear.view][slot], 0, sizeof(kept[clear.view][slot]));
			memset(logged[clear.view][slot], 0, sizeof(logged[clear.view][slot]));
			kept_age[clear.view][slot] = 0;
		}
	clear.active = 0;
}

void halo_hud_clear_element(int element)
{
	clear.slot = element < 0 ? -1 : HALO_HUD_GROUP_COUNT + element;
}

void halo_hud_clear_centered(int centered)
{
	clear.center = centered != 0;
}

static int slot_now(void)
{
	if (!clear.active || clear.center || !halo_hud_group_measuring())
		return -1;
	return clear.slot >= 0 ? clear.slot : halo_hud_group_current();
}

int halo_hud_clear_drawing(float shift[2])
{
	int slot = slot_now();

	shift[0] = shift[1] = 0.0f;
	if (slot < 0)
		return 0;
	shift[0] = clear.shift[slot][0];
	shift[1] = clear.shift[slot][1];
	return 1;
}

void halo_hud_clear_drew(float x0, float y0, float x1, float y1)
{
	int slot = slot_now();
	float *drawn;

	if (slot < 0 || !(x1 > x0) || !(y1 > y0))
		return;
	drawn = clear.drawn[slot];
	if (!(drawn[2] > drawn[0]))
	{
		drawn[0] = x0;
		drawn[1] = y0;
		drawn[2] = x1;
		drawn[3] = y1;
		return;
	}
	drawn[0] = x0 < drawn[0] ? x0 : drawn[0];
	drawn[1] = y0 < drawn[1] ? y0 : drawn[1];
	drawn[2] = x1 > drawn[2] ? x1 : drawn[2];
	drawn[3] = y1 > drawn[3] ? y1 : drawn[3];
}
