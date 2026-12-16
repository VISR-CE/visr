/*
HALO_UI_GRID.H

A strip of tiles in a few rows that scrolls sideways a column at a time: the
map picker's. Items fill the strip column by column, so item 0 is the first
column's top tile and item `rows` the next column's. `columns` whole columns
show; the column beside them at either end peeks `peek` units into the strip's
frame, where the carousel's edge fade takes it out (halo_ui_carousel.h). A strip
whose whole columns do not fill its frame peeks further on the right
(`peek_far`), so a shape with wider tiles keeps the same frame and left edge.

Pure arithmetic in menu units, shared by the menus and the probes. Scroll is
how far the strip has moved, in units: one column is halo_ui_grid_pitch_x.
The map picker's own numbers are tools/menu_geometry.py's (halo_ui_map_grid).

The second half is the strip under a pointer (halo_ui_grid_pointer): what a
finger's or a mouse's press, drag, tap, hover and wheel do to the strip and
to the focus, with the drag's own physics (halo_ui_drag.h).
*/
#ifndef HALO_UI_GRID_H
#define HALO_UI_GRID_H

#include <math.h>

/* The game unit is built -std=gnu89 -D__STRICT_ANSI__ (tools/linux_build.py GAME_FLAGS), where glibc's <math.h> does not
 * define the C99 isfinite macro: the call became an implicit function, an undefined symbol at link time. The compiler
 * builtin needs no declaration and is the same on every target. (The float functions below are declared there.) */
#define HALO_UI_FINITE(v) __builtin_isfinite(v)

#include "../../linux/include/menu_geometry.h"
#include "halo_ui_drag.h"
#include "halo_ui_strip_arrows.h"

struct halo_ui_grid
{
	/* the first whole column's left and the first row's top */
	float x, y;
	float tile_width, tile_height, gap;
	/* how far a column beside the whole ones shows */
	float peek;
	int rows, columns;
	/* how far the column right of the whole ones shows, where that differs from `peek` (0: the same) */
	float peek_far;
};

struct halo_ui_grid_rect
{
	float x, y, width, height;
};

static inline struct halo_ui_grid halo_ui_map_grid(void)
{
	struct halo_ui_grid grid =
	{
		(float)MENU_MAP_GRID_X, (float)MENU_MAP_GRID_Y,
		(float)MENU_MAP_GRID_TILE_WIDTH, (float)MENU_MAP_GRID_TILE_HEIGHT, (float)MENU_MAP_GRID_GAP,
		(float)MENU_MAP_GRID_PEEK, MENU_MAP_GRID_ROWS, MENU_MAP_GRID_COLUMNS, 0.0f
	};
	return grid;
}

/* The map picker's wide shape: the same rows and frame, tiles half again as wide, for a short list. */
static inline struct halo_ui_grid halo_ui_map_grid_wide(void)
{
	struct halo_ui_grid grid = halo_ui_map_grid();
	grid.tile_width = (float)MENU_MAP_GRID_WIDE_TILE_WIDTH;
	grid.columns = MENU_MAP_GRID_WIDE_COLUMNS;
	grid.peek_far = (float)MENU_MAP_GRID_WIDE_PEEK_FAR;
	return grid;
}

/* whether a list of `count` maps shows as wide tiles: MENU_MAP_GRID_WIDE_MAX_ENTRIES or fewer */
static inline int halo_ui_map_grid_is_wide(int count)
{
	return count <= MENU_MAP_GRID_WIDE_MAX_ENTRIES;
}

/* the map picker's shape for a list of `count` maps */
static inline struct halo_ui_grid halo_ui_map_grid_for(int count)
{
	return halo_ui_map_grid_is_wide(count) ? halo_ui_map_grid_wide() : halo_ui_map_grid();
}

static inline int halo_ui_grid_valid(struct halo_ui_grid const *grid)
{
	return grid->rows > 0 && grid->columns > 0 && grid->tile_width > 0.0f && grid->tile_height > 0.0f &&
		grid->gap >= 0.0f && grid->peek >= 0.0f && grid->peek_far >= 0.0f;
}

/* the right-hand peek: `peek_far` where a shape sets one, else `peek` */
static inline float halo_ui_grid_peek_right(struct halo_ui_grid const *grid)
{
	return grid->peek_far > 0.0f ? grid->peek_far : grid->peek;
}

