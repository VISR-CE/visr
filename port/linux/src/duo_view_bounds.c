#include "duo_view_bounds.h"
#include <math.h>

int duo_view_bounds_stack(int active, int width, int height, double first_aspect,
                         double second_aspect, struct duo_view_bounds out[2])
{
	if (!active || !out || width <= 0 || height <= 0 ||
		!isfinite(first_aspect) || !isfinite(second_aspect) ||
		first_aspect <= 0 || second_aspect <= 0) return 0;
	double reciprocal_sum = 1 / first_aspect + 1 / second_aspect;
	double span = fmin(width, height / reciprocal_sum);
	if (!isfinite(span) || span < 1) return 0;
	int w = (int)floor(span);
	int h1 = (int)floor(w / first_aspect);
	int h2 = (int)floor(w / second_aspect);
	if (h1 < 1 || h2 < 1 || h1 > height || h2 > height - h1) return 0;
	int x = (width - w) / 2, y = (height - h1 - h2) / 2;
	out[0] = (struct duo_view_bounds){x, y, x + w, y + h1};
	out[1] = (struct duo_view_bounds){x, y + h1, x + w, y + h1 + h2};
	return 1;
}

int duo_view_frame_columns(int lines, double first_aspect, double second_aspect)
{
	struct duo_view_bounds views[2];
	if (!duo_view_bounds_stack(1, 1 << 14, lines, first_aspect, second_aspect, views)) return 0;
	return (views[0].x1 - views[0].x0 + 1) & ~1;
}
