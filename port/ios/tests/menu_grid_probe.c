/* The tile strip's arithmetic (halo_ui_grid.h), checked as rules over several shapes of strip and every count of
items, not as the map picker's own numbers: every item is reachable with the d-pad and a step never wraps or skips;
the tiles drawn never overlap, stay in the frame's band and the hit test finds exactly the tile drawn under a
point; a tile is whole only between the frame's fades; the engine's slots always hold every visible tile.

Then the strip under a pointer (halo_ui_grid_pointer), for a finger and a mouse on every shape: a tap opens exactly
the whole tile under it and nothing in a gap; a tap on a peek only moves the strip; a drag never opens anything and
leaves the strip at rest on a whole column with the focus on a whole tile; hover focuses only the whole tile under
the cursor and nothing while the strip moves; the wheel moves a column a notch; a press outside the strip, and a
swipe in from the edge, are left to the rest of the screen. */
#include <assert.h>
#include <stdio.h>

#include "halo_ui_carousel.h"
#include "halo_ui_grid.h"

static void check_shape(struct halo_ui_grid const *grid)
{
	float pitch = halo_ui_grid_pitch_x(grid);
	struct halo_ui_grid_rect whole = halo_ui_grid_whole(grid), frame = halo_ui_grid_frame(grid);

	assert(halo_ui_grid_valid(grid));
	assert(frame.x == whole.x - grid->peek && frame.width == whole.width + grid->peek + halo_ui_grid_peek_right(grid));
	for (int count = 0; count <= grid->rows * (grid->columns + 5) + 1; count++)
	{
		int columns = halo_ui_grid_column_count(grid, count);
		float range = halo_ui_grid_scroll_range(grid, count);

		assert(columns * grid->rows >= count && (columns - 1) * grid->rows < count);
		assert(range == (columns > grid->columns ? (columns - grid->columns) * pitch : 0.0f));
		assert(halo_ui_grid_move(grid, count, count, 1, 0) == -1 && halo_ui_grid_move(grid, -1, count, 1, 0) == -1);
		/* the d-pad: a walk right from each row's first tile visits every column once and stops at the end; a
		step never wraps, never leaves the strip, and left undoes right wherever the row exists both sides */
		for (int index = 0; index < count; index++)
		{
			int right = halo_ui_grid_move(grid, index, count, 1, 0), left = halo_ui_grid_move(grid, index, count, -1, 0);
			int down = halo_ui_grid_move(grid, index, count, 0, 1), up = halo_ui_grid_move(grid, index, count, 0, -1);
			int column = halo_ui_grid_column(grid, index), row = halo_ui_grid_row(grid, index);

			assert(column * grid->rows + row == index);
			assert(right >= index && right < count && left <= index && left >= 0);
			assert(halo_ui_grid_column(grid, right) == (column + 1 < columns ? column + 1 : column));
			assert(halo_ui_grid_column(grid, left) == (column > 0 ? column - 1 : column));
			assert(left == index || halo_ui_grid_row(grid, left) == row);
			assert(right == index || halo_ui_grid_row(grid, right) == row || right == count - 1);
			assert(halo_ui_grid_column(grid, down) == column && halo_ui_grid_column(grid, up) == column);
			assert(down == index || down == index + 1);
			assert(up == index || up == index - 1);
			assert((up == index) == (row == 0));
			assert((down == index) == (row == grid->rows - 1 || index == count - 1));
			/* revealing an item keeps its column whole and the scroll inside its range */
			for (int first = -2; first <= columns + 2; first++)
			{
				int revealed = halo_ui_grid_first_for(grid, index, count, first);
				assert(revealed >= 0 && revealed <= halo_ui_grid_max_first(grid, count));
				assert(column >= revealed && column < revealed + grid->columns);
				assert(halo_ui_grid_tile_whole(grid, index, revealed * pitch));
				/* (no further than it must: a column already whole leaves a valid first where it was) */
				if (first >= 0 && first <= halo_ui_grid_max_first(grid, count) && column >= first &&
					column < first + grid->columns)
					assert(revealed == first);
				/* a moved strip's focus lands on a whole tile, and stays where it already was whole */
				{
					int kept = halo_ui_grid_focus_in_window(grid, index, count, revealed);
					assert(kept == index);
					kept = halo_ui_grid_focus_in_window(grid, index, count,
						first < 0 ? 0 : first > halo_ui_grid_max_first(grid, count) ? halo_ui_grid_max_first(grid, count) : first);
					assert(kept >= 0 && kept < count);
				}
			}
		}
		assert(halo_ui_grid_focus_in_window(grid, 0, 0, 0) == -1);
		/* drawing and hit testing, at rest on every column, between columns, and pulled past both ends */
		for (float scroll = -1.5f * pitch; scroll <= range + 1.5f * pitch; scroll += pitch / 8.0f)
		{
			int begin, end, drawn = 0;

			halo_ui_grid_visible_columns(grid, scroll, count, &begin, &end);
			assert(begin >= 0 && end <= columns && begin <= end);
			assert((end - begin) * grid->rows <= halo_ui_grid_slots(grid));
			for (int index = 0; index < count; index++)
			{
				struct halo_ui_grid_rect rect = halo_ui_grid_tile_rect(grid, index, scroll);
				int column = halo_ui_grid_column(grid, index);
				int in_frame = rect.x + rect.width > frame.x && rect.x < frame.x + frame.width;
				int whole_tile = halo_ui_grid_tile_whole(grid, index, scroll);

				/* the visible range is exactly the columns with a part in the frame */
				assert(in_frame == (column >= begin && column < end));
				drawn += in_frame;
				assert(rect.y >= frame.y && rect.y + rect.height <= frame.y + frame.height + 0.01f);
				/* a whole tile is clear of both fades, so the carousel's fade leaves it opaque */
				if (whole_tile)
				{
					assert(in_frame);
					assert(halo_ui_carousel_fade(rect.x, frame.x, frame.x + frame.width) >= 1.0f - 0.01f ||
						grid->peek < HALO_UI_CAROUSEL_FADE_WIDTH);
					assert(rect.x >= whole.x - 0.5f && rect.x + rect.width <= whole.x + whole.width + 0.5f);
				}
				/* the hit test finds the tile at its middle and its corners' insides, when they are in the frame */
				for (int corner = 0; corner < 5; corner++)
				{
					float x = corner == 4 ? rect.x + rect.width / 2 : rect.x + (corner & 1 ? rect.width - 0.25f : 0.25f);
					float y = corner == 4 ? rect.y + rect.height / 2 : rect.y + (corner & 2 ? rect.height - 0.25f : 0.25f);
					int inside = x >= frame.x && x < frame.x + frame.width;
					assert(halo_ui_grid_hit_test(grid, x, y, count, scroll) == (inside ? index : -1));
				}
				/* the gaps beside and under a tile belong to no tile */
				if (grid->gap >= 1.0f)
				{
					assert(halo_ui_grid_hit_test(grid, rect.x + rect.width + grid->gap / 2, rect.y + 1, count, scroll) == -1);
					assert(halo_ui_grid_hit_test(grid, rect.x + 1, rect.y + rect.height + grid->gap / 2, count, scroll) == -1);
				}
			}
			assert(drawn <= halo_ui_grid_slots(grid));
			/* nothing outside the band */
			assert(halo_ui_grid_hit_test(grid, whole.x + 1, frame.y - 1, count, scroll) == -1);
			assert(halo_ui_grid_hit_test(grid, whole.x + 1, frame.y + frame.height, count, scroll) == -1);
			assert(halo_ui_grid_hit_test(grid, frame.x - 1, frame.y + 1, count, scroll) == -1);
			assert(halo_ui_grid_hit_test(grid, frame.x + frame.width, frame.y + 1, count, scroll) == -1);
		}
		/* at rest on a column, exactly the whole columns' tiles are whole */
		for (int first = 0; first <= halo_ui_grid_max_first(grid, count); first++)
		{
			assert(halo_ui_grid_settled_first(grid, first * pitch, count) == first);
			assert(halo_ui_grid_settled_first(grid, first * pitch + pitch * 0.4f, count) == first);
			for (int index = 0; index < count; index++)
			{
				int column = halo_ui_grid_column(grid, index);
				assert(halo_ui_grid_tile_whole(grid, index, first * pitch) ==
					(column >= first && column < first + grid->columns));
			}
		}
		assert(halo_ui_grid_settled_first(grid, -1000.0f, count) == 0);
		assert(halo_ui_grid_settled_first(grid, 1.0e9f, count) == halo_ui_grid_max_first(grid, count));
	}
	assert(halo_ui_grid_hit_test(grid, NAN, 0, 4, 0) == -1 && halo_ui_grid_hit_test(grid, 0, INFINITY, 4, 0) == -1);
	assert(halo_ui_grid_hit_test(grid, whole.x + 1, whole.y + 1, 4, NAN) == -1);
	assert(halo_ui_grid_hit_test(grid, whole.x + 1, whole.y + 1, 2000000000, 1.0e15f) == -1);
}