static inline float halo_ui_grid_pitch_x(struct halo_ui_grid const *grid)
{
	return grid->tile_width + grid->gap;
}

static inline float halo_ui_grid_pitch_y(struct halo_ui_grid const *grid)
{
	return grid->tile_height + grid->gap;
}

static inline int halo_ui_grid_column(struct halo_ui_grid const *grid, int index)
{
	return index >= 0 && grid->rows > 0 ? index / grid->rows : -1;
}

static inline int halo_ui_grid_row(struct halo_ui_grid const *grid, int index)
{
	return index >= 0 && grid->rows > 0 ? index % grid->rows : -1;
}

/* A strip never looks short: it draws at least one full page of tiles (its whole columns by its rows), and never fewer than HALO_UI_GRID_MIN_TILES. The tiles
past the last real item are placeholders: `halo_ui_grid_tiles` of them are drawn in all, and only an index below
`count` is a real item. A placeholder is not an item: nothing here focuses it, moves the focus to it, hovers it or
takes a tap for it (every rule below is given `count`, the real items, never the tiles drawn), and since a page
needs no scrolling, drawing it changes nothing about how far a strip moves. */
static inline int halo_ui_grid_page(struct halo_ui_grid const *grid)
{
	return grid->columns > 0 && grid->rows > 0 ? grid->columns * grid->rows : 0;
}

/* The fewest thumbnails a strip draws, whatever its tile shape (decided Dec 13): a shape whose page is smaller (the
wide one's four) pads past its page, and the extra placeholders show in the peek of the next column. */
#define HALO_UI_GRID_MIN_TILES 8

static inline int halo_ui_grid_tiles(struct halo_ui_grid const *grid, int count)
{
	int tiles = halo_ui_grid_page(grid);

	if (tiles < HALO_UI_GRID_MIN_TILES)
		tiles = HALO_UI_GRID_MIN_TILES;
	return count > tiles ? count : tiles;
}

static inline int halo_ui_grid_placeholder(int index, int count)
{
	return index >= (count > 0 ? count : 0);
}

/* The strip and the item above it (a chooser) share one focus. A strip with nothing in it cannot hold the focus:
nothing in it would take a button, and no direction would leave it. */
static inline int halo_ui_grid_holds_focus(int count)
{
	return count > 0;
}

/* whether Up from the strip, focused on `index` of `count`, goes to the item above it: from the top row, and from
a strip that cannot hold the focus at all */
static inline int halo_ui_grid_up_leaves(struct halo_ui_grid const *grid, int index, int count)
{
	return !halo_ui_grid_holds_focus(count) || halo_ui_grid_row(grid, index) <= 0;
}

static inline int halo_ui_grid_column_count(struct halo_ui_grid const *grid, int count)
{
	return count > 0 && grid->rows > 0 ? (count - 1) / grid->rows + 1 : 0;
}

/* the tiles the strip can show at once, whole or in part: every column that can have a part inside the frame */
static inline int halo_ui_grid_slots(struct halo_ui_grid const *grid)
{
	float pitch = halo_ui_grid_pitch_x(grid);
	float reach = (float)grid->columns * pitch - grid->gap + grid->peek + halo_ui_grid_peek_right(grid) +
		grid->tile_width;
	return pitch > 0.0f ? (int)ceilf(reach / pitch) * grid->rows : 0;
}

/* The whole columns' span, and the frame the peeks fade out in. */
static inline struct halo_ui_grid_rect halo_ui_grid_whole(struct halo_ui_grid const *grid)
{
	struct halo_ui_grid_rect rect =
	{
		grid->x, grid->y,
		(float)grid->columns * halo_ui_grid_pitch_x(grid) - grid->gap,
		(float)grid->rows * halo_ui_grid_pitch_y(grid) - grid->gap
	};
	return rect;
}

static inline struct halo_ui_grid_rect halo_ui_grid_frame(struct halo_ui_grid const *grid)
{
	struct halo_ui_grid_rect rect = halo_ui_grid_whole(grid);
	rect.x -= grid->peek;
	rect.width += grid->peek + halo_ui_grid_peek_right(grid);
	return rect;
}

