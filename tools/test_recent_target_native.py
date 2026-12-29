"""The recent render targets hold pointers into the pool, so whatever frees a pooled target, or changes a size their key
does not hold, forgets them first (port/linux/src/d3d8_device.c)."""
import re
import subprocess

from probekit import cc, source

DEVICE = 'port/linux/src/d3d8_device.c'

PROBE = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned long DWORD;
typedef int BOOL;
#define SCREEN_HEIGHT 480
#define HALO_STEREO_LAYER_MONO 0
#define HALO_STEREO_LAYER_NATIVE 1
#define HALO_STEREO_LAYER_HUD 2
#define HALO_STEREO_LAYER_UI 3
#define HALO_STEREO_LAYER_HUD_GROUP 4
#define HALO_STEREO_LAYER_COMPANION 5
#define HALO_HUD_GROUP_NONE 0
typedef struct { DWORD Data, Format, Size; } D3DSurface;
struct render_target_entry
{
	struct render_target_entry *next, *next_in_bucket;
	int layer;
	unsigned long last_rendered;
	struct { unsigned long data, gl_width, gl_height; float scale[2]; int texture; } target;
};
struct halo_stereo_frame { int eye_count; };
static struct { long render_target_lookups, render_target_recent; } stats;
static struct { unsigned long frame; D3DSurface back_buffer; } device = { 1000, { 0x1000, 1, 1 } };
static long screen_width = 640;
static float screen_scale[2] = { 2.0f, 2.0f }, screen_scale_native[2] = { 3.0f, 3.0f };
static int native_scene, native_hud_wanted = 1, native_on = 1, freed;
static struct render_target_entry *render_targets;
static struct halo_stereo_frame *halo_stereo_frame(void) { static struct halo_stereo_frame frame; return &frame; }
static long halo_screen_width(void) { return screen_width; }
static int native_hud_active(void) { return native_on; }
static int render_target_layer(void) { return 0; }
static int halo_stereo_ui_span(void) { return 0; }
static int halo_stereo_hud_split(void) { return 0; }
static int halo_hud_group_current(void) { return 0; }
void platform_log(const char *format, ...);
static void benchmark_observe_shadow_target(const D3DSurface *surface, struct render_target_entry *entry)
{ (void)surface; (void)entry; }
/* fakes: one bucket that is never searched; a freed entry is kept and marked, so a late use of it can be seen */
static struct render_target_entry *one_bucket;
static struct render_target_entry **render_target_bucket(unsigned long data) { (void)data; return &one_bucket; }
static void gpu_texture_destroy(int texture) { (void)texture; freed++; }
static void entry_mark_freed(void *entry) { ((struct render_target_entry *)entry)->target.texture = -1; }
#define free entry_mark_freed
@FREE@
static struct render_target_entry *render_target_get_layer(const D3DSurface *surface, int layer)
{
	float *scale = layer == HALO_STEREO_LAYER_NATIVE ? screen_scale_native : screen_scale;
	struct render_target_entry *entry;

	for (entry = render_targets; entry; entry = entry->next)
		if (entry->layer == layer && entry->target.data == surface->Data && entry->target.scale[0] == scale[0])
			return entry;
	entry = calloc(1, sizeof(*entry));
	entry->layer = layer;
	entry->target.data = surface->Data;
	entry->target.scale[0] = scale[0];
	entry->target.scale[1] = scale[1];
	entry->last_rendered = device.frame;
	entry->next = render_targets;
	render_targets = entry;
	entry->next_in_bucket = one_bucket;
	one_bucket = entry;
	return entry;
}
@RECENT@
@COMMIT@
@RELEASE@
int main(int argc, char **argv)
{
	static const float larger[2] = { 4.0f, 4.0f };
	struct render_target_entry *entry = render_target_get(&device.back_buffer);

	assert(entry->layer == HALO_STEREO_LAYER_NATIVE && render_target_get(&device.back_buffer) == entry);
	(void)argv;
	(void)render_target_entry_free;
	if (argc > 1)
	{
		/* the display grows and the scene keeps its size: the HUD's target is the new size at once */
		native_hud_commit(screen_width, screen_scale, larger);
		assert(render_target_get(&device.back_buffer)->target.scale[0] == 4.0f);
		return 0;
	}
	/* the layer goes off for two seconds, its target is freed, and it comes back on at the same scale */
	native_on = 0;
	device.frame += 200;
	native_targets_release();
	assert(freed == 1 && entry->target.texture == -1);
	native_on = 1;
	entry = render_target_get(&device.back_buffer);
	assert(entry->target.texture != -1 && entry->layer == HALO_STEREO_LAYER_NATIVE);
	return 0;
}
'''


def probe(tmp_path, *arguments):
    text = source.read(DEVICE)
    parts = {
        '@FREE@': source.function_in(text, 'render_target_entry_unbucket') +
                  source.function_in(text, 'render_target_entry_free'),
        '@RECENT@': source.span_in(text, 'RECENT_RENDER_TARGET_COUNT', 'render_target_get'),
        '@COMMIT@': source.function_in(text, 'native_hud_commit'),
        '@RELEASE@': source.function_in(text, 'native_targets_release'),
    }
    code = PROBE
    for mark, part in parts.items():
        code = code.replace(mark, part)
    path = tmp_path / 'recent_native.c'
    path.write_text(code)
    binary = tmp_path / 'recent_native'
    cc.build([path], output=binary, port_stubs=True)
    subprocess.run([str(binary), *arguments], check=True)


def test_a_freed_native_target_is_not_returned(tmp_path):
    probe(tmp_path)


def test_the_native_target_follows_the_display(tmp_path):
    probe(tmp_path, 'resized')


def test_every_release_forgets_the_recent_targets():
    """each function that takes entries off the pool's list forgets the recent ones before it frees the first"""
    text = source.read(DEVICE)
    releases = {}
    for name, _, brace, end in source.definitions(text):
        body = text[brace:end]
        if re.search(r'=\s*&render_targets;', body) and re.search(r'\*link = entry->next;', body):
            forget = body.find('recent_render_targets_forget();')
            freed = re.search(r'\*link = entry->next;', body).start()
            releases[name] = 0 <= forget < freed
    assert len(releases) >= 6, releases
    assert [name for name, forgets in releases.items() if not forgets] == []
