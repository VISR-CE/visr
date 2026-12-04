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