/* One step of the d-pad: across is a column (stopping at either end; a step into a short last column lands on its
last tile), down and up a row of the same column (stopping at the column's ends). The item is unchanged where the
step leads nowhere, so the caller can tell a stop. */
static inline int halo_ui_grid_move(struct halo_ui_grid const *grid, int index, int count, int dx, int dy)
{
	int column, row;
	if (index < 0 || index >= count || grid->rows <= 0)
		return -1;
	column = index / grid->rows;
	row = index % grid->rows;
	if (dx)
	{
		int next = column + (dx > 0 ? 1 : -1);
		if (next >= 0 && next < halo_ui_grid_column_count(grid, count))
		{
			index = next * grid->rows + row;
			if (index >= count)
				index = count - 1;
		}
	}
	else if (dy)
	{
		int next = row + (dy > 0 ? 1 : -1);
		if (next >= 0 && next < grid->rows && index - row + next < count)
			index = index - row + next;
	}
	return index;
}

static inline int halo_ui_grid_max_first(struct halo_ui_grid const *grid, int count)
{
	int columns = halo_ui_grid_column_count(grid, count);
	return columns > grid->columns ? columns - grid->columns : 0;
}

static inline float halo_ui_grid_scroll_range(struct halo_ui_grid const *grid, int count)
{
	return halo_ui_grid_valid(grid) ? (float)halo_ui_grid_max_first(grid, count) * halo_ui_grid_pitch_x(grid) : 0.0f;
}

/* The first whole column that keeps the item's column whole, moving `first` no further than it must. */
static inline int halo_ui_grid_first_for(struct halo_ui_grid const *grid, int index, int count, int first)
{
	int column = halo_ui_grid_column(grid, index), maximum = halo_ui_grid_max_first(grid, count);
	if (first > maximum)
		first = maximum;
	if (first < 0)
		first = 0;
	if (column < 0)
		return first;
	if (column < first)
		first = column;
	else if (column >= first + grid->columns)
		first = column - grid->columns + 1;
	return first > maximum ? maximum : first;
}

/* The first whole column of a strip at rest at this scroll. */
static inline int halo_ui_grid_settled_first(struct halo_ui_grid const *grid, float scroll, int count)
{
	int first = halo_ui_grid_valid(grid) && HALO_UI_FINITE(scroll) ? (int)roundf(scroll / halo_ui_grid_pitch_x(grid)) : 0;
	int maximum = halo_ui_grid_max_first(grid, count);
	return first < 0 ? 0 : first > maximum ? maximum : first;
}

/* An item still whole after the strip moved keeps the focus; else the focus goes to its row in the nearest whole
column (the last item, where that column is short). */
static inline int halo_ui_grid_focus_in_window(struct halo_ui_grid const *grid, int index, int count, int first)
{
	int column, row;
	if (count <= 0 || grid->rows <= 0)
		return -1;
	if (index < 0)
		index = 0;
	if (index >= count)
		index = count - 1;
	column = index / grid->rows;
	row = index % grid->rows;
	if (column < first)
		column = first;
	else if (column >= first + grid->columns)
		column = first + grid->columns - 1;
	index = column * grid->rows + row;
	return index >= count ? count - 1 : index;
}

static inline struct halo_ui_grid_rect halo_ui_grid_tile_rect(struct halo_ui_grid const *grid, int index, float scroll)
{
	struct halo_ui_grid_rect rect = { 0.0f, 0.0f, 0.0f, 0.0f };
	if (index < 0 || grid->rows <= 0)
		return rect;
	rect.x = grid->x + (float)(index / grid->rows) * halo_ui_grid_pitch_x(grid) - scroll;
	rect.y = grid->y + (float)(index % grid->rows) * halo_ui_grid_pitch_y(grid);
	rect.width = grid->tile_width;
	rect.height = grid->tile_height;
	return rect;
}

/* [begin, end): the columns with any part inside the frame, peeks included. */
static inline void halo_ui_grid_visible_columns(struct halo_ui_grid const *grid, float scroll, int count,
	int *begin, int *end)
{
	int columns = halo_ui_grid_column_count(grid, count), low, high;
	float pitch;
	*begin = *end = 0;
	if (!halo_ui_grid_valid(grid) || !HALO_UI_FINITE(scroll) || columns <= 0)
		return;
	pitch = halo_ui_grid_pitch_x(grid);
	/* (a column's right edge is past the frame's left, and its left edge before the frame's right) */
	low = (int)floorf((scroll - grid->peek - grid->tile_width) / pitch) + 1;
	high = (int)ceilf((scroll + (float)grid->columns * pitch - grid->gap + halo_ui_grid_peek_right(grid)) / pitch);
	*begin = low < 0 ? 0 : low > columns ? columns : low;
	*end = high < 0 ? 0 : high > columns ? columns : high;
}

