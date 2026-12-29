/*
HALO_LINUX_SOURCE_FIXUPS.H

Game-only workarounds for source that MSVC accepts but clang rejects, where
editing the source itself would change the byte-matched MSVC output (see
port/linux/README.md for how each was checked).
*/

#ifndef __HALO_LINUX_SOURCE_FIXUPS_H
#define __HALO_LINUX_SOURCE_FIXUPS_H

/* rasterizer.h declares rasterizer_debug_drawing_begin(boolean opaque) while
rasterizer_xbox_debug.h declares a second `long zbias` parameter, and
rasterizer_debug.c includes both and passes two arguments. MSVC tolerates
the mismatch; the definition ignores zbias. Adding the parameter to
rasterizer.h perturbs MSVC's register allocation elsewhere, so instead every
declaration and call collapses to the one-parameter form here. */
#define rasterizer_debug_drawing_begin(opaque, ...) (rasterizer_debug_drawing_begin)(opaque)

/* frames between the 30 Hz ticks (port/linux/game/render_interpolation.c);
the platform layer reads the display.interpolation setting */
struct observer_result;
struct render_camera;
struct real_matrix4x3;
int halo_interpolation_enabled(void);
/* the game's own hold of a frame for its frame rate begins and ends (port/linux/src/d3d8_device.c): main.c's waits
between a frame's start and its Present */
void halo_frame_hold_begin(void);
void halo_frame_hold_end(void);
/* the hold that has begun waits on the vertical blank (main.c's main_rasterizer_throttle; port/linux/src/frame_hold.h) */
void halo_frame_hold_on_blank(void);
/* the seconds the menu scenario's world advances this frame: 0 while debug.menu_backdrop_freeze holds its backdrop, else `seconds` */
float halo_menu_backdrop_seconds(int menu_scenario_loaded, float seconds);
float game_time_get_tick_fraction(void);
void render_interpolation_tick(void);
void render_interpolation_reset(void);
/* the game put this object somewhere else during the tick: enum motion_verdict_event and motion_verdict_note */
#include "motion_verdict_event.h"
/* how far between the last two ticks this frame draws what hangs on the object (an antenna's chain, a flag's cloth):
render_interpolation_fraction(), or 1 on a tick the object or what carries it jumped, when the shape the tick before
left was simulated somewhere else */
float render_interpolation_object_shape_fraction(long object_index);
void render_interpolation_frame_begin(void);
/* the loop clock was read for this frame (main_update_time_unthrottled) */
void render_interpolation_clock_read(void);
void render_interpolation_frame_end(void);
float render_interpolation_fraction(void);
struct real_matrix4x3 *render_interpolation_object_node_matrices(long object_index);
struct observer_result const *render_interpolation_camera(short local_player_index,
	struct observer_result const *observer);
void render_interpolation_first_person(short local_player_index, struct real_matrix4x3 *node_matrices,
	short node_count, struct render_camera const *camera);
float render_interpolation_game_time_sec(long ticks);

/* the port's menus' screen for one of ui.map's, by name, else the name
(port/linux/game/menu_tags.c) */
char const *pc_menus_screen(char const *name);
/* the Custom Edition tag cache window, or NULL unless the
game.custom_edition setting reserved it (port/linux/src/xbox_memory.c) */
void *halo_custom_edition_tag_cache(void);
/* where Halo PC keeps the channels of the pixels a Custom Edition bitmap
just arrived at (an enum custom_edition_channel_order,
port/linux/game/cache_file_formats.h), which the renderer then samples in
this build's order; forgotten together when the map goes
(port/linux/src/xbox_textures.c) */
void halo_custom_edition_texels_channels(const void *texels, unsigned char channel_order);
void halo_custom_edition_texels_forget(void);
/* how many times a memory warning trimmed the textures (xbox_textures.c) */
unsigned long halo_texture_memory_trims(void);
/* whether a Halo Custom Edition map's multiplayer vehicles are chosen by
their placements' spawn flags, as in retail Halo, and whether a vehicle
placement is placed in the running game
(port/linux/game/custom_edition_objects.c) */
struct scenario_object_datum;
unsigned char custom_edition_vehicles_by_placement(void);
unsigned char custom_edition_vehicle_placement_allowed(struct scenario_object_datum const *placement);

/* the width of the screen the game draws, 480 lines tall: the device's or
the display's shape, or 640 (port/linux/src/d3d8_device.c) */
long halo_screen_width(void);
/* the HUD's frame (the Xbox's title-safe 7.5% inset) for a screen WIDTH wide and 480 lines tall, kept clear of the display's
   safe area (a camera hole, a Dynamic Island): x0, y0, x1, y1 */
void halo_screen_hud_frame(long width, short *x0, short *y0, short *x1, short *y1);
/* the screen targets' pixels to the Xbox's one (screen effects) */
float halo_screen_scale(void);
/* takes up a new width between frames (F11); returns the width */
long halo_screen_commit(void);
#include "halo_menu_screen.h" /* the screen in menu units, for full-screen fills and edge controls */
/* while TRUE, center 640-column layouts; fit their width in portrait */
void halo_screen_ui_offset(unsigned char centered);
/* a view's UI span: its own display's layout, if it has one */
#include "halo_ui_surface.h"
/* CPU text clipping uses design coordinates only while the portrait fit is on. */
unsigned char halo_screen_ui_portrait(void);
/* portrait full-screen widget bitmap only: height-fit, then restore the UI fit */
void halo_screen_ui_backdrop(unsigned char cover);
/* a player's view of the world is drawn and its HUD is next (render_window,
before interface_draw_screen): where a post-process pass over the view goes
(port/linux/src/d3d8_device.c) */
union rectangle2d;
void halo_render_before_hud(short local_player_index, short rasterizer_target,
	union rectangle2d const *viewport_bounds);
