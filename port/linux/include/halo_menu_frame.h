/* Where a menu widget's frame is drawn and which part of its picture shows there: the one rule for a frame a menu
file places or scales (<frame width= height= x= y=>) and for one it does not, shared by the drawing code
(source/interface/ui_widget.c) and its probe (port/ios/tests/menu_patch_probe.c). Pure: sizes in, a quad out. */
#ifndef HALO_MENU_FRAME_H
#define HALO_MENU_FRAME_H

struct halo_menu_frame_rect { short x0, y0, x1, y1; };
/* a frame's place in its widget and the size its whole picture is drawn at, in menu units; `placed` zero for a
frame the menus' files leave alone */
struct halo_menu_frame_place { int placed; short x, y, width, height; };

/* The quad of one frame. `bounds` comes in as the widget's rectangle (a tall row's already cut to its art's
height) and leaves as the rectangle to draw; `texels` leaves as the part of the picture, in texels of a picture
`bitmap_width` by `bitmap_height`, that fills it, measured from the picture's own corner. Zero when nothing shows.

A placed frame draws its picture at `width` by `height` units with the picture's corner `x`, `y` from the widget's:
a positive place starts the quad lower or further right, a negative one starts the quad at the widget's edge and
the picture that far in (a band cut from the middle of a taller picture). A tall row draws the whole of its frame
that is left below that start, whatever the row's own height. A frame that is not placed draws one texel to a
unit from the picture's corner, and in a tall row its whole height. Texels past the picture's far edge are the
caller's to clamp (draw_bitmap_in_rect stretches the picture's end over the rest, as it always has). */
static inline int halo_menu_frame_quad(const struct halo_menu_frame_place *place, short bitmap_width,
	short bitmap_height, int tall_row, struct halo_menu_frame_rect *bounds, struct halo_menu_frame_rect *texels)
{
	if (place->placed && place->width > 0 && place->height > 0)
	{
		short shift_x = (short)(place->x < 0 ? -place->x : 0);
		short shift_y = (short)(place->y < 0 ? -place->y : 0);

		bounds->x0 = (short)(bounds->x0 + (place->x > 0 ? place->x : 0));
		bounds->y0 = (short)(bounds->y0 + (place->y > 0 ? place->y : 0));
		if (tall_row)
			bounds->y1 = (short)(bounds->y0 + place->height - shift_y);
		texels->x0 = (short)(((long)shift_x * bitmap_width + place->width / 2) / place->width);
		texels->y0 = (short)(((long)shift_y * bitmap_height + place->height / 2) / place->height);
		texels->x1 = (short)(((long)(shift_x + bounds->x1 - bounds->x0) * bitmap_width + place->width / 2) / place->width);
		texels->y1 = (short)(((long)(shift_y + bounds->y1 - bounds->y0) * bitmap_height + place->height / 2) / place->height);
	}
	else
	{
		if (tall_row)
			bounds->y1 = (short)(bounds->y0 + bitmap_height);
		texels->x0 = 0;
		texels->y0 = 0;
		texels->x1 = (short)(bounds->x1 - bounds->x0);
		texels->y1 = (short)(bounds->y1 - bounds->y0);
	}
	return bounds->x1 > bounds->x0 && bounds->y1 > bounds->y0;
}

/* A picture shown cropped to a box's shape (a widget's picture_width=, picture_height=): the part, in texels from
the picture's corner, of a picture `source_width` by `source_height` that fills a box `width` by `height` without
stretching, cut evenly from both sides or from top and bottom. Zero when there is nothing to show. */
static inline int halo_menu_picture_cover(short source_width, short source_height, short width, short height,
	struct halo_menu_frame_rect *texels)
{
	long cut;

	if (source_width <= 0 || source_height <= 0 || width <= 0 || height <= 0)
		return 0;
	texels->x0 = texels->y0 = 0;
	texels->x1 = source_width;
	texels->y1 = source_height;
	if ((long)source_width * height > (long)source_height * width)
	{
		/* (wider than the box: the sides go) */
		cut = source_width - ((long)source_height * width + height / 2) / height;
		texels->x0 = (short)(cut / 2);
		texels->x1 = (short)(source_width - (cut - cut / 2));
	}
	else
	{
		cut = source_height - ((long)source_width * height + width / 2) / width;
		texels->y0 = (short)(cut / 2);
		texels->y1 = (short)(source_height - (cut - cut / 2));
	}
	/* (a box far longer than the picture still shows a texel of it) */
	if (texels->x1 <= texels->x0)
	{
		texels->x0 = (short)((source_width - 1) / 2);
		texels->x1 = (short)(texels->x0 + 1);
	}
	if (texels->y1 <= texels->y0)
	{
		texels->y0 = (short)((source_height - 1) / 2);
		texels->y1 = (short)(texels->y0 + 1);
	}
	return 1;
}

#endif
