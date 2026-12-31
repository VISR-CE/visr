"""A render target pooled for dynamic resolution is one allocation whose drawn size is changed in place, so a recently
used target must not be returned for a level it no longer has (port/linux/src/d3d8_device.c)."""
import subprocess

from probekit import cc, source

DEVICE = 'port/linux/src/d3d8_device.c'

PROBE = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
typedef unsigned long DWORD;
typedef int BOOL;
#define SCREEN_HEIGHT 480
#define HALO_STEREO_LAYER_MONO 0
#define HALO_STEREO_LAYER_NATIVE 1
#define HALO_STEREO_LAYER_HUD 2
#define HALO_STEREO_LAYER_UI 3
#define HALO_STEREO_LAYER_HUD_GROUP 4
#define HALO_HUD_GROUP_NONE 0
typedef struct { DWORD Data, Format, Size; } D3DSurface;
struct render_target_entry { struct { unsigned long data; float scale[2]; } target; };
struct halo_stereo_frame { int eye_count; };
static struct { long render_target_lookups, render_target_recent; } stats;
static struct { unsigned long frame; D3DSurface back_buffer; } device = { 1000, { 0x1000, 1, 1 } };
static long screen_width = 640;
static float screen_scale[2] = { 2.0f, 2.0f }, screen_scale_ceiling[2] = { 2.0f, 2.0f };
static int native_scene, screen_dynamic = 1;
/* fakes: a mono frame without a separate HUD target, and no log */
static struct halo_stereo_frame *halo_stereo_frame(void) { static struct halo_stereo_frame frame; return &frame; }
static long halo_screen_width(void) { return screen_width; }
static int native_hud_active(void) { return 0; }
static int render_target_layer(void) { return 0; }
static int halo_stereo_ui_span(void) { return 0; }
static int halo_stereo_hud_split(void) { return 0; }
static int halo_hud_group_current(void) { return 0; }
void platform_log(const char *format, ...);
static void benchmark_observe_shadow_target(const D3DSurface *surface, struct render_target_entry *entry)
{ (void)surface; (void)entry; }
/* fake: the pool, one entry for each surface, given the current level when it is looked up */
static struct render_target_entry *render_target_get_layer(const D3DSurface *surface, int layer)
{
	static struct render_target_entry pool[8];
	struct render_target_entry *entry = &pool[surface->Data >> 12];

	(void)layer;
	entry->target.data = surface->Data;
	entry->target.scale[0] = screen_scale[0];
	entry->target.scale[1] = screen_scale[1];
	return entry;
}
@RECENT@
static long level_set(float level)
{
	static unsigned long dynamic_changes, dynamic_logged_frame;
	float scale[2] = { level, level }, ceiling[2] = { 2.0f, 2.0f };
	long width = screen_width;
	int dynamic = 1;
@LEVEL@
	return 0;
}
int main(void)
{
	static const float levels[] = { 2.0f, 1.5f, 2.0f, 1.0f, 1.5f, 2.0f };
	/* the frame's surfaces: the screen's color and depth, then one and two more, which take other recent targets */
	D3DSurface surfaces[4] = { { 0x1000, 1, 1 }, { 0x2000, 2, 1 }, { 0x3000, 3, 1 }, { 0x4000, 4, 1 } };
	int count, step, i, pass;

	for (count = 1; count <= 4; count++)
	{
		recent_render_targets_forget();
		for (step = 0; step < 6; step++)
		{
			level_set(levels[step]);
			assert(screen_scale[0] == levels[step]);
			for (pass = 0; pass < 2; pass++)
				for (i = 0; i < count; i++)
				{
					struct render_target_entry *entry = render_target_get(&surfaces[i]);

					assert(entry->target.data == surfaces[i].Data);
					assert(entry->target.scale[0] == levels[step] && entry->target.scale[1] == levels[step]);
				}
		}
	}
	/* the lookups within a level still come from the recent targets */
	assert(stats.render_target_recent > 0);
	return 0;
}
'''


def test_a_returned_level_draws_at_its_own_size(tmp_path):
    text = source.read(DEVICE)
    recent = source.span_in(text, 'RECENT_RENDER_TARGET_COUNT', 'render_target_get')
    start = text.index("	/* a level of dynamic resolution's, inside the same targets")
    level = text[start:source.block_end(source.mask(text), text.index('{', start) + 1) + 1]
    probe = tmp_path / 'recent_level.c'
    probe.write_text(PROBE.replace('@RECENT@', recent).replace('@LEVEL@', level))
    binary = tmp_path / 'recent_level'
    cc.build([probe], output=binary, extra_warnings=True, port_stubs=True)
    subprocess.run([str(binary)], check=True)
