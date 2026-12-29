#ifndef DUO_VIEW_BOUNDS_H
#define DUO_VIEW_BOUNDS_H

struct duo_view_bounds { int x0, y0, x1, y1; };

/* Integer rectangles relative to the frame origin. False leaves out unchanged. */
int duo_view_bounds_stack(int active, int width, int height, double first_aspect,
                         double second_aspect, struct duo_view_bounds out[2]);
/* The columns of a frame of `lines` lines that the two stacked views fill, even; 0 when they cannot be stacked. */
int duo_view_frame_columns(int lines, double first_aspect, double second_aspect);
#endif