/* Whether a step of a column toward a side (-1 left, 1 right) has anywhere to go from this scroll: the strip's two
large arrows show only then (halo_ui_strip_can_step, as the carousel's). Only real items count; placeholders never
make a strip scroll. */
static inline int halo_ui_grid_can_step(struct halo_ui_grid const *grid, int side, float scroll, int count)
{
	return halo_ui_grid_valid(grid) && HALO_UI_FINITE(scroll) &&
		halo_ui_strip_can_step(side, scroll / halo_ui_grid_pitch_x(grid), (float)halo_ui_grid_max_first(grid, count));
}

/* The left edge of the large arrow on a side: outside the outermost visible column, a peek included, never past
the strip's frame or the limits given (halo_ui_strip_arrow_x, as the carousel's). `tiles` is the tiles drawn
(halo_ui_grid_tiles), so the arrows hug what shows. */
static inline float halo_ui_grid_arrow_x(struct halo_ui_grid const *grid, int side, float scroll, int tiles,
	float width, float gap, float limit_x0, float limit_x1)
{
	struct halo_ui_grid_rect frame = halo_ui_grid_frame(grid);
	float pitch = halo_ui_grid_pitch_x(grid);
	int begin, end;

	halo_ui_grid_visible_columns(grid, scroll, tiles, &begin, &end);
	if (begin >= end)
		begin = 0, end = 1;
	return halo_ui_strip_arrow_x(side, grid->x + (float)begin * pitch - scroll,
		grid->x + (float)(end - 1) * pitch - scroll + grid->tile_width, frame.x, frame.x + frame.width,
		width, gap, limit_x0, limit_x1);
}

/* A whole tile takes a tap as its own; a peek only moves the strip toward it. */
static inline int halo_ui_grid_tile_whole(struct halo_ui_grid const *grid, int index, float scroll)
{
	struct halo_ui_grid_rect rect = halo_ui_grid_tile_rect(grid, index, scroll), whole = halo_ui_grid_whole(grid);
	return index >= 0 && rect.x >= whole.x - 0.5f && rect.x + rect.width <= whole.x + whole.width + 0.5f;
}

/* The item drawn under a point, whole or peeking: -1 in a gap, outside the frame, or past the last item. */
static inline int halo_ui_grid_hit_test(struct halo_ui_grid const *grid, float x, float y, int count, float scroll)
{
	struct halo_ui_grid_rect frame;
	float local_x, local_y, pitch_x, pitch_y;
	double column_position, row_position;
	int index;
	if (count <= 0 || !halo_ui_grid_valid(grid) || !HALO_UI_FINITE(x) || !HALO_UI_FINITE(y) || !HALO_UI_FINITE(scroll))
		return -1;
	frame = halo_ui_grid_frame(grid);
	if (x < frame.x || x >= frame.x + frame.width || y < frame.y || y >= frame.y + frame.height)
		return -1;
	pitch_x = halo_ui_grid_pitch_x(grid);
	pitch_y = halo_ui_grid_pitch_y(grid);
	local_x = x - grid->x + scroll;
	local_y = y - grid->y;
	if (local_x < 0.0f || local_y < 0.0f || !HALO_UI_FINITE(local_x))
		return -1;
	column_position = floor((double)local_x / pitch_x);
	row_position = floor((double)local_y / pitch_y);
	/* (checked before multiplying, so a far scroll cannot overflow) */
	if (column_position >= (double)halo_ui_grid_column_count(grid, count) || row_position >= (double)grid->rows ||
		local_x - column_position * pitch_x >= grid->tile_width ||
		local_y - row_position * pitch_y >= grid->tile_height)
		return -1;
	index = (int)column_position * grid->rows + (int)row_position;
	return index < count ? index : -1;
}

/* ---- the strip under a pointer */