static struct halo_ui_grid_input at(float x, float y, int finger)
{
	struct halo_ui_grid_input input = { x, y, x, y, 0, 0, 0, 0, finger, 0, 10.0f, 1.0f / 60.0f };
	return input;
}

/* a strip at rest with `first` its first whole column */
static void strip_at(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip, int first, int count)
{
	halo_ui_grid_strip_reset(grid, strip, first * grid->rows, count);
	/* (a strip opens with its item's column whole, moved no further than it must be) */
	assert(strip->first <= first && first < strip->first + grid->columns);
	strip->first = first;
	halo_ui_drag_reset(&strip->drag, first * halo_ui_grid_pitch_x(grid));
}

/* runs the strip to rest, the focus going along; returns the focused item */
static int settle(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip, int focused, int count)
{
	int frame;

	for (frame = 0; frame < 600; frame++)
		focused = halo_ui_grid_strip_step(grid, strip, 1.0f / 60.0f, focused, count);
	assert(strip->drag.state == HALO_UI_DRAG_IDLE && !strip->follow);
	return focused;
}

static void at_rest_on_a_column(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip, int count)
{
	float pitch = halo_ui_grid_pitch_x(grid);
	int first = halo_ui_grid_settled_first(grid, strip->drag.offset, count);

	assert(fabsf(strip->drag.offset - first * pitch) < 0.01f);
	assert(first >= 0 && first <= halo_ui_grid_max_first(grid, count));
}

