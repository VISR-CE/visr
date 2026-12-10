/* SPDX-License-Identifier: Apache-2.0 */
#ifndef MAP_PICTURES_IMAGE_H
#define MAP_PICTURES_IMAGE_H

#include <stddef.h>
#include <stdint.h>

/* Center-crop top-down BGRA to the destination aspect, then sample bilinearly
   at pixel centers. Alpha becomes 255; upscaling is allowed. Returns 0 for
   null buffers, zero sizes, dimensions above MAP_PICTURES_MAX_DIMENSION,
   a stride below src_width*4, or an overflowing source span. Buffers must
   have enough storage and must not overlap. */
int map_pictures_crop_resample(const uint8_t *src, uint32_t src_width, uint32_t src_height,
	size_t src_stride, uint8_t *dst, uint32_t dst_width, uint32_t dst_height);

/* Size of a bottom-up 32-bit BI_RGB BMP with BITMAPINFOHEADER; zero for
   zero dimensions or sizes that overflow size_t or the BMP header fields. */
size_t map_pictures_bmp_size(uint32_t width, uint32_t height);
/* Encode top-down packed BGRA. Returns bytes written, or zero on invalid
   arguments or insufficient output storage. Buffers must not overlap. */
size_t map_pictures_bmp_encode(uint8_t *out, size_t size, const uint8_t *bgra,
	uint32_t width, uint32_t height);

/* A picture whose mean luma (0-255) is at most this is blank. A framing that draws nothing measures 1.0; the darkest
   real picture of the 23 built-in maps (a50) measures 11.2. */
#define MAP_PICTURES_BLANK_MEAN 2.0
/* 1 when top-down BGRA's mean luma (Rec. 601) is at most MAP_PICTURES_BLANK_MEAN; 0 otherwise and for invalid
   arguments (null buffer, zero size, a stride below width*4). */
int map_pictures_blank(const uint8_t *bgra, uint32_t width, uint32_t height, size_t stride);
struct map_pictures_metadata;
/* 1 when the render is refused: any framing, curated or automatic, drew a blank picture. A refused curated
   framing falls back to the automatic camera (map_pictures_fall_back_to_auto), like a framing that fails the leaf
   test; a refused automatic render writes no picture. */
int map_pictures_render_refused(const struct map_pictures_metadata *metadata, const uint8_t *bgra, uint32_t width,
	uint32_t height, size_t stride);

#endif