struct halo_ui_grid_strip
{
	struct halo_ui_drag drag;
	/* the first whole column the strip is at or going to */
	int first;
	/* a press on the strip, held to its release */
	int captured, was_held;
	/* the focus goes along with a strip the pointer moved, once it is at rest */
	int follow;
	/* the last step's mark for the large arrows' pressed frame (halo_ui_strip_arrow_frames) */
	short arrow_flash;
};

/* one frame of the pointer, in menu units (halo_ui_pointer.h's, as the screen's code passes it on) */
struct halo_ui_grid_input
{
	float x, y, click_x, click_y;
	int held, clicks, moved, wheel_steps;
	/* a finger (which does not hover, and whose drags the host also reports as wheel steps), not a mouse */
	int finger;
	/* a swipe in from the screen's edge: BACK, whatever it crossed */
	int back;
	/* how far a press may move and still be a tap; the seconds since the last frame */
	float slop, dt;
};

struct halo_ui_grid_result
{
	/* the strip took the pointer: the lists and buttons under it do not see this frame's */
	int taken;
	/* the item to focus, and the item to focus and open (-1: none) */
	int focus, open;
	/* the strip was sent a column over by a tap on a peek or by the wheel */
	int stepped;
};

static inline void halo_ui_grid_strip_reset(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip,
	int index, int count)
{
	strip->first = halo_ui_grid_first_for(grid, index, count, 0);
	halo_ui_drag_reset(&strip->drag, (float)strip->first * halo_ui_grid_pitch_x(grid));
	strip->captured = strip->was_held = strip->follow = 0;
	strip->arrow_flash = 0;
}

/* the strip's first whole column becomes `first`; a change marks the arrow on that side as pressed */
static inline void halo_ui_grid_strip_move_first(struct halo_ui_grid_strip *strip, int first)
{
	if (first != strip->first)
		strip->arrow_flash = halo_ui_strip_arrow_flash(first - strip->first);
	strip->first = first;
}

/* The strip glides to where the item is whole (the d-pad's), the focus already on it. */
static inline void halo_ui_grid_strip_reveal(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip,
	int index, int count)
{
	strip->follow = 0;
	halo_ui_grid_strip_move_first(strip, halo_ui_grid_first_for(grid, index, count, strip->first));
	halo_ui_drag_glide(&strip->drag, (float)strip->first * halo_ui_grid_pitch_x(grid));
}

/* The strip glides to a first whole column; the focus goes along once it is there. */
static inline void halo_ui_grid_strip_glide(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip,
	int first, int count)
{
	int maximum = halo_ui_grid_max_first(grid, count);
	halo_ui_grid_strip_move_first(strip, first < 0 ? 0 : first > maximum ? maximum : first);
	strip->follow = 1;
	halo_ui_drag_glide(&strip->drag, (float)strip->first * halo_ui_grid_pitch_x(grid));
}

/* The strip glides one column toward a side (-1 left, 1 right) from where it is going: a tap on a peek, or a
click on a large arrow. */
static inline void halo_ui_grid_strip_step_toward(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip,
	int side, int count)
{
	halo_ui_grid_strip_glide(grid, strip,
		halo_ui_grid_settled_first(grid, strip->drag.target, count) + (side < 0 ? -1 : 1), count);
}

/* Each frame: the strip moves on, and the focused item is returned: the one given, or, when a strip the pointer
moved has come to rest, the item the focus goes to (halo_ui_grid_focus_in_window). */
static inline int halo_ui_grid_strip_step(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip,
	float dt, int index, int count)
{
	halo_ui_drag_step(&strip->drag, dt);
	if (strip->follow && !strip->captured && strip->drag.state == HALO_UI_DRAG_IDLE)
	{
		strip->first = halo_ui_grid_settled_first(grid, strip->drag.offset, count);
		strip->follow = 0;
		if (count > 0)
			return halo_ui_grid_focus_in_window(grid, index, count, strip->first);
	}
	return index;
}

static inline int halo_ui_grid_in_frame(struct halo_ui_grid const *grid, float x, float y)
{
	struct halo_ui_grid_rect frame = halo_ui_grid_frame(grid);
	return x >= frame.x && x < frame.x + frame.width && y >= frame.y && y < frame.y + frame.height;
}