/* press, optional drag across `travel` units over a few frames, release (with the click a tap comes with) */
static struct halo_ui_grid_result gesture(struct halo_ui_grid const *grid, struct halo_ui_grid_strip *strip,
	float x, float y, float travel, int finger, int count, int focused)
{
	struct halo_ui_grid_input input = at(x, y, finger);
	struct halo_ui_grid_result result;
	int step;

	input.held = 1;
	result = halo_ui_grid_pointer(grid, strip, &input, count, focused);
	for (step = 1; travel != 0.0f && step <= 6; step++)
	{
		struct halo_ui_grid_result during;

		input.x = x + travel * step / 6.0f;
		input.moved = 1;
		during = halo_ui_grid_pointer(grid, strip, &input, count, focused);
		assert(during.taken == result.taken && during.open == -1 && during.focus == -1);
	}
	input.held = 0;
	input.clicks = travel == 0.0f;
	input.click_x = x;
	input.click_y = y;
	return halo_ui_grid_pointer(grid, strip, &input, count, focused);
}

static void check_pointer(struct halo_ui_grid const *grid, int finger)
{
	float pitch = halo_ui_grid_pitch_x(grid);
	struct halo_ui_grid_rect frame = halo_ui_grid_frame(grid), whole = halo_ui_grid_whole(grid);

	for (int count = 0; count <= grid->rows * (grid->columns + 3); count += count < 3 ? 1 : grid->rows + 1)
	{
		for (int first = 0; first <= halo_ui_grid_max_first(grid, count); first++)
		{
			struct halo_ui_grid_strip strip;
			struct halo_ui_grid_result result;
			struct halo_ui_grid_input input;
			int focused = first * grid->rows < count ? first * grid->rows : -1;

			/* a tap on every tile in view: the whole ones open themselves, a peek moves the strip a column its way */
			for (int index = 0; index < count; index++)
			{
				struct halo_ui_grid_rect rect;
				float x, y;

				strip_at(grid, &strip, first, count);
				rect = halo_ui_grid_tile_rect(grid, index, strip.drag.offset);
				x = rect.x + rect.width / 2;
				y = rect.y + rect.height / 2;
				if (halo_ui_grid_tile_whole(grid, index, strip.drag.offset))
				{
					result = gesture(grid, &strip, x, y, 0.0f, finger, count, focused);
					assert(result.taken && result.open == index && !result.stepped);
					assert(strip.drag.offset == first * pitch);
					/* (and when the press and the lift came between two frames) */
					input = at(x, y, finger);
					input.clicks = 1;
					result = halo_ui_grid_pointer(grid, &strip, &input, count, focused);
					assert(result.taken && result.open == index);
				}
				else
				{
					/* the part of a peek inside the frame, if it has one */
					x = rect.x < whole.x ? rect.x + rect.width - 2.0f : rect.x + 2.0f;
					if (x < frame.x || x >= frame.x + frame.width)
						continue;
					result = gesture(grid, &strip, x, y, 0.0f, finger, count, focused);
					assert(result.taken && result.open == -1 && result.focus == -1 && result.stepped);
					assert(strip.first == first + (rect.x < whole.x ? -1 : 1));
					focused = settle(grid, &strip, focused, count);
					at_rest_on_a_column(grid, &strip, count);
					/* (the column next to the whole ones is whole now; a wide peek's further column is a step nearer) */
					if (halo_ui_grid_column(grid, index) == first - 1 ||
						halo_ui_grid_column(grid, index) == first + grid->columns)
						assert(halo_ui_grid_tile_whole(grid, index, strip.drag.offset));
					assert(focused >= 0 && halo_ui_grid_tile_whole(grid, focused, strip.drag.offset));
					focused = first * grid->rows;
				}
			}
			/* a tap in a gap opens nothing and moves nothing, but is still the strip's (nothing under it acts) */
			strip_at(grid, &strip, first, count);
			if (grid->gap >= 2.0f && count > 0)
			{
				result = gesture(grid, &strip, whole.x + grid->tile_width + grid->gap / 2, whole.y + 2.0f, 0.0f, finger,
					count, focused);
				assert(result.taken && result.open == -1 && result.focus == -1 && !result.stepped);
				assert(strip.drag.offset == first * pitch);
			}
			/* drags of several lengths, both ways: nothing opens, the strip rests on a column, the focus on a whole
			tile; a drag that could go nowhere (one screenful) springs back */
			for (int sign = -1; sign <= 1; sign += 2)
			{
				for (float travel = 20.0f; travel <= 2.5f * pitch && count > 0; travel += 0.7f * pitch)
				{
					strip_at(grid, &strip, first, count);
					focused = first * grid->rows;
					result = gesture(grid, &strip, whole.x + whole.width / 2, whole.y + 3.0f, sign * travel, finger,
						count, focused);
					assert(result.taken && result.open == -1 && result.focus == -1);
					assert(!strip.captured);
					focused = settle(grid, &strip, focused, count);
					at_rest_on_a_column(grid, &strip, count);
					assert(focused >= 0 && focused < count && halo_ui_grid_tile_whole(grid, focused, strip.drag.offset));
					if (halo_ui_grid_max_first(grid, count) == 0)
						assert(strip.drag.offset == 0.0f && focused == first * grid->rows);
					/* (a later click elsewhere is not this gesture's) */
					input = at(frame.x + 1.0f, frame.y - 30.0f, finger);
					input.clicks = 1;
					assert(!halo_ui_grid_pointer(grid, &strip, &input, count, focused).taken);
				}
			}
			/* a press outside the strip is not the strip's, wherever it goes afterwards */
			strip_at(grid, &strip, first, count);
			input = at(whole.x + 5.0f, frame.y - 20.0f, finger);
			input.held = 1;
			assert(!halo_ui_grid_pointer(grid, &strip, &input, count, focused).taken);
			input.y = whole.y + 5.0f;
			input.moved = 1;
			result = halo_ui_grid_pointer(grid, &strip, &input, count, focused);
			assert(!strip.captured && result.open == -1 && strip.drag.offset == first * pitch);
			input.held = 0;
			halo_ui_grid_pointer(grid, &strip, &input, count, focused);
			/* a swipe in from the edge is BACK's: left alone, and it ends the drag it began as */
			strip_at(grid, &strip, first, count);
			input = at(frame.x + 1.0f, whole.y + 5.0f, finger);
			input.held = 1;
			halo_ui_grid_pointer(grid, &strip, &input, count, focused);
			input.x += 60.0f;
			input.moved = 1;
			halo_ui_grid_pointer(grid, &strip, &input, count, focused);
			input.back = 1;
			input.held = 0;
			result = halo_ui_grid_pointer(grid, &strip, &input, count, focused);
			assert(!result.taken && result.open == -1 && !strip.captured);
			settle(grid, &strip, focused, count);
			at_rest_on_a_column(grid, &strip, count);
			/* hover and the wheel */
			strip_at(grid, &strip, first, count);
			for (int index = 0; index < count; index++)
			{
				struct halo_ui_grid_rect rect = halo_ui_grid_tile_rect(grid, index, strip.drag.offset);
				float x = rect.x < whole.x ? rect.x + rect.width - 2.0f : rect.x + 2.0f;
				int is_whole = halo_ui_grid_tile_whole(grid, index, strip.drag.offset);

				if (x < frame.x || x >= frame.x + frame.width)
					continue;
				input = at(x, rect.y + 2.0f, finger);
				input.moved = 1;
				result = halo_ui_grid_pointer(grid, &strip, &input, count, -1);
				/* a finger does not hover; a mouse focuses the whole tile under it, and never a peek */
				assert(result.open == -1 && !result.stepped);
				assert(result.focus == (!finger && is_whole ? index : -1));
				assert(result.taken == !finger);
				/* (already focused: nothing to say again) */
				assert(halo_ui_grid_pointer(grid, &strip, &input, count, index).focus == -1);
				if (grid->gap >= 2.0f)
				{
					input = at(rect.x + rect.width + grid->gap / 2, rect.y + 2.0f, finger);
					input.moved = 1;
					if (halo_ui_grid_in_frame(grid, input.x, input.y))
						assert(halo_ui_grid_pointer(grid, &strip, &input, count, -1).focus == -1);
				}
			}
			for (int steps = -2; steps <= 2 && count > 0; steps++)
			{
				int target = first - steps, maximum = halo_ui_grid_max_first(grid, count);

				if (!steps)
					continue;
				strip_at(grid, &strip, first, count);
				focused = first * grid->rows;
				/* (the cursor need not be over the strip) */
				input = at(frame.x + 3.0f, frame.y - 40.0f, finger);
				input.wheel_steps = steps;
				result = halo_ui_grid_pointer(grid, &strip, &input, count, focused);
				assert(result.open == -1 && result.focus == -1);
				if (finger)
				{
					assert(!result.taken && strip.drag.state == HALO_UI_DRAG_IDLE);
					continue;
				}
				assert(result.taken && result.stepped);
				assert(strip.first == (target < 0 ? 0 : target > maximum ? maximum : target));
				/* hover says nothing while the strip moves */
				if (strip.drag.state != HALO_UI_DRAG_IDLE)
				{
					input = at(whole.x + 2.0f, whole.y + 2.0f, 0);
					input.moved = 1;
					assert(halo_ui_grid_pointer(grid, &strip, &input, count, -1).focus == -1);
				}
				focused = settle(grid, &strip, focused, count);
				at_rest_on_a_column(grid, &strip, count);
				assert(halo_ui_grid_tile_whole(grid, focused, strip.drag.offset));
			}
			/* the d-pad's reveal: the focused item's column whole, and the focus stays on it */
			for (int index = 0; index < count; index++)
			{
				strip_at(grid, &strip, first, count);
				halo_ui_grid_strip_reveal(grid, &strip, index, count);
				assert(settle(grid, &strip, index, count) == index);
				assert(halo_ui_grid_tile_whole(grid, index, strip.drag.offset));
			}
		}
	}
}

