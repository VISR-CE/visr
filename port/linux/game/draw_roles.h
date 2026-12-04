/* What a draw is for, marked by the code that draws it. Apache-2.0.

A map's shader list says which pipelines its draws need, and a setting can make the same draw need another one: a
traced object shadow's apply draw takes a pixel shader with a ray in it, a dynamic light's draw one that asks what
blocks the light. The list is recorded once, with those settings off or on, so each pipeline line carries the roles
of the draw that made it (shader_record.h's SHADER_RECORD_ROLE_*, the line's ROLES field) and the warm-up builds
the other forms from them.

halo_draw_role marks every draw from now on with ROLE_BITS (on) or stops marking them (off). Mark a span whatever
the settings are: a role that is marked only while its feature is on is missing from every list recorded with it
off. The target's kind and the HUD's draws are not marked here: d3d8_device.c reads them from the bound target. */
#pragma once
#include "../../runtime/shader_record.h"

void halo_draw_role(unsigned role_bits, int on);

/* The roles that are a draw's position in a pass rather than a span (d3d8_device.c, hdr_draw_roles), marked whatever
the settings are. halo_hdr_lightmap_self_illumination marks the environment lightmap pass's draws when the pass has
a self-illumination map (lamps and light strips): SHADER_RECORD_ROLE_LIGHTMAP_SELF_ILLUMINATION.
halo_hdr_hud_screen_effect brackets the HUD's screen effect, saying whether its passes keep the scene's range (no
light enhancement, whose doubling clips at white), and halo_hdr_screen_effect_pass names each of its passes: the
first and last pass of an effect that keeps the range are SHADER_RECORD_ROLE_SCREEN_EFFECT_FIRST and _LAST. */
void halo_hdr_lightmap_self_illumination(int on);
void halo_hdr_hud_screen_effect(int keeps_range);
void halo_hdr_screen_effect_pass(int pass, int pass_count);
