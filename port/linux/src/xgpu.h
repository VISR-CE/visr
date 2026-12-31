/*
XGPU.H

Internals shared by the Direct3D front end of the renderer: the NV2A shader
translators (nv2a_vsh.c, nv2a_psh.c), texture decoding (xbox_textures.c),
guest memory write tracking (memory_watch.c) and the device itself
(d3d8_device.c).
*/

#ifndef __HALO_LINUX_XGPU_H
#define __HALO_LINUX_XGPU_H

#include "platform.h"
#include "gpu.h"

#include <stddef.h>
#include <stdint.h>
#include "../../runtime/shader_record.h"

/* what the GPU backend can do (gpu_initialize, d3d8_device.c) */
extern struct gpu_capabilities device_capabilities;

/* d3d8_device.c: writing locks make cached vertex pages stream on draws. */
void d3d8_vertex_buffer_prepare_write(unsigned long address, unsigned long size);

/* ---------- generated source text */

struct xgpu_text
{
	char *buffer;
	unsigned long length;
	unsigned long capacity;
};

/* shader text is code, never a format: a block with no arguments goes through
xgpu_text_append_code, which copies it as is ('%' is an operator in GLSL and
MSL); xgpu_text_append takes a literal format with at least one argument
(tools/test_shader_text_append.py) */
void xgpu_text_append(struct xgpu_text *text, const char *format, ...) __attribute__((format(printf, 2, 3)));
void xgpu_text_append_code(struct xgpu_text *text, const char *code);

/* ---------- shader dialects

What the translators (nv2a_vsh.c, nv2a_psh.c) emit, filled from the
context's capabilities (d3d8_device.c): GLSL, or with msl the Metal Shading
Language (nv2a_msl.c). */

struct nv2a_dialect
{
	/* OpenGL ES: precision statements and an "es" #version */
	unsigned char es;
	/* the #version number: 450, 300 or 310; GPU_SHADER_LANGUAGE_MSL (which
	is never 0) with msl */
	unsigned short version;
	/* Metal Shading Language: the GLSL dialect's shader bodies in nv2a_msl.c's
	frame */
	unsigned char msl;
	/* emulate glClipControl(GL_UPPER_LEFT, GL_ZERO_TO_ONE): rows from the top
	(which also flips the winding, d3d8_device.c), depth from 0..1 to -1..1 */
	unsigned char clip_y_flip;
	unsigned char clip_z_remap;
	/* keep the clip-space position the screen-space conversion divides, and
	undo the conversion without dividing (the mobile precision workaround,
	nv2a_vsh.c) */
	unsigned char clip_capture;
	/* samplers have no LOD bias of their own: pass texture_lod_bias to each
	lookup */
	unsigned char shader_lod_bias;
	/* a pixel shader can choose which of a pixel's samples it covers
	([[sample_mask]]): Metal only, the one backend that multisamples
	(nv2a_pixel_shader_key alpha_test_samples) */
	unsigned char sample_mask;
	/* debug.gpu_debug_expression, _texture0 and _flat (port_config.c) */
	const char *debug_expression;
	unsigned char debug_texture0;
	unsigned char debug_flat;
};

/* the uniform declarations of one stage (GPU_UNIFORM_VERTEX or
GPU_UNIFORM_PIXEL, gpu_uniforms.h) for a dialect */
void nv2a_uniform_declarations(struct xgpu_text *text, const struct nv2a_dialect *dialect, int stage);

/* ---------- vertex shaders */

#define XGPU_VERTEX_ATTRIBUTE_COUNT 16
#define XGPU_VERTEX_CONSTANT_COUNT 192
/* D3D constant register -96 is hardware register 0 */
#define XGPU_VERTEX_CONSTANT_BIAS 96
_Static_assert(GPU_STAGE_COUNT == D3DTSS_MAXSTAGES && GPU_ATTRIBUTE_COUNT == XGPU_VERTEX_ATTRIBUTE_COUNT &&
	GPU_CONSTANT_COUNT == XGPU_VERTEX_CONSTANT_COUNT, "gpu.h's counts disagree with the front end's");

/* GLSL for an NV2A vertex program (the instruction words after the program
header). Attributes whose bit is set in packed_attribute_mask are fed as
NORMPACKED3 32-bit integers and unpacked in the shader. Returns a malloc'd
string. */
char *nv2a_vertex_shader_translate(const struct nv2a_dialect *dialect, const DWORD *instructions,
	unsigned long instruction_count, unsigned long packed_attribute_mask);
