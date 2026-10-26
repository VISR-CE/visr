"""The shadow atlas's pages let go when the shadow maps' size changes, and debug.knob_at, which changes it at a frame.

Bug class: a page's texture freed and its handle given to the page that replaces it within one frame, after which the
new page drew nothing. The production functions are compiled over a texture allocator that, as the backends do, hands
out the lowest freed handle first; tools/shadow_resize_check.py compares the pictures on a Mac."""

import subprocess

import pytest

from probekit import cc, source

DEVICE = "port/linux/src/d3d8_device.c"

STAND_INS = """
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned int gpu_texture;
typedef struct { unsigned long Data; } D3DSurface;
static struct { unsigned long frame; } device = { 100 };
struct render_target_entry
{
	struct render_target_entry *next, *next_in_bucket;
	struct { unsigned long data; gpu_texture texture; } target;
};
static struct render_target_entry *render_targets, *only_bucket;
static struct render_target_entry **render_target_bucket(unsigned long data) { (void)data; return &only_bucket; }
static unsigned long shadow_atlas_pages[SHADOW_ATLAS_PAGES];
static void recent_render_targets_forget(void) {}
static int live[512];
static gpu_texture gpu_texture_create(void)
{
	gpu_texture handle = 1;
	while (live[handle])
		handle++;
	live[handle] = 1;
	return handle;
}
static void gpu_texture_destroy(gpu_texture texture) { assert(live[texture]); live[texture] = 0; }
static char sets[256];
static const char *script;
/* fake: the debug.knob_at script the probe runs */
const char *config_string(const char *name) { assert(!strcmp(name, "debug.knob_at")); return script; }
/* fake: records each set with its frame, and refuses one */
int config_set_live(const char *name, const char *value, char *note, size_t size)
{
	size_t used = strlen(sets);
	snprintf(note, size, "refused");
	snprintf(sets + used, sizeof(sets) - used, "%lu:%s=%s;", device.frame, name, value);
	return strcmp(value, "bad") != 0;
}
void platform_log(const char *format, ...);
"""

MAIN = """
static gpu_texture page_make(unsigned long data)
{
	struct render_target_entry *entry = calloc(1, sizeof(*entry));
	entry->target.data = data;
	entry->target.texture = gpu_texture_create();
	entry->next = render_targets;
	render_targets = entry;
	entry->next_in_bucket = only_bucket;
	only_bucket = entry;
	return entry->target.texture;
}
static void present(void) { retired_textures_release(); knob_script_frame(); device.frame++; }
static int count(void) { int index, total = 0; for (index = 0; index < 512; index++) total += live[index]; return total; }
int main(void)
{
	D3DSurface first = { 0x1000 }, second = { 0x2000 };
	gpu_texture old_first, old_second, made;
	int change;

	script = "102:display.shadow_map_size=256,103:display.shadow_map_size=128,103:display.model_lod=bad,oops";
	old_first = page_make(first.Data);
	old_second = page_make(second.Data);
	/* the pages go and come back in one frame, at the same addresses */
	halo_shadow_atlas_forget(&first);
	halo_shadow_atlas_forget(&second);
	assert(!render_targets && !only_bucket);
	made = page_make(first.Data);
	assert(made != old_first && made != old_second);
	made = page_make(second.Data);
	assert(made != old_first && made != old_second);
	/* and the old textures do go, once the frames that could name them are past */
	present();
	assert(count() == 4);
	present(); present(); present();
	assert(count() == 2);
	assert(!strcmp(sets, "102:display.shadow_map_size=256;103:display.shadow_map_size=128;103:display.model_lod=bad;"));
	/* a size changed every frame holds a bounded number of them, and none for good */
	for (change = 0; change < 50; change++)
	{
		halo_shadow_atlas_forget(&first);
		page_make(first.Data);
		present();
		assert(count() <= 2 + RETIRED_TEXTURE_FRAMES + 1);
	}
	present(); present(); present(); present();
	assert(count() == 2 && retired_texture_count == 0);
	/* (any other target's texture goes with it, at once) */
	while (render_targets)
	{
		struct render_target_entry *entry = render_targets;

		render_targets = entry->next;
		render_target_entry_free(entry);
	}
	assert(count() == 0);
	puts("shadow pages: ok");
	return 0;
}
"""


@pytest.mark.skipif(not cc.available(), reason="needs a C compiler")
def test_replaced_shadow_pages_never_take_the_old_pages_textures(tmp_path):
    probe = tmp_path / "shadow_page_retire.c"
    probe.write_text("\n".join([
        source.macro(DEVICE, "SHADOW_ATLAS_PAGES"), STAND_INS,
        source.span(DEVICE, "render_target_entry_unbucket", "retired_textures_release"),
        source.function(DEVICE, "halo_shadow_atlas_forget"), source.function(DEVICE, "knob_script_frame"), MAIN]))
    program = tmp_path / "shadow_page_retire"
    cc.build([probe], output=program, std="gnu17", options=["-O1", "-fsanitize=address"], port_stubs=True)
    result = subprocess.run([str(program)], check=True, capture_output=True, text=True)
    assert "shadow pages: ok" in result.stdout
