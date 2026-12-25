/* Apache-2.0. Every admitted profile setting has an explicit apply policy.
   Hot fields do not rebuild shaders or persistent resources. Level fields
   may allocate/reload resources; session fields require a new GPU/session. */
#pragma once
#include <string.h>
enum port_profile_apply_class { PORT_PROFILE_UNKNOWN, PORT_PROFILE_HOT, PORT_PROFILE_LEVEL, PORT_PROFILE_SESSION, PORT_PROFILE_LOCAL_INPUT };
static inline int port_profile_apply_class(const char *name)
{
	static const struct { const char *name; int policy; } settings[] = {
		{"debug.dynamic_resolution_shadow", PORT_PROFILE_SESSION}, /* read once when the first frame is observed */
		{"display.encode_thread", PORT_PROFILE_HOT}, /* the game hands the value in force to the host when the context or scene changes; the host rewraps the GPU backend at the next frame boundary */
		{"display.allow_portrait", PORT_PROFILE_SESSION}, /* host orientation policy is read at launch */
		{"display.turn_warp_mesh", PORT_PROFILE_SESSION}, /* read once when turn warp first starts (host_turn_warp_active) */
		{"display.turn_warp_rung", PORT_PROFILE_SESSION}, /* read once when turn warp first starts; the ladder restarts from it at each map */
		{"display.dynamic_resolution", PORT_PROFILE_SESSION}, /* the game reads it and its floor again when a setting changes (scene_class.c); a profile that arrives during a session leaves them */
		{"display.dynamic_resolution_floor", PORT_PROFILE_SESSION},
		{"display.renderer", PORT_PROFILE_SESSION}, /* GPU backend/window selected before guest launch */
		{"display.render_height", PORT_PROFILE_HOT},
		{"display.output_height", PORT_PROFILE_SESSION},
		{"display.render_scale", PORT_PROFILE_HOT},
		{"display.upscaler", PORT_PROFILE_LEVEL},
		{"display.anisotropic_filtering", PORT_PROFILE_LEVEL},
		{"display.dynamic_light_limit", PORT_PROFILE_HOT},
		{"display.specular_light_limit", PORT_PROFILE_HOT},
		{"display.shader_library", PORT_PROFILE_SESSION}, /* read once at the first pixel shader (d3d8_device.c, shader_library_wanted) */
		{"display.shadow_map_size", PORT_PROFILE_LEVEL}, /* atlas target recreation */
		{"display.shadow_minimum_size", PORT_PROFILE_HOT},
		{"display.traced_shadows", PORT_PROFILE_HOT}, /* decided again each frame (d3d8_device.c, traced_shadows_frame_on) */
		{"display.traced_lights", PORT_PROFILE_HOT}, /* read each frame (traced_shadow_casters.c) */
		{"display.flashlight_shadows", PORT_PROFILE_HOT}, /* read each frame (object_lights.c light_visibility_choose_maps) */
		{"display.effect_resolution", PORT_PROFILE_LEVEL},
		{"display.effect_limits", PORT_PROFILE_LEVEL}, /* the decal set is chosen as a map loads */
		{"display.scene_precision", PORT_PROFILE_LEVEL}, /* the scene's color targets are remade when the value in force changes */
		{"display.hdr_capable", PORT_PROFILE_LEVEL}, /* likewise (scene_role_wanted) */
		{"display.model_lod", PORT_PROFILE_HOT},
		{"display.lod_scale", PORT_PROFILE_HOT},
		{"display.compressed_textures", PORT_PROFILE_SESSION}, /* GPU initialization capability */
		{"display.high_res_hud", PORT_PROFILE_LEVEL},
		{"display.high_res_text", PORT_PROFILE_LEVEL},
		{"display.upscaled_textures", PORT_PROFILE_LEVEL},
		{"display.anti_aliasing", PORT_PROFILE_LEVEL},
		{"display.foveation", PORT_PROFILE_SESSION}, /* compositor layer creation */
		{"display.render_quality", PORT_PROFILE_SESSION},
		{"display.frame_repeat", PORT_PROFILE_SESSION},
		{"display.hud_resolution", PORT_PROFILE_LEVEL},
		{"display.frame_pacing", PORT_PROFILE_SESSION}, /* session clock setup */
		{"display.frame_rate", PORT_PROFILE_HOT},
		{"display.frames_in_flight_at_30", PORT_PROFILE_HOT}, /* the game hands the value in force to the pacer when the context or scene changes */
		{"display.late_start", PORT_PROFILE_HOT}, /* likewise: the pacer switches its rules at the next frame's start */
		{"display.late_start_rate", PORT_PROFILE_HOT},
		{"display.async_shaders", PORT_PROFILE_SESSION},
		{"input.aim_loss_grace", PORT_PROFILE_LOCAL_INPUT},
		{"display.texture_idle_seconds", PORT_PROFILE_HOT},
		{"display.clutter_distance", PORT_PROFILE_HOT},
		{"network.player_capacity", PORT_PROFILE_HOT},
		{"network.full_rate_players", PORT_PROFILE_HOT},
	};
	for (unsigned i=0; i<sizeof(settings)/sizeof(settings[0]); i++)
		if (!strcmp(name,settings[i].name)) return settings[i].policy;
	return PORT_PROFILE_UNKNOWN;
}
static inline int port_profile_apply_allowed(const char *name, int point, int networked)
{
	if (point < 1 || point > 5) return 0;
	int policy = port_profile_apply_class(name);
	return policy == PORT_PROFILE_HOT || (point == 1 &&
		(policy == PORT_PROFILE_LEVEL || (policy == PORT_PROFILE_LOCAL_INPUT && !networked)));
}