/* The same program run on the CPU for one vertex, for its position alone
(oPos: the screen position the program ends with, before the translated
shader undoes the screen-space conversion). inputs are the vertex's
attributes as float4s (v0 to v15), constants the c[] registers
(XGPU_VERTEX_CONSTANT_COUNT of them, biased as the shaders read them).
d3d8_device.c measures the HUD's draws with it (stereo's HUD groups) */
void nv2a_vertex_program_position(const DWORD *instructions, unsigned long instruction_count,
	const float (*constants)[4], const float (*inputs)[4], float position[4]);

/* ---------- per-pixel lighting (display.per_pixel_lighting)

The model vertex programs light each vertex: an ambient color, two distant
lights and two point lights (c[17] to c[27], rasterizer_set_model_lighting),
into oD0, a Fresnel tint into oD1 and a reflection vector into oT3. Lit per
pixel, a program hands its pixel shader the values those outputs are made
from (its world position and normal, as they stand where the lighting
starts), and the pixel shader runs the same instructions again for each pixel
with the same constants: the game's own light colors, ranges and falloff,
evaluated per pixel instead of interpolated between vertices.

nv2a_lighting_slice finds that part of a program: the instructions from cut
on that oD0, oD1 and oT3 depend on (in_slice), and the registers they read
that were last written before cut (live, one varying each, xL0 onward). It
fails (returns 0) for a program that does not read the lighting constants. */
#define NV2A_LIGHTING_MAX_INSTRUCTIONS 136
#define NV2A_LIGHTING_MAX_VARYINGS 8
struct nv2a_lighting_slice
{
	unsigned long cut;
	unsigned char in_slice[NV2A_LIGHTING_MAX_INSTRUCTIONS];
	/* the live registers in varying order: 0-11 r0-r11, 12 oPos, 16-31 v0-v15 */
	unsigned char live[NV2A_LIGHTING_MAX_VARYINGS];
	unsigned long live_count;
	/* the live register that holds the normal (renormalized per pixel to
	its interpolated length, xLn), or -1 */
	int normal;
	/* the outputs the pixel shader replaces: bit 0 oD0, 1 oD1, 2 oT3 */
	unsigned long outputs;
	/* the live register that holds the world position (the one the point
	lights' and the camera's vectors are taken from, c[17] - P and c[4] - P),
	or -1: a point-light highlight (nv2a_pixel_shader_key lighting_highlight)
	needs it and the normal */
	int position;
	/* the constant the normal is scaled by on its way to the light's dot
	products (index * 4 + component), or -1 for none */
	int normal_scale;
};

/* display.point_light_highlight's presets (1 to NV2A_HIGHLIGHT_PRESETS): the
highlight's brightness and its Blinn-Phong exponent, dim and tight first */
#define NV2A_HIGHLIGHT_PRESETS 4

int nv2a_lighting_slice(const DWORD *instructions, unsigned long instruction_count, struct nv2a_lighting_slice *slice);
/* the programs a lit pixel shader key (nv2a_pixel_shader_key lighting_program)
can name: d3d8_device.c registers each it lights */
void nv2a_lighting_register(uint64_t program_hash, const DWORD *instructions, unsigned long instruction_count);
/* the vertex shader of a lit program: the plain translation, also writing the
slice's live registers as varyings */
char *nv2a_vertex_shader_translate_lit(const struct nv2a_dialect *dialect, const DWORD *instructions,
	unsigned long instruction_count, unsigned long packed_attribute_mask, int lit);
/* a registered program and its slice, for a lit key; 0 if none (a key
recorded in another run, before its program was made) */
int nv2a_lighting_find(uint64_t program_hash, const DWORD **instructions, unsigned long *instruction_count,
	struct nv2a_lighting_slice *slice);
/* MSL for the pixel shader's part: the declarations before its entry point
(helpers), and the block at the start of its body that replaces xD0, xD1 and
xT3 (nv2a_psh.c) */
void nv2a_lighting_pixel_helpers(struct xgpu_text *text);
void nv2a_lighting_pixel_block(struct xgpu_text *text, const DWORD *instructions, unsigned long instruction_count,
	const struct nv2a_lighting_slice *slice, int highlight, int point_lights);

/* ---------- pixel shaders */

