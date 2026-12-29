/* Where a present pass's fragment reads the picture (gpu_metal.m's utility functions, tools/crt_stills.m): the whole of
it, coordinates untouched, or one player's crop (xy its corner, zw its size, fractions of the picture), never sampling
across the edge it shares with the other player's. */
#pragma once

#define PRESENT_CROP_SOURCE \
	"static float2 present_crop(texture2d<float> picture, float2 at, float4 crop)\n" \
	"{\n" \
	"\tif (all(crop == float4(0.0, 0.0, 1.0, 1.0)))\n" \
	"\t\treturn at;\n" \
	"\tfloat2 size = float2(picture.get_width(), picture.get_height());\n" \
	"\tfloat2 first = floor(crop.xy * size + 0.5);\n" \
	"\tfloat2 last = floor((crop.xy + crop.zw) * size + 0.5);\n" \
	"\treturn clamp(mix(first, last, at), first + 0.5, last - 0.5) / size;\n" \
	"}\n"
