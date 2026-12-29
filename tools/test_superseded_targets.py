"""What a series of size changes leaves allocated: a release already due is not put off by the next change, and the
screen targets of older sizes are bounded by a count, not only by their age (port/linux/src/d3d8_device.c)."""
import re
import subprocess

import pytest

from probekit import cc, source

DEVICE = 'port/linux/src/d3d8_device.c'

PROBE = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define SCREEN_HEIGHT 480
#define RENDER_TARGET_BUCKET_COUNT 4
struct xgpu_render_target {
	unsigned long data, width, height, allocated_width, allocated_height;
	int depth, foveated_eye, pooled;
};
struct render_target_entry {
	struct render_target_entry *next, *next_in_bucket;
	struct xgpu_render_target target;
	unsigned long last_rendered, created;
	int layer;
};
static struct { unsigned long frame; struct { unsigned long Data; } back_buffer, depth_buffer; } device =
	{ 1000, { 0x1000 }, { 0x2000 } };
static struct render_target_entry *render_targets, *render_target_buckets[RENDER_TARGET_BUCKET_COUNT];
static unsigned long knob_release_frame;
static int live;
static void recent_render_targets_forget(void) {} /* fake: the probe keeps no recent targets */
static void platform_log(const char *format, ...) { (void)format; } /* fake: the log is not under test */
static struct render_target_entry **render_target_bucket(unsigned long data);
/* fake: the real one also destroys the texture */
static void render_target_entry_free(struct render_target_entry *entry)
{
	struct render_target_entry **link = render_target_bucket(entry->target.data);

	while (*link != entry)
		link = &(*link)->next_in_bucket;
	*link = entry->next_in_bucket;
	free(entry);
	live--;
}
@PRODUCTION@
/* finds or makes the target of a size, as render_target_get_layer does, and draws into it */
static struct render_target_entry *draw(unsigned long data, int depth, int layer, unsigned long width)
{
	struct render_target_entry *entry;

	for (entry = render_targets; entry; entry = entry->next)
		if (entry->target.data == data && entry->layer == layer && entry->target.allocated_width == width)
			break;
	if (!entry)
	{
		entry = calloc(1, sizeof(*entry));
		entry->target.data = data;
		entry->target.width = 640;
		entry->target.height = SCREEN_HEIGHT;
		entry->target.allocated_width = width;
		entry->target.allocated_height = width * 3 / 4;
		entry->target.depth = depth;
		entry->layer = layer;
		entry->created = device.frame + 1;
		entry->next = render_targets;
		render_targets = entry;
		entry->next_in_bucket = *render_target_bucket(data);
		*render_target_bucket(data) = entry;
		superseded_sweep_until = device.frame + SUPERSEDED_TARGET_REST + 2;
		live++;
	}
	entry->last_rendered = device.frame + 1;
	return entry;
}
static void present(void) { device.frame++; superseded_targets_release(); }

/* most sets (a color and a depth target) alive during a drag of 900 frames */
static int drag(int frames_a_size)
{
	int frame, most = 0;

	for (frame = 0; frame < 900; frame++)
	{
		unsigned long width = 5000 + (unsigned long)(frame / frames_a_size);

		draw(0x1000, 0, 0, width);
		draw(0x2000, 1, 0, width);
		if (live > most)
			most = live;
		present();
	}
	for (frame = 0; frame < 240; frame++)
	{
		draw(0x1000, 0, 0, 9000);
		draw(0x2000, 1, 0, 9000);
		present();
	}
	assert(live == 2);
	return most / 2;
}

int main(void)
{
	struct render_target_entry *a, *b, *c;
	int frame, released = 0, slow, fast;

	/* a change of size every ten frames for ten seconds: the release still comes, two seconds from the first */
	for (frame = 0; frame < 600; frame++, device.frame++)
	{
		if (frame % 10 == 0)
			knob_release_schedule();
		if (knob_release_frame && device.frame >= knob_release_frame)
		{
			knob_release_frame = 0;
			released++;
		}
	}
	printf("releases %d\n", released);
	/* four sizes a second at 30 frames a second, and a size a frame */
	slow = drag(7);
	fast = drag(1);
	printf("slow %d fast %d\n", slow, fast);
	/* three sizes of one layer drawn in turn keep their targets and contents, another layer's is not a sibling */
	c = draw(0x1000, 0, 5, 7000);
	a = draw(0x1000, 0, 0, 7001);
	b = draw(0x1000, 0, 0, 7002);
	for (frame = 0; frame < 600; frame++)
	{
		assert(draw(0x1000, 0, 0, 7001 + (unsigned long)(frame % 3)) != NULL);
		present();
	}
	assert(draw(0x1000, 0, 0, 7001) == a && draw(0x1000, 0, 0, 7002) == b && draw(0x1000, 0, 5, 7000) == c);
	return 0;
}
'''


def measured(tmp_path) -> dict[str, int]:
    production = '\n'.join([
        source.macro(DEVICE, 'SUPERSEDED_TARGETS_KEPT'), source.macro(DEVICE, 'SUPERSEDED_TARGET_REST'),
        'static unsigned long superseded_sweep_until;',
        source.function(DEVICE, 'render_target_bucket'), source.function(DEVICE, 'knob_release_schedule'),
        source.function(DEVICE, 'superseded_targets_release')])
    probe = tmp_path / 'superseded.c'
    probe.write_text(PROBE.replace('@PRODUCTION@', production))
    program = cc.build([probe], output=tmp_path / 'superseded', options=['-O1', '-fsanitize=address'])
    output = subprocess.run([str(program)], check=True, capture_output=True, text=True).stdout
    return {name: int(value) for name, value in re.findall(r'(\w+) (\d+)', output)}


def test_a_series_of_sizes_stays_bounded(tmp_path):
    result = measured(tmp_path)
    assert result['releases'] >= 4
    assert result['slow'] <= 5
    assert result['fast'] <= 12


@pytest.mark.parametrize('before, after, name, limit', [
    ('if (!knob_release_frame)\n', '', 'releases', 1),
    ('crowded = later >= SUPERSEDED_TARGETS_KEPT &&', 'crowded = later >= 100000 &&', 'slow', 5),
])
def test_the_older_rules_fail(tmp_path, before, after, name, limit):
    with source.mutating(DEVICE, before, after):
        result = measured(tmp_path)
    assert result[name] < limit if name == 'releases' else result[name] > limit


def test_every_release_is_scheduled_in_one_place():
    text = source.read(DEVICE)
    schedule = source.function(DEVICE, 'knob_release_schedule')
    setter = r'\bknob_release_frame\s*=(?!=|\s*0;)'
    assert len(re.findall(setter, schedule)) == 1
    assert len(re.findall(setter, text)) == 1