enum
{
	_xgpu_sampler_none = 0,
	_xgpu_sampler_2d,
	_xgpu_sampler_3d,
	_xgpu_sampler_cube,
	/* a 2D screen-sized target of a foveated eye (gpu_texture_description's
	foveated_eye): its texels are in the eye's rate map's physical layout, so
	the lookup maps its screen coordinates through the map (nv2a_msl.c; Metal
	only) */
	_xgpu_sampler_2d_foveated,
	/* a 2D screen-sized target of dynamic resolution's pool (xgpu_render_target's
	pooled): the coordinates are scaled to the content by texture_scale's x and
	y, and clamped to its outermost texel centers by its z and w */
	_xgpu_sampler_2d_content,
};

/* everything a translated pixel shader depends on; the GLSL program cache
is keyed by these bytes. It is the record shader_record.h's table SHADER_RECORD_PS_FIELDS describes (DWORD is
4 bytes in the guest, the only compiler that includes this file; the later members are fixed-width): the
assertions below fail the build when the two differ (a field added here needs its row there) */
struct nv2a_pixel_shader_key
{
	DWORD combiner_state[D3DRS_PS_MAX];
	/* D3DRS_PSTEXTUREMODES lies past D3DRS_PS_MAX */
	DWORD texture_modes;
	unsigned char sampler_type[4];
	unsigned char alpha_kill[4];
	/* D3DTSS_COLORSIGN: channels (bit 0 alpha ... bit 3 blue, as
	D3DTSIGN_*) that hold signed data in an unsigned texture format */
	unsigned char color_sign[4];
	/* D3DCMP_* function for the alpha test, or 0 when disabled */
	uint32_t alpha_test_function;
	unsigned char fog_enable;
	unsigned char fog_table_mode;
	/* inside a visibility test: count the samples that pass (iOS) */
	unsigned char count_samples;
	/* a high-res HUD meter (hud_hires.h) drawn with the meter's blend (the
	destination kept by the source's alpha): that alpha is eased to 1 by the
	coverage texture 0's green holds, so that the meter darkens what is
	behind it only where it covers it (the Xbox's point-sampled meters stop
	at their texels' edges; filtered ones have a fringe of faint texels).
	XGPU_COVERAGE_POINT_THRESHOLD also set: the meter's discrete thresholds
	in texture 0's red are read at level zero, without filtering, while
	coverage and brightness still use the filtered lookup. (A flag here rather
	than a field of its own keeps the key's size, so recorded shader lists
	stay valid.) */
	unsigned char coverage_alpha;
	/* (the fields from here on came after keys were first recorded:
	nv2a_pixel_shader_key_size) */
	/* drawn into a multisampled target (display.anti_aliasing's
	multisampling) with the dialect's sample_mask: its samples a pixel. The
	alpha test covers samples in proportion to how far alpha is past the
	reference, not all of the pixel or none of it, so that cut-out edges
	(foliage, grates) are smoothed too */
	unsigned char alpha_test_samples;
	/* a camera-facing particle sprite with soft edges (display.soft_particles,
	d3d8_device.c's halo_soft_particles_mode; Metal only): it fades where it is
	near the surface behind it, toward what leaves the frame unchanged under
	its blend: 1 alpha, 2 color toward white, 3 color toward gray, 4 color,
	5 color and alpha */
	unsigned char soft_depth;
	/* (later still, with lighting_program) display.point_light_highlight's
	preset: 0 none, else a highlight from the program's point lights added to
	the reflection (stage 3's cube map lookup), where the shader's own Fresnel
	tint and specular mask then apply */
	unsigned char lighting_highlight;
	/* display.point_light_limit, past the game's two: 0 for the game's own
	two, else up to this many lights the game's model lighting constants do
	not hold (vertex constants 39 to 57, rasterizer_set_model_lighting) */
	unsigned char lighting_point_lights;
	/* (later still: nv2a_pixel_shader_key_size) per-pixel lighting
	(display.per_pixel_lighting): the program hash (d3d8_device.c's
	program_hash) of the lit vertex program this pixel shader is drawn with,
	low word first; 0 unlit. Its shader replaces xD0, xD1 and xT3 with the
	program's lighting, run per pixel (nv2a_lighting_slice) */
	uint32_t lighting_program[2];
	/* (later still: nv2a_pixel_shader_key_size) an object shadow's apply draw that traces its caster
	(display.traced_shadows, d3d8_device.c's halo_traced_shadows_key; Metal only): 1 when stage 0, the shadow map's
	lookup, is a ray against the caster's acceleration structure instead, and the penumbra's radius goes to alpha
	(nv2a_psh.c's traced block). Never listed, recorded or observed: a key of this size exists only while a frame
	traces */
	uint32_t traced_shadow;
	/* a dynamic light's draw over the level and what blocks the light (port/linux/game/light_visibility.h,
	d3d8_device.c's halo_light_visibility_key; Metal only): 0 nothing, as the game draws it; 1 traced, lit only
	where a ray from the point reaches the light (nv2a_psh.c's traced light block); 2 the flashlight's shadow map.
	One field, so no light is darkened by two sources. Never listed, recorded or observed */
	uint32_t light_visibility;
	/* HDR light sources' flags for this draw (XGPU_HDR_*, hdr_light.h; Metal only): the gain, the HUD screen effect's
	range, the stages that sample the scene's own targets, the lamps. Never listed, recorded or observed: a list
	holds the base key and the warm-up derives these variants from the pipeline's roles */
	uint32_t hdr;
};

