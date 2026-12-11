/* Which layer of the frame a draw belongs to. Apache-2.0.

The code that draws the first-person weapon, its flashlight, the scope's screen effect and the overlays fixed to the
screen tags those draws with a layer (halo_draw_layer), and every draw carries the tag in its uniforms
(gpu_uniforms.layer), so a presenter can tell those draws from the scene's. A draw outside every tagged span is in
layer 0, the scene.

A frame is tagged only when halo_draw_layers_frame says so; in every other frame halo_draw_layer keeps every draw in
layer 0, whatever its caller asks for, and the frame draws exactly as it would without the tags. Nothing turns the
tags on yet: halo_draw_layers_frame is always 0 until a presenter uses them.

Callers name a layer with HALO_DRAW_LAYER_*, never a bare number, and end each tagged span with
halo_draw_layer(HALO_DRAW_LAYER_SCENE). */
#pragma once

#define HALO_DRAW_LAYER_SCENE 0
/* the first-person weapon's draws, and a lens flare on it (its plasma glow, a muzzle's flare) */
#define HALO_DRAW_LAYER_GUN 1
/* the light of a flashlight carried on the first-person weapon */
#define HALO_DRAW_LAYER_FLASHLIGHT 3
/* the albedo pass of a frame whose first-person flashlight lit the scene (lights_fp_flashlight_drawn) */
#define HALO_DRAW_LAYER_ALBEDO 4
/* the overlay fixed to the screen while zoomed (halo_stereo_zoom_overlay) */
#define HALO_DRAW_LAYER_OVERLAY 5
/* the first-person weapon drawn with active camouflage, whose shader reads the scene behind it */
#define HALO_DRAW_LAYER_CAMOUFLAGE 6
/* the scope's screen effect */
#define HALO_DRAW_LAYER_SCOPE 7

/* the layer the following draws belong to, and whether this frame is tagged at all (d3d8_device.c) */
void halo_draw_layer(unsigned int layer);
unsigned int halo_draw_layer_now(void);
int halo_draw_layers_frame(void);
/* whether this frame's camouflaged first-person weapon goes to its own layer: only where a presenter can give its
shader the scene as the refresh shows it. Never yet */
int halo_draw_layers_camouflage(void);

/* the layer of a first-person weapon's draws in a frame tagged or not (FRAME): the gun's, or the camouflaged gun's
where CAMOUFLAGE_LAYERED; a camouflaged weapon whose layer is not usable stays in the scene */
static inline unsigned int halo_draw_layer_gun_for(int frame, int camouflaged, int camouflage_layered)
{
	return !frame || (camouflaged && !camouflage_layered) ? HALO_DRAW_LAYER_SCENE :
		camouflaged ? HALO_DRAW_LAYER_CAMOUFLAGE : HALO_DRAW_LAYER_GUN;
}

static inline unsigned int halo_draw_layer_gun(int camouflaged)
{
	return halo_draw_layer_gun_for(halo_draw_layers_frame(), camouflaged, halo_draw_layers_camouflage());
}

/* a lens flare on the first-person weapon is the gun's, never the camouflaged gun's (a flare does not read the
scene behind it); any other flare belongs to the world */
static inline unsigned int halo_draw_layer_lens_flare(int first_person)
{
	return first_person ? halo_draw_layer_gun(0) : HALO_DRAW_LAYER_SCENE;
}

/* set by object_lights.c when a frame's first-person flashlight is drawn into its layer, read by render.c to tag the
albedo pass that follows */
extern int lights_fp_flashlight_drawn;
