"""A shader keeps its name in the lists when a map's load starts or stops the collection of observations: the launch's
warm-up makes shaders before the first map, and none is made twice (port/linux/src/d3d8_device.c)."""
import subprocess

from probekit import cc, source

DEVICE = 'port/linux/src/d3d8_device.c'

PROBE = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define HALO_ILP32 1
typedef uint32_t gpu_shader;
@NAME_STRUCT@
static struct
{
	struct { uint64_t hash; gpu_shader shader; } *aliases;
	unsigned long alias_count;
} shader_list;
static int observation_capture;
@TABLE@
@PIXEL@
int main(void)
{
	int first;

	for (first = 0; first < 2; first++)
	{
		gpu_shader shader = first ? 9 : 7;
		struct shader_list_name *name;

		observation_capture = first;
		name = shader_list_name(shader);
		name->kind = 2;
		name->hash = 0x1000u + shader;
		assert(shader_list_pixel(0x1000u + shader) == shader);
		observation_capture = !first;
		assert(shader_list_name(shader)->kind == 2);
		assert(shader_list_pixel(0x1000u + shader) == shader);
	}
	/* a name in hand stays good when a higher handle is asked for (a pipeline's two shaders) */
	{
		struct shader_list_name *low = shader_list_name(7);

		assert(shader_list_name(16383) && low == shader_list_name(7) && low->hash == 0x1007);
	}
	/* a handle past the table has no name, and no storage grows for it */
	assert(!shader_list_name(0) && !shader_list_name(16384) && !shader_list_name(0xffffffffu));
	return 0;
}
'''


def test_a_shader_keeps_its_name_when_collection_changes(tmp_path):
    text = source.read(DEVICE)
    struct = source.structure_in(text, 'shader_list_name')
    table = source.span_in(text, 'SHADER_LIST_NAMES', 'shader_list_name')
    pixel = source.function_in(text, 'shader_list_pixel')
    probe = PROBE
    for mark, actual in (('@NAME_STRUCT@', struct), ('@TABLE@', table), ('@PIXEL@', pixel)):
        probe = probe.replace(mark, actual)
    path = tmp_path / 'names.c'
    path.write_text(probe)
    binary = tmp_path / 'names'
    cc.build([path], output=binary, port_stubs=True)
    subprocess.run([str(binary)], check=True)