/* a tap or a click: a whole tile is focused and opened; a tile peeking in at an end only brings its column in */
static inline void halo_ui_grid_tap(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip,
	float x, float y, int count, struct halo_ui_grid_result *result)
{
	int hit = halo_ui_grid_hit_test(grid, x, y, count, strip->drag.offset);

	if (hit < 0)
		return;
	if (halo_ui_grid_tile_whole(grid, hit, strip->drag.offset))
	{
		strip->follow = 0;
		result->open = hit;
	}
	else
	{
		int first = halo_ui_grid_settled_first(grid, strip->drag.target, count);
		halo_ui_grid_strip_step_toward(grid, strip, halo_ui_grid_column(grid, hit) < first ? -1 : 1, count);
		result->stepped = 1;
	}
}

/* One frame of the pointer over a strip showing `count` items, `focused` the item with the focus (-1: the focus
is elsewhere on the screen).

A press inside the strip's frame owns the gesture to its release: moved past the slop it drags the strip, which
coasts and comes to rest on a whole column; released as a tap it acts on the tile under it (halo_ui_grid_tap).
A mouse at rest over a whole tile focuses that tile, never a neighbor: a gap, a peek or a strip still moving
focuses nothing. A mouse's wheel sends the strip a column a notch, wherever on the screen the cursor is; a
finger's wheel steps (the host's reading of its drag) are dropped. A swipe in from the screen's edge is left
alone, and ends a drag it began as. */
static inline struct halo_ui_grid_result halo_ui_grid_pointer(struct halo_ui_grid const *grid,
	struct halo_ui_grid_strip *strip, struct halo_ui_grid_input const *input, int count, int focused)
{
	struct halo_ui_grid_result result = { 0, -1, -1, 0 };
	float pitch = halo_ui_grid_pitch_x(grid), maximum = halo_ui_grid_scroll_range(grid, count);
	int pressed = input->held && !strip->was_held;

	strip->was_held = input->held ? 1 : 0;
	if (!halo_ui_grid_valid(grid))
		return result;
	if (input->back)
	{
		if (strip->captured)
			halo_ui_drag_cancel(&strip->drag, pitch, 0.0f, maximum);
		strip->captured = 0;
		return result;
	}
	if (pressed && !strip->captured && halo_ui_grid_in_frame(grid, input->x, input->y))
	{
		halo_ui_drag_press(&strip->drag, input->x, input->y);
		strip->captured = 1;
	}
	if (strip->captured)
	{
		float dt = input->dt < 0.0f ? 0.0f : input->dt > 0.1f ? 0.1f : input->dt;

		result.taken = 1;
		if (input->held)
		{
			if (halo_ui_drag_move(&strip->drag, input->x, input->y, input->slop, dt, 0.0f, maximum))
				strip->follow = 1;
		}
		else
		{
			/* (a canceled touch lifts too, but only a tap's release comes with a click) */
			int tap = halo_ui_drag_release(&strip->drag, pitch, 0.0f, maximum) && input->clicks;

			strip->captured = 0;
			strip->first = halo_ui_grid_settled_first(grid, strip->drag.target, count);
			if (tap)
				halo_ui_grid_tap(grid, strip, input->click_x, input->click_y, count, &result);
		}
		return result;
	}
	/* (a press and its lift can both come between two frames: the click alone is the tap) */
	if (input->clicks && halo_ui_grid_in_frame(grid, input->click_x, input->click_y))
	{
		result.taken = 1;
		halo_ui_grid_tap(grid, strip, input->click_x, input->click_y, count, &result);
		return result;
	}
	if (input->finger)
		return result;
	if (input->wheel_steps && count > 0)
	{
		result.taken = result.stepped = 1;
		halo_ui_grid_strip_glide(grid, strip,
			halo_ui_grid_settled_first(grid, strip->drag.target, count) - input->wheel_steps, count);
		return result;
	}
	if (input->moved && halo_ui_grid_in_frame(grid, input->x, input->y))
	{
		int hit = strip->drag.state == HALO_UI_DRAG_IDLE ?
			halo_ui_grid_hit_test(grid, input->x, input->y, count, strip->drag.offset) : -1;

		result.taken = 1;
		if (hit >= 0 && hit != focused && halo_ui_grid_tile_whole(grid, hit, strip->drag.offset))
		{
			strip->follow = 0;
			result.focus = hit;
		}
	}
	return result;
}

#endif
