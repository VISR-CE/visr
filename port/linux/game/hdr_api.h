/* HDR light sources' calls for the game's code, declared once: d3d8_device.c defines the port's side and
rasterizer_xbox_screen_effect.c the caps. Apache-2.0.

halo_hdr_in_force: HDR is on for this level. halo_hdr_limit: the present limit, a multiple of SDR white in linear
light (1.0 with HDR off). halo_hdr_encode: a linear value as the scene holds it, sRGB encoded (hdr_light.h's one
encode). halo_hdr_quad_begin and _end bracket a cap's quad and give its combiner constant's 8-bit level for a value
(drawn scaled down above 1.0). rasterizer_hdr_light_cap holds the light accumulation at the limit before the level's
textures multiply it (at a limit of 1.0, today's clamp); a fade's cap and the floor after a darken or invert flash are
drawn by _rasterizer_screen_flash. The spans and passes HDR applies in are marked through draw_roles.h. */
#pragma once

int halo_hdr_in_force(void);
float halo_hdr_limit(void);
float halo_hdr_encode(float linear);
unsigned long halo_hdr_quad_begin(float value);
void halo_hdr_quad_end(void);
void rasterizer_hdr_light_cap(void);