/* the struct is the table's record: every field at its offset and size, no padding, and the three key sizes
(what a list holds, what a multisampled or soft key adds, what a lit key adds; a traced key, the whole struct, is
never a record) */
#define SHADER_RECORD_ASSERT(name, offset, size, count, minimum, maximum, rule, source) \
	_Static_assert(offsetof(struct nv2a_pixel_shader_key, name) == (offset), \
		#name " is not at its offset in shader_record.h's SHADER_RECORD_PS_FIELDS"); \
	_Static_assert(sizeof(((struct nv2a_pixel_shader_key *)0)->name) == (size) * (count), \
		#name " is not the size of its row in shader_record.h's SHADER_RECORD_PS_FIELDS");
SHADER_RECORD_PS_FIELDS(SHADER_RECORD_ASSERT)
#undef SHADER_RECORD_ASSERT
#define SHADER_RECORD_SUM(name, offset, size, count, minimum, maximum, rule, source) + (size) * (count)
_Static_assert(0 SHADER_RECORD_PS_FIELDS(SHADER_RECORD_SUM) == sizeof(struct nv2a_pixel_shader_key) &&
	offsetof(struct nv2a_pixel_shader_key, traced_shadow) == SHADER_RECORD_KEY_LIT_SIZE,
	"struct nv2a_pixel_shader_key has a member shader_record.h's SHADER_RECORD_PS_FIELDS does not list");
#undef SHADER_RECORD_SUM
_Static_assert(offsetof(struct nv2a_pixel_shader_key, alpha_test_samples) == SHADER_RECORD_KEY_BASE_SIZE &&
	offsetof(struct nv2a_pixel_shader_key, lighting_program) == SHADER_RECORD_KEY_SAMPLES_SIZE,
	"the key sizes of shader_record.h are not the struct's");
/* a pipeline line's ranges are gpu.h's enums' (not asserted in gpu.h itself: its text is GPU_INTERFACE_HASH, and
every capture made before an edit there would be refused) */
_Static_assert(GPU_BLEND_ONE_MINUS_CONSTANT_ALPHA == SHADER_RECORD_FACTOR_MAX && GPU_BLEND_OP_MAX == SHADER_RECORD_OPERATION_MAX &&
	GPU_ATTRIBUTE_NORMPACKED3 == SHADER_RECORD_ATTRIBUTE_KIND_MAX && GPU_ATTRIBUTE_COUNT == SHADER_RECORD_ATTRIBUTES,
	"shader_record.h's pipeline ranges are not gpu.h's blend and attribute enums'");
_Static_assert(D3DRS_PS_MAX == SHADER_RECORD_COMBINER_WORDS && D3DRS_PSCOMBINERCOUNT == SHADER_RECORD_COMBINER_COUNT &&
	D3DRS_PSALPHAINPUTS0 == SHADER_RECORD_BANK_ALPHA_INPUTS && D3DRS_PSALPHAOUTPUTS0 == SHADER_RECORD_BANK_ALPHA_OUTPUTS &&
	D3DRS_PSRGBINPUTS0 == SHADER_RECORD_BANK_RGB_INPUTS && D3DRS_PSRGBOUTPUTS0 == SHADER_RECORD_BANK_RGB_OUTPUTS,
	"the combiner state's layout in shader_record.h is not the render states'");
#define XGPU_COVERAGE_ALPHA 1
#define XGPU_COVERAGE_POINT_THRESHOLD 2
/* HDR light sources (hdr_light.h): the bits of nv2a_pixel_shader_key's hdr field. An additive draw after the level
multiplies its color by the hdr_gain uniform before the blend adds it. A stage that samples the float scene's own
targets (XGPU_HDR_STAGE_SCENE) reads them clamped to [0, 1], as the 8-bit targets they replace (nv2a_psh.c sample);
in a HUD screen effect's first pass (XGPU_HDR_RANGE_IN) it reads them scaled by 1 / HDR_RANGE instead, and the
effect's last pass (XGPU_HDR_RANGE_OUT; also the caps' quads above 1.0) scales its color back by HDR_RANGE. The
lamps (debug.hdr_lamps, off by default): the lightmap pass's self-illumination, the final combiner's D, taken at
the gain above white. */
#define XGPU_HDR_GAIN 0x01
#define XGPU_HDR_RANGE_IN 0x02
#define XGPU_HDR_RANGE_OUT 0x04
#define XGPU_HDR_LAMP 0x08
#define XGPU_HDR_STAGE_SCENE(stage) (0x10u << (stage))

/* a key's bytes that name its shader: the keys recorded before
alpha_test_samples (shader lists, dumps, replays) are the shaders of keys
with it 0, so such a key is hashed, listed, dumped and replayed as its first
NV2A_PIXEL_SHADER_KEY_BASE_SIZE bytes, as it was recorded */
#define NV2A_PIXEL_SHADER_KEY_BASE_SIZE offsetof(struct nv2a_pixel_shader_key, alpha_test_samples)

/* ... and the keys recorded before lighting_program, as the keys with it 0 */
#define NV2A_PIXEL_SHADER_KEY_SAMPLES_SIZE offsetof(struct nv2a_pixel_shader_key, lighting_program)

/* ... and a lit key, which a key that does not trace a shadow never passes */
#define NV2A_PIXEL_SHADER_KEY_LIT_SIZE offsetof(struct nv2a_pixel_shader_key, traced_shadow)

static inline unsigned long nv2a_pixel_shader_key_size(const struct nv2a_pixel_shader_key *key)
{
	if (key->traced_shadow || key->light_visibility || key->hdr)
		return sizeof(*key);
	if (key->lighting_program[0] || key->lighting_program[1])
		return NV2A_PIXEL_SHADER_KEY_LIT_SIZE;
	return key->alpha_test_samples || key->soft_depth ? NV2A_PIXEL_SHADER_KEY_SAMPLES_SIZE
		: NV2A_PIXEL_SHADER_KEY_BASE_SIZE;
}

/* the key as the translation reads it: the translation runs the combiner stages below the combiner count
(D3DRS_PSCOMBINERCOUNT, at most 8) and reads nothing of the later stages' registers, which hold whatever an earlier
shader left in them. Zeroing them makes one shader one key, whatever drew before it. This is shader_record.h's
SHADER_RECORD_CANONICALIZE_COMBINERS, written out here with the render states' names because the extracted-source
test harnesses (tools/test_pixel_key_samples.py) compile this function alone against their own enums;
tools/test_shader_record.py checks that the two give one answer on random keys. */
static inline void nv2a_pixel_shader_key_canonicalize(struct nv2a_pixel_shader_key *key)
{
	unsigned long count = key->combiner_state[D3DRS_PSCOMBINERCOUNT] & 0xff, stage;

	for (stage = count < 8 ? count : 8; stage < 8; stage++)
	{
		key->combiner_state[D3DRS_PSALPHAINPUTS0 + stage] = 0;
		key->combiner_state[D3DRS_PSALPHAOUTPUTS0 + stage] = 0;
		key->combiner_state[D3DRS_PSRGBINPUTS0 + stage] = 0;
		key->combiner_state[D3DRS_PSRGBOUTPUTS0 + stage] = 0;
	}
}

char *nv2a_pixel_shader_translate(const struct nv2a_dialect *dialect, const struct nv2a_pixel_shader_key *key);
/* whether that shader runs its lighting per pixel, so declares the vertex constants (buffer 4), and the program and
slice it runs: the one condition for the declaration and for GPU_SHADER_READS_CONSTANTS. 0 for GLSL, for a key that
names no program and for one whose program is not registered */
int nv2a_pixel_shader_lighting(const struct nv2a_dialect *dialect, const struct nv2a_pixel_shader_key *key,
	const DWORD **instructions, unsigned long *instruction_count, struct nv2a_lighting_slice *slice);

/* the Metal Shading Language frame around the shader bodies (nv2a_msl.c),
in the order the translators emit it: the prelude (stage GPU_UNIFORM_VERTEX
or GPU_UNIFORM_PIXEL); the vertex shader's outputs, its entry point's
opening and its return; the pixel shader's inputs and its entry point's
opening */
void nv2a_msl_prelude(struct xgpu_text *text, int stage);
void nv2a_msl_vertex_outputs(struct xgpu_text *text, const struct nv2a_lighting_slice *lighting);
void nv2a_msl_vertex_main(struct xgpu_text *text, const struct nv2a_dialect *dialect,
	unsigned long packed_attribute_mask, const struct nv2a_lighting_slice *lighting);
void nv2a_msl_vertex_return(struct xgpu_text *text, const struct nv2a_lighting_slice *lighting);
/* (lighting: per-pixel lighting's varyings and, for the pixel shader, the
vertex constants; NULL without) */
void nv2a_msl_fragment_inputs(struct xgpu_text *text, const struct nv2a_lighting_slice *lighting);
void nv2a_msl_fragment_main(struct xgpu_text *text, const struct nv2a_dialect *dialect,
	const struct nv2a_pixel_shader_key *key, BOOL writes_depth, const struct nv2a_lighting_slice *lighting);

/* ---------- textures */

struct xgpu_texture_description
{
	DWORD format;       /* D3DFMT_* */
	unsigned long width, height, depth, levels;
	BOOL cube_map;
	BOOL linear;        /* not swizzled; addressed with texel coordinates */
	BOOL compressed;
	unsigned long pitch; /* linear textures */
	BOOL hires;         /* a high-res HUD texture drawn in the texture's place (hud_hires.h) */
	BOOL hires_coverage; /* ... whose green is its coverage (a meter's) */
	BOOL hires_point_threshold; /* ... whose red holds discrete segment data */
};

void xgpu_texture_describe(DWORD format_word, DWORD size_word, struct xgpu_texture_description *description);
/* bytes of one face, mip levels included (cube faces are padded) */
unsigned long xgpu_texture_face_size(const struct xgpu_texture_description *description);
unsigned long xgpu_texture_level_offset(const struct xgpu_texture_description *description, unsigned long level);
unsigned long xgpu_texture_level_pitch(const struct xgpu_texture_description *description, unsigned long level);

/* the texture for an Xbox texture header, uploading or refreshing it from
guest memory as needed; *type receives a GPU_TEXTURE_* */
gpu_texture xgpu_texture_get(const DWORD *resource, const D3DCOLOR *palette, uint32_t *type,
	struct xgpu_texture_description *description);
/* Also called before rendering, after input may have changed the effective graphics mode. */
void xgpu_texture_cache_settings_read(void);
void xgpu_texture_cache_begin_frame(void);
/* a small 2D texture's mean alpha (0 to 1), decoded from guest memory: 1 and
*alpha set for one of at most 4096 texels (palettized ones excepted), else 0 */
int xgpu_texture_mean_alpha(const DWORD *resource, float *alpha);

/* ---------- render targets */

struct xgpu_render_target
{
	unsigned long data;  /* physical address */
	unsigned long width, height;
	BOOL depth;
	gpu_texture texture;
	/* pixels per unit of width and height: more than 1 for the screen's
	targets when the game draws at the display's resolution (d3d8_device.c) */
	float scale[2];
	/* the logical size: width and height times scale */
	unsigned long gl_width, gl_height;
	/* changes whenever the target is drawn into or cleared (d3d8_device.c,
	bind_targets) */
	unsigned long written;
	/* a foveated eye's target (gpu_texture_description.foveated_eye): the
	eye, 1 or 2, and the texture's allocated size, of which the eye's rate
	map fills the top left; gl_width by gl_height is its screen size. 0 for
	any other target, allocated at gl_width by gl_height */
	unsigned char foveated_eye;
	unsigned long allocated_width, allocated_height;
	/* dynamic resolution's pool (d3d8_device.c, screen_dynamic): the mono
	screen's target allocated at the resolution ceiling, allocated_width by
	allocated_height, with the scene's gl_width by gl_height at its top left */
	unsigned char pooled;
};

/* the GL texture holding a render target with this physical address, or 0 */
struct xgpu_render_target *xgpu_render_target_find(unsigned long data);

#endif