/* Bug class: a focus container left focused with nothing focusable in it. A kind with zero maps, the strip
focused: Up reaches the chooser (as does every other direction: the strip cannot hold the focus), and with maps Up
leaves only from the top row. */
static void check_focus(struct halo_ui_grid const *grid)
{
	int count, index;

	assert(!halo_ui_grid_holds_focus(0) && !halo_ui_grid_holds_focus(-1) && halo_ui_grid_holds_focus(1));
	for (index = -1; index < 3; index++)
		assert(halo_ui_grid_up_leaves(grid, index, 0));
	for (count = 1; count <= 3 * halo_ui_grid_slots(grid); count++)
		for (index = 0; index < count; index++)
		{
			assert(halo_ui_grid_up_leaves(grid, index, count) == (halo_ui_grid_row(grid, index) == 0));
			/* (and where Up stays in the strip, it moves) */
			if (!halo_ui_grid_up_leaves(grid, index, count))
				assert(halo_ui_grid_move(grid, index, count, 0, -1) != index);
		}
}

/* The strip always shows a full page of thumbnails; with fewer items than that, the rest are placeholders (the
product rule since Dec 5). The strip draws a full page of tiles at least; the ones past the real items are
placeholders, which are not items: no direction reaches one, no hover or tap focuses or opens one, and drawing them
moves nothing. For the map picker's shape that is 8 tiles, at counts 0, 1, 7, 8 and 9; every shape is checked. */
static void check_placeholders(struct halo_ui_grid const *grid, int is_map)
{
	int page = halo_ui_grid_page(grid);
	int counts[] = { 0, 1, page - 1, page, page + 1 };
	int index, tile, finger, dx, dy;

	assert(page == grid->columns * grid->rows);
	if (is_map)
		assert(page == 8 && counts[2] == 7 && counts[4] == 9);
	for (index = 0; index < 5; index++)
	{
		int count = counts[index], tiles = halo_ui_grid_tiles(grid, count);
		int minimum = page > HALO_UI_GRID_MIN_TILES ? page : HALO_UI_GRID_MIN_TILES;
		struct halo_ui_grid_strip strip;

		if (count < 0)
			continue;
		/* a full page at least, never fewer than the items, and exactly the items once they fill a page */
		assert(tiles == (count > minimum ? count : minimum) && tiles >= page && tiles >= count);
		assert(tiles >= HALO_UI_GRID_MIN_TILES);
		for (tile = 0; tile < tiles; tile++)
			assert(halo_ui_grid_placeholder(tile, count) == (tile >= count));
		/* drawing them needs no scrolling the items did not: a page fits the whole columns */
		if (count <= page)
			assert(halo_ui_grid_scroll_range(grid, count) == 0.0f);
		if (count <= page && tiles <= page)
			assert(halo_ui_grid_scroll_range(grid, tiles) == 0.0f);
		/* an empty strip keeps the focus on the item above it, placeholders or not */
		assert(halo_ui_grid_holds_focus(count) == (count > 0));
		/* no direction from any item reaches a placeholder */
		for (tile = 0; tile < count; tile++)
			for (dx = -1; dx <= 1; dx++)
				for (dy = -1; dy <= 1; dy++)
				{
					int moved = halo_ui_grid_move(grid, tile, count, dx, dy);
					assert(moved >= 0 && moved < count);
				}
		/* and no pointer: a hover or a tap on a placeholder's place focuses and opens nothing, finger or mouse */
		for (finger = 0; finger < 2; finger++)
			for (tile = count; tile < tiles; tile++)
			{
				struct halo_ui_grid_rect rect;
				struct halo_ui_grid_input input;
				struct halo_ui_grid_result result;
				float x, y;

				halo_ui_grid_strip_reset(grid, &strip, 0, count);
				rect = halo_ui_grid_tile_rect(grid, tile, strip.drag.offset);
				x = rect.x + rect.width / 2.0f;
				y = rect.y + rect.height / 2.0f;
				assert(halo_ui_grid_hit_test(grid, x, y, count, strip.drag.offset) < 0);
				input = (struct halo_ui_grid_input){ x, y, x, y, 0, 0, 1, 0, finger, 0, 10.0f, 1.0f / 60.0f };
				result = halo_ui_grid_pointer(grid, &strip, &input, count, count > 0 ? 0 : -1);
				assert(result.focus < 0 && result.open < 0);
				input.held = 1;
				input.moved = 0;
				result = halo_ui_grid_pointer(grid, &strip, &input, count, count > 0 ? 0 : -1);
				assert(result.focus < 0 && result.open < 0);
				input.held = 0;
				input.clicks = 1;
				result = halo_ui_grid_pointer(grid, &strip, &input, count, count > 0 ? 0 : -1);
				assert(result.focus < 0 && result.open < 0 && !result.stepped);
				assert(strip.drag.offset == 0.0f);
			}
	}
}

