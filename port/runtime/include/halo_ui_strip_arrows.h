/*
HALO_UI_STRIP_ARROWS.H

The two large arrows of a strip that scrolls sideways: the three-card carousel's (halo_ui_carousel.h) and the map
tile strip's (halo_ui_grid.h). Each strip says where it is and where its visible items end; these rules say
whether an arrow shows, where it sits, and which of its frames it draws, so every strip's arrows behave alike.

Pure arithmetic in menu units, shared by the menus and the probes.
*/
#ifndef HALO_UI_STRIP_ARROWS_H
#define HALO_UI_STRIP_ARROWS_H

/* the space between a strip's outermost visible item and its side's large arrow */
#define HALO_UI_STRIP_ARROW_GAP 6.0f

/* Whether a step toward a side (-1 left, 1 right) has anywhere to go: the strip's position, in whatever steps it
counts (a carousel's cards, a tile strip's columns), is not already at that end, 0 or `maximum`. An arrow hides at
an end instead of drawing as a dead control. */
static inline int halo_ui_strip_can_step(int side, float position, float maximum)
{
	return side < 0 ? position > 0.001f : position < maximum - 0.001f;
}

/* An arrow sits outside the outermost visible item, a faded peek included: the left one's right edge is gap units
left of `left_edge` (the leftmost visible item's left edge), the right one's left edge gap units right of
`right_edge`. An edge past the strip's frame [frame_x0, frame_x1) counts as the frame's edge, since nothing shows
past it. limit_x0 and limit_x1 are where a control may sit (the screen's safe area): an arrow that would pass them
stops there, over the edge item. Returns the arrow's left edge in menu units. */
static inline float halo_ui_strip_arrow_x(int side, float left_edge, float right_edge, float frame_x0, float frame_x1,
	float width, float gap, float limit_x0, float limit_x1)
{
	float edge;

	if (side < 0)
	{
		edge = left_edge < frame_x0 ? frame_x0 : left_edge;
		edge -= gap + width;
		return edge < limit_x0 ? limit_x0 : edge;
	}
	edge = right_edge > frame_x1 ? frame_x1 : right_edge;
	edge += gap;
	return edge > limit_x1 - width ? limit_x1 - width : edge;
}

/* How long a list's large arrow shows its pressed frame after a step toward it, in drawn frames (the spinner list's,
the carousel's and the tile strip's alike). */
#define HALO_UI_LIST_ARROW_FLASH_FRAMES 15

/* The step's mark for the arrows: negative for a step left, positive for one right, counted down to 0 by
halo_ui_strip_arrow_frames. */
static inline short halo_ui_strip_arrow_flash(int direction)
{
	return (short)(direction < 0 ? -HALO_UI_LIST_ARROW_FLASH_FRAMES : direction > 0 ? HALO_UI_LIST_ARROW_FLASH_FRAMES : 0);
}

/* Which frame each arrow draws this time (0 at rest, 1 pressed): the pressed one on the side of the last step, for
as many drawings as its mark has left. Each call uses one of them. */
static inline void halo_ui_strip_arrow_frames(short *flash, long *left_frame, long *right_frame)
{
	*left_frame = *right_frame = 0;
	if (*flash < 0)
	{
		*flash = (short)(*flash + 1);
		*left_frame = 1;
	}
	else if (*flash > 0)
	{
		*flash = (short)(*flash - 1);
		*right_frame = 1;
	}
}

#endif
