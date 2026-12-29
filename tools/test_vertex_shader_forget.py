"""The game skips a vertex shader select when the wanted shader is the last one it selected, so code that sets a shader
straight on the device must tell it (source/rasterizer/xbox/rasterizer_xbox_vertex_shaders_runtime.c)."""
import re
import subprocess

from probekit import cc, source

RUNTIME = 'source/rasterizer/xbox/rasterizer_xbox_vertex_shaders_runtime.c'
GEOMETRY = 'source/rasterizer/rasterizer_geometry.h'
PROGRESS = 'source/interface/progress_bar.c'
FORGET = 'rasterizer_vertex_shader_forget'
# this function keeps a second cache of its own, and nothing calls it
UNUSED = ('source/rasterizer/xbox/rasterizer_xbox.c', 'rasterizer_set_vertex_shader')
DIRECT = re.compile(r'\b(?:IDirect3DDevice8|D3DDevice)_(?:Set|Select|Load)VertexShader\s*\(')

PROBE = r'''
#include <assert.h>
#include <stdio.h>
typedef unsigned char boolean, byte;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define NUMBER_OF_VERTEX_SHADERS 66
/* a combination the game has no shader for is passed over */
#define match_assert(file, line, test) do { if (!(test)) return; } while (0)
#define match_vassert(file, line, test, text) match_assert(file, line, test)
static void *global_d3d_device;
static struct { int statistics_mode; } rasterizer_debug_options;
static struct { long vertex_shader_instruction_count; } rasterizer_frame_statistics;
static struct { unsigned long handle; long instruction_count; } vertex_shader_table[128];
void rasterizer_error(long code, char const *format, ...) { (void)code; (void)format; assert(0); }
/* the level the game logs a missing shader at */
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
enum { _error_silent = 0 };
@TYPES@
static void error(int level, const char *format, ...) { assert(level == _error_silent); (void)format; }
/* fake: the device, with its program slots and the program it draws with */
static unsigned long slots[136], drawn;
static int IDirect3DDevice8_GetVertexShaderSize(void *d, unsigned long handle, long *size)
{ (void)d; (void)handle; *size = 40; return 0; }
static int IDirect3DDevice8_SetVertexShader(void *d, unsigned long handle)
{ (void)d; slots[0] = drawn = handle; return 0; }
static int IDirect3DDevice8_LoadVertexShader(void *d, unsigned long handle, unsigned long address)
{ (void)d; slots[address] = handle; return 0; }
static int IDirect3DDevice8_SelectVertexShader(void *d, unsigned long handle, unsigned long address)
{ (void)d; (void)handle; drawn = slots[address]; return 0; }
static int IDirect3DDevice8_CreateVertexShader(void *d, const void *declaration, const void *program,
	unsigned long *handle, unsigned long usage)
{ (void)d; (void)declaration; (void)program; (void)usage; *handle = 9999; return 0; }
static const unsigned long pass_through_program[1];
static unsigned long pass_through_shader;
@SOURCE@
struct choice { short shader, type, permutation; unsigned long program; };
static void choose(const struct choice *c)
{ rasterizer_set_vertex_shader_permutation(c->shader, c->type, c->permutation); }
int main(void)
{
	static struct choice choices[4096];
	int count = 0, wrong = 0, a, b;
	short shader, type, permutation;

	for (a = 0; a < 128; a++)
		vertex_shader_table[a].handle = 100 + a;
	for (shader = 0; shader < NUMBER_OF_VERTEX_SHADERS; shader++)
		for (type = 0; type < NUMBER_OF_RASTERIZER_VERTEX_TYPES; type++)
			for (permutation = 0; permutation < 4; permutation++)
			{
				struct choice c = { shader, type, permutation, 0 };
				short before = vertex_shader_runtime_globals.current_vertex_shader_index = NONE;
				choose(&c);
				if (vertex_shader_runtime_globals.current_vertex_shader_index == before)
					continue;
				c.program = 100 + vertex_shader_runtime_globals.current_vertex_shader_index;
				/* one choice for each program is enough */
				for (b = 0; b < count && choices[b].program != c.program; b++)
					;
				if (b == count)
					choices[count++] = c;
			}
	assert(count > 20);
	for (a = 0; a < count; a++)
		for (b = 0; b < count; b++)
		{
			choose(&choices[a]);
			progress_bar_set_fixed_function();
			assert(drawn == 9999);
			choose(&choices[b]);
			wrong += drawn != choices[b].program;
			choose(&choices[a]);
			wrong += drawn != choices[a].program;
		}
	printf("%d of %d selects drew with another program\n", wrong, 2 * count * count);
	return wrong != 0;
}
'''


def test_a_select_after_the_loading_screen_reaches_the_device(tmp_path):
    runtime = source.read(RUNTIME)
    tables = runtime[runtime.index('/* ---------- prototypes */'):runtime.index('/* ---------- public code */')]
    pieces = [source.structure_in(runtime, 'packed_vertex_shader'),
              source.structure_in(runtime, 'rasterizer_vertex_shader_runtime_globals'), tables]
    if source.defined_in(runtime, FORGET):
        pieces.append(source.function_in(runtime, FORGET))
    pieces += [source.function_in(runtime, 'rasterizer_set_vertex_shader_permutation'),
               source.function(PROGRESS, 'progress_bar_set_fixed_function')]
    types = source.enumeration(GEOMETRY, 'NUMBER_OF_RASTERIZER_VERTEX_TYPES')
    probe = tmp_path / 'probe.c'
    probe.write_text(PROBE.replace('@TYPES@', types).replace('@SOURCE@', '\n'.join(pieces)))
    binary = tmp_path / 'probe'
    cc.build([probe], output=binary, port_stubs=True)
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_direct_set_tells_the_game():
    root = source.ROOT / 'source'
    setters = []
    for path in sorted(root.rglob('*.c')):
        name = path.relative_to(root.parent).as_posix()
        text = path.read_text(encoding='latin-1')
        if name == RUNTIME or not DIRECT.search(text):
            continue
        for function, *_ in source.definitions(text, name):
            body = source.function_in(text, function, name)
            if DIRECT.search(body) and (name, function) != UNUSED:
                setters.append((name, function, FORGET + '()' in body))
    assert setters, 'no direct set was found: update this test'
    # a set to 0 selects nothing in this port, so it is covered by the set that follows it
    missing = [f'{name}: {function}' for name, function, told in setters
               if not told and 'progress_bar_set_fixed_function()' not in source.function(name, function)]
    assert not missing, f'call {FORGET}() after setting a vertex shader on the device: {missing}'