/* display.native_hud (port/linux/src/d3d8_device.c): render_window marks the
part of a view that is its scene, from before the window begins to after the
weapon's screen effects. What the frame draws into the back buffer outside
these spans (the HUD, the flash, menus, bars, loading screens, movies) is
drawn at the display's size when the scene's is smaller */
void halo_render_scene_begin(short rasterizer_target, long x0, long y0, long x1, long y1);
void halo_render_scene_end(void);
/* the lightmap pass begins (begin) or ends: TRUE when it should mark the level's pixels in stencil
(HALO_STENCIL_LEVEL, halo_level_stencil.h) for a feature that reads them this view: ambient occlusion, soft
particle edges, traced shadows (port/linux/src/d3d8_device.c asks each, and each remembers its answer) */
#include "halo_level_stencil.h"
int halo_level_pixels_mark(int begin);
/* debug.ssao (spike, port/linux/src/d3d8_device.c): after the level's marked lightmap pass the view's ambient
occlusion runs (render_window), with the window's depth range and its projection's scale and offset */
void halo_ssao_after_lightmaps(short rasterizer_target, float z_near, float z_far, float p00, float p11, float p20,
	float p21, float p22, float p32);
/* display.traced_shadows (port/linux/src/d3d8_device.c, port/linux/game/traced_shadow_casters.c): a map's load
forgets the last map's model parts */
void traced_shadow_casters_new_map(void);
/* a map has loaded and its first frame is next (main_new_map): the shaders
and pipelines its list names are compiled now, under the loading screen
(port/linux/src/d3d8_device.c) */
void halo_shader_list_warm(char const *map_name);
/* port: a network map's first frame waits for the local player's view (main.c) */
void main_network_view_wait_arm(void);
/* the loading screen, held over a campaign level's load and the compiles
after it (port/linux/game/loading_screen.c): begun as the map changes,
finished at the end of main_new_map; its progress for render_frame_pregame,
and whether a loaded level waits behind it */
void halo_loading_screen_begin(char const *map_name);
void halo_loading_screen_finish(void);
void halo_loading_screen_begin_network(char const *map_name);
void halo_loading_screen_cancel(void);
unsigned char halo_loading_screen_progress(float *progress);
unsigned char halo_loading_screen_holding(void);
unsigned char halo_loading_screen_tail(void);
void halo_loading_screen_tail_frame(void);
unsigned char halo_loading_screen_smooth(void);
unsigned char halo_loading_screen_upscale_note(float *fraction);
void halo_main_time_restart(void);
/* main_loop's passes that present nothing: debug.fixed_timestep's clock still
moves a frame (port/linux/src/xbox_kernel.c) */
void platform_clock_unpresented_frame(void);
/* an offscreen benchmark lead-in's frames that draw nothing (port/linux/src/benchmark_suite.c) */
int benchmark_suite_skips_drawing(void);
/* display.effect_limits (port/linux/src/port_config.c): TRUE ("raised") for
the native builds' larger decal pools and every split-screen player's whole
share of an effect's particles; FALSE ("xbox") for the Xbox's */
unsigned char halo_effect_limits_raised(void);
/* soft particle edges (display.soft_particles, port/linux/src/d3d8_device.c):
before a view's transparent geometry, the scene's depth is kept for the
particles drawn after it (TRUE when it was); each particle group's draw names
its blend function's fade (1 alpha, 2 toward white, 3 toward gray, 4 color,
5 both; 0 none), and the view's transparent geometry ends. Camera-facing
sprites are marked for it: build_sprites_begin's HALO_BUILD_SPRITES_SOFT_BIT
becomes their transparent group's HALO_GEOMETRY_SOFT_BIT; sprites lying in
a plane (a splash on the ground) are not faded, which would erase them */
#define HALO_BUILD_SPRITES_SOFT_BIT 15
#define HALO_GEOMETRY_SOFT_BIT 24
unsigned char halo_soft_particles_prepare(float z_near, float z_far, float p22, float p32);
void halo_soft_particles_mode(int mode);
void halo_soft_particles_finish(void);
/* the mouse in the menus (source/interface/ui_widget.c) */
#include "halo_ui_pointer.h"
/* the frame's stereo state: source/render/render.c renders each eye and the
HUD into their own layers (port/linux/game/stereo.c) */
#include "../src/halo_stereo.h"
/* where a sound's obstruction ray starts in head-tracked stereo
(source/sound/game_sound.c) */
#include "../src/sound_head.h"

/* game code's time() reads debug.fixed_timestep's virtual clock when that is
on (port/linux/src/xbox_kernel.c); the platform layer keeps the C library's */
#include <time.h>
time_t halo_platform_time(time_t *timer);
#define time(timer) halo_platform_time(timer)

#endif