/* The strip's two large arrows (halo_ui_grid_can_step, halo_ui_grid_arrow_x; the carousel's rules,
halo_ui_strip_arrows.h): at the first column only the right one shows, at the last only the left one, in the middle
both; a strip that fits a page, placeholders and all, shows neither. Each sits `gap` outside the outermost column in
view, a peek's part inside the frame included, and never past the limits. A step marks the arrow on its side
pressed for a while, and a click on an arrow (halo_ui_grid_strip_step_toward) moves the strip one column. */
static void check_arrows(struct halo_ui_grid const *grid)
{
	struct halo_ui_grid_rect frame = halo_ui_grid_frame(grid), whole = halo_ui_grid_whole(grid);
	float pitch = halo_ui_grid_pitch_x(grid), width = 18.0f, gap = HALO_UI_STRIP_ARROW_GAP;
	int page = halo_ui_grid_page(grid), count, first, side;

	for (count = 0; count <= page + 4 * grid->rows; count++)
	{
		int last = halo_ui_grid_max_first(grid, count), tiles = halo_ui_grid_tiles(grid, count);

		for (first = 0; first <= last; first++)
		{
			float scroll = (float)first * pitch;
			float left = halo_ui_grid_arrow_x(grid, -1, scroll, tiles, width, gap, -1000.0f, 1000.0f);
			float right = halo_ui_grid_arrow_x(grid, 1, scroll, tiles, width, gap, -1000.0f, 1000.0f);

			/* the left one only past the first column, the right one only short of the last */
			assert(halo_ui_grid_can_step(grid, -1, scroll, count) == (first > 0));
			assert(halo_ui_grid_can_step(grid, 1, scroll, count) == (first < last));
			/* each sits gap outside what shows: at the first column the left edge is the first whole column's
			(nothing peeks on that side), past it the frame's edge or the left of the column peeking in, whichever
			is further in. Mirrored on the right. */
			{
				int columns = halo_ui_grid_column_count(grid, tiles), column;
				float shown_left = whole.x, shown_right = whole.x + whole.width;

				for (column = 0; column < columns; column++)
				{
					float x = grid->x + (float)column * pitch - scroll;

					if (x + grid->tile_width > frame.x && x < frame.x + frame.width)
					{
						shown_left = x < shown_left ? x : shown_left;
						shown_right = x + grid->tile_width > shown_right ? x + grid->tile_width : shown_right;
					}
				}
				shown_left = shown_left < frame.x ? frame.x : shown_left;
				shown_right = shown_right > frame.x + frame.width ? frame.x + frame.width : shown_right;
				assert(left + width + gap == shown_left && right - gap == shown_right);
				/* (padding past the real maps, up to HALO_UI_GRID_MIN_TILES, may peek in at the end: its arrow is never drawn, as nothing scrolls to it) */
				if (tiles == count)
					assert((first > 0) == (shown_left < whole.x) && (first < last) == (shown_right > whole.x + whole.width));
			}
			/* the limits win */
			assert(halo_ui_grid_arrow_x(grid, -1, scroll, tiles, width, gap, left + 5.0f, 1000.0f) == left + 5.0f);
			assert(halo_ui_grid_arrow_x(grid, 1, scroll, tiles, width, gap, -1000.0f, right + width - 5.0f) ==
				right - 5.0f);
		}
		/* (a strip that fits a page has nowhere to go: its placeholders never scroll it) */
		if (count <= page)
			assert(last == 0 && !halo_ui_grid_can_step(grid, -1, 0.0f, count) &&
				!halo_ui_grid_can_step(grid, 1, 0.0f, count));
		/* past either end there is nowhere to go either */
		assert(!halo_ui_grid_can_step(grid, -1, -pitch, count));
		assert(!halo_ui_grid_can_step(grid, 1, (float)(last + 1) * pitch, count));
		/* between two columns, mid-glide, the arrow toward an end still to reach shows */
		if (last > 0)
			assert(halo_ui_grid_can_step(grid, -1, 0.5f * pitch, count) &&
				halo_ui_grid_can_step(grid, 1, ((float)last - 0.5f) * pitch, count));
	}
	/* a click on an arrow: one column that way, never past an end, and that side's arrow drawn pressed */
	count = page + 3 * grid->rows;
	for (side = -1; side <= 1; side += 2)
	{
		struct halo_ui_grid_strip strip;
		long left_frame, right_frame;
		int drawn;

		strip_at(grid, &strip, 1, count);
		strip.arrow_flash = 0;
		halo_ui_grid_strip_step_toward(grid, &strip, side, count);
		assert(strip.first == 1 + side && strip.drag.target == (float)(1 + side) * pitch);
		halo_ui_strip_arrow_frames(&strip.arrow_flash, &left_frame, &right_frame);
		assert(left_frame == (side < 0) && right_frame == (side > 0));
		/* (pressed for exactly HALO_UI_LIST_ARROW_FLASH_FRAMES drawings, then at rest) */
		for (drawn = 1; drawn < HALO_UI_LIST_ARROW_FLASH_FRAMES; drawn++)
		{
			halo_ui_strip_arrow_frames(&strip.arrow_flash, &left_frame, &right_frame);
			assert(left_frame == (side < 0) && right_frame == (side > 0));
		}
		halo_ui_strip_arrow_frames(&strip.arrow_flash, &left_frame, &right_frame);
		assert(left_frame == 0 && right_frame == 0 && strip.arrow_flash == 0);
		/* at an end a step goes nowhere and marks nothing */
		strip_at(grid, &strip, side < 0 ? 0 : halo_ui_grid_max_first(grid, count), count);
		strip.arrow_flash = 0;
		halo_ui_grid_strip_step_toward(grid, &strip, side, count);
		assert(strip.arrow_flash == 0 && strip.first == (side < 0 ? 0 : halo_ui_grid_max_first(grid, count)));
	}
}

int main(void)
{
	struct halo_ui_grid map = halo_ui_map_grid();
	struct halo_ui_grid wide = halo_ui_map_grid_wide();
	struct halo_ui_grid const shapes[] =
	{
		map,
		wide,
		{ 10.0f, 20.0f, 50.0f, 30.0f, 4.0f, 30.0f, 2, 2, 90.0f },
		{ 10.0f, 20.0f, 50.0f, 30.0f, 4.0f, 65.0f, 1, 3, 0.0f },
		{ 0.0f, 0.0f, 64.0f, 64.0f, 0.0f, 65.0f, 3, 2, 0.0f },
		{ 100.0f, 50.0f, 90.0f, 40.0f, 12.0f, 80.0f, 2, 5, 0.0f },
	};
	struct halo_ui_grid invalid = map;
	struct halo_ui_grid_rect map_frame = halo_ui_grid_frame(&map), wide_frame = halo_ui_grid_frame(&wide);

	/* the wide shape: tiles half again as wide, the same rows, height and frame, for ten maps or fewer */
	assert(wide.tile_width == 1.5f * map.tile_width && wide.tile_height == map.tile_height && wide.rows == map.rows);
	assert(wide_frame.x == map_frame.x && wide_frame.y == map_frame.y &&
		wide_frame.width == map_frame.width && wide_frame.height == map_frame.height);
	assert(halo_ui_grid_slots(&wide) == MENU_MAP_GRID_WIDE_SLOTS && halo_ui_grid_slots(&map) == MENU_MAP_GRID_SLOTS);
	assert(halo_ui_map_grid_is_wide(0) && halo_ui_map_grid_is_wide(MENU_MAP_GRID_WIDE_MAX_ENTRIES));
	assert(!halo_ui_map_grid_is_wide(MENU_MAP_GRID_WIDE_MAX_ENTRIES + 1));
	assert(halo_ui_map_grid_for(MENU_MAP_GRID_WIDE_MAX_ENTRIES).tile_width == wide.tile_width &&
		halo_ui_map_grid_for(MENU_MAP_GRID_WIDE_MAX_ENTRIES + 1).tile_width == map.tile_width);

	/* the map picker's peeks fade out exactly as a carousel's do, and its whole columns end at the lists' edge */
	assert(map.peek == HALO_UI_CAROUSEL_FADE_WIDTH);
	/* (so a strip's frame is wider than the engine's two fades, with whole columns between them: the bound the
	menu files' test states in the geometry's own number) */
	assert(halo_ui_grid_frame(&map).width > 2.0f * HALO_UI_CAROUSEL_FADE_WIDTH + halo_ui_grid_pitch_x(&map));
	assert(halo_ui_grid_slots(&map) == MENU_MAP_GRID_SLOTS);
	assert(halo_ui_grid_whole(&map).x + halo_ui_grid_whole(&map).width == 592.0f);
	for (unsigned index = 0; index < sizeof(shapes) / sizeof(*shapes); index++)
	{
		check_shape(&shapes[index]);
		check_focus(&shapes[index]);
		check_placeholders(&shapes[index], index == 0);
		check_arrows(&shapes[index]);
		check_pointer(&shapes[index], 0);
		check_pointer(&shapes[index], 1);
	}
	invalid.rows = 0;
	assert(!halo_ui_grid_valid(&invalid) && halo_ui_grid_scroll_range(&invalid, 9) == 0.0f);
	assert(halo_ui_grid_hit_test(&invalid, 60, 120, 9, 0) == -1 && halo_ui_grid_move(&invalid, 0, 9, 1, 0) == -1);
	puts("menu grid probe: ok");
	return 0;
}
