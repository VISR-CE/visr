"""A string's glyphs are all in the high-res text atlas's GPU texture for the first draw that uses them, and the
uploads that put them there stay small (a menu screen's first frames once put up 72 whole 16 MB atlases, over 1 GB
held at once, and tvOS ended the app on an Apple TV HD).

The probe compiles the whole `text_hires.c` against a GPU stand-in that keeps a shadow of the atlas texture and
counts the bytes uploaded. In one frame it lays out several strings with disjoint characters (one of them not ASCII)
and binds the atlas after each, as the rasterizer does at each draw; after every bind the shadow's alpha must equal
the atlas the CPU rasterized, and a rows upload may only write texels no earlier draw could have sampled. Then it
fills the atlas within a frame: the glyph that does not fit is not drawn that frame, the texture keeps what earlier
draws sampled, and the next frame starts over with every glyph drawable again.

A frame never puts up more than the 16 MB of one whole atlas (main's cap), however large the glyphs (the biggest
font at 4K and Vision Pro pixel scales) and however many fit, and text drawn at two pixel scales in one frame (two displays) keeps both
sizes of its glyphs in the atlas.

The controls are built from the current source with one guard removed each (no `git show`, so they run in a
shallow checkout): without the budget a frame goes over 16 MB, without the deferral a full atlas overwrites
texels an earlier draw sampled, without the scale in the key the second display gets the first one's glyphs, and with one upload a frame the later strings' glyphs are missing.
"""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402

SOURCE = ROOT / "port/linux/src/text_hires.c"
FONT = ROOT / "port/assets/fonts/Overpass-750.ttf"
# one whole atlas (2048 x 2048 BGRA8), the most main puts up in a frame and the most a frame may put up here
FRAME_BUDGET = 2048 * 2048 * 4

HARNESS = r'''
/* the platform layer's headers read the Xbox SDK's; the file under test needs only the log from them */
#define __HALO_LINUX_PLATFORM_H
#define __HALO_LINUX_XGPU_H
void platform_log(const char *format, ...);
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "text_hires.h"
#include "gpu.h"

static const unsigned int font_words[] = {
#include "font.inc"
};
const struct text_hires_embedded text_hires_embedded[] = {
	{ "ui\\fonts\\probe", "Overpass-750.ttf", font_words, FONT_SIZE, "" },
};
const unsigned int text_hires_embedded_count = 1;

int config_boolean(const char *name) { (void)name; return 1; } /* fake: hires text must be on for the probe */
static float probe_scale = 2.0f;
float halo_screen_pixel_scale(void) { return probe_scale; }
unsigned long config_changes(void) { return 0; } /* fake: the probe's settings never change */

/* the port's stdio.h routes the printf family to the game's own formatter */
#undef vsnprintf
int halo_linux_snprintf(char *buffer, size_t count, const char *format, ...)
{
	va_list arguments;
	int written;

	va_start(arguments, format);
	written = vsnprintf(buffer, count, format, arguments);
	va_end(arguments);
	return written;
}
#define vsnprintf halo_linux_vsnprintf

#define SIDE 2048
static unsigned char *shadow;
static unsigned long long uploaded;
static int textures, whole_uploads, row_uploads, overwrites;
static unsigned long long frame_bytes, max_frame_bytes;

static void count_upload(unsigned long long bytes)
{
	uploaded += bytes;
	frame_bytes += bytes;
	if (frame_bytes > max_frame_bytes)
		max_frame_bytes = frame_bytes;
}

gpu_texture gpu_texture_create(const struct gpu_texture_description *description)
{
	if (description->width != SIDE || description->height != SIDE)
		abort();
	shadow = calloc((size_t)SIDE * SIDE, 4);
	return (gpu_texture)++textures;
}

void gpu_texture_upload(gpu_texture texture, uint32_t face, uint32_t level, const void *data, uint32_t size)
{
	(void)texture; (void)face; (void)level;
	if (size != (uint32_t)SIDE * SIDE * 4)
		abort();
	memcpy(shadow, data, size);
	count_upload(size);
	whole_uploads++;
}

void gpu_texture_upload_rows(gpu_texture texture, uint32_t level, uint32_t y, uint32_t rows, const void *data,
	uint32_t size)
{
	const unsigned char *bytes = data;
	unsigned char *target = shadow + (size_t)y * SIDE * 4;
	size_t index;

	(void)texture; (void)level;
	if (y + rows > SIDE || size != rows * SIDE * 4)
		abort();
	/* written in place: an earlier draw this frame may have sampled any texel that already had coverage */
	for (index = 0; index < size; index += 4)
		if (target[index + 3] && memcmp(target + index, bytes + index, 4))
			overwrites++;
	memcpy(target, data, size);
	count_upload(size);
	row_uploads++;
}

#include "text_hires_under_test.c"

#undef printf

/* every texel the CPU rasterized is in the texture */
static long missing_texels(void)
{
	long index, missing = 0;

	if (!shadow)
		return (long)SIDE * SIDE;
	for (index = 0; index < (long)SIDE * SIDE; index++)
		if (shadow[index * 4 + 3] != atlas[index])
			missing++;
	return missing;
}

static unsigned long next_code(const char **text)
{
	const unsigned char *s = (const unsigned char *)*text;
	unsigned long code = *s;

	if (code < 0x80) { *text += 1; return code; }
	if ((code & 0xE0) == 0xC0) { *text += 2; return ((code & 0x1F) << 6) | (s[1] & 0x3F); }
	*text += 3;
	return ((code & 0x0F) << 12) | ((s[1] & 0x3F) << 6) | (s[2] & 0x3F);
}

static void begin(void)
{
	frame_bytes = 0;
	text_hires_begin_frame();
}

/* lays a string out and binds the atlas for its draw: how many glyphs were drawable */
static int draw(long font, const char *text)
{
	struct text_hires_glyph glyph;
	int drawable = 0;

	while (*text)
		drawable += text_hires_glyph(font, next_code(&text), &glyph);
	if (text_hires_atlas_texture(1) == 0)
		return -1;
	return drawable;
}

int main(void)
{
	static const unsigned long placeholder[2] = { 0, 1 };
	static const char *strings[] = {
		"SELECT PROFILE", "bdfghjk", "qwxyz", "0123456789", "\xc3\xa9\xc3\xbc\xc3\xb1\xc3\x9f\xc3\xb8\xc3\xa5", "%&@#?!",
	};
	long font, big, worst = 0;
	unsigned int index;
	int first_drawable, later, full_at = -1, missing_in_frame = 0, filled = 0, step;

	text_hires_register_atlas(placeholder, 256, 256);
	font = text_hires_font("ui\\fonts\\probe", 10.0f, 1.0f, "");
	/* a font is found again by tag, oversample and variant, so the big one differs by oversample */
	big = text_hires_font("ui\\fonts\\probe", 10.0f, 24.0f, "");
	if (font < 0 || big < 0)
		return 2;

	/* one frame: each string's glyphs are in the texture at its own draw */
	begin();
	for (index = 0; index < sizeof strings / sizeof *strings; index++)
	{
		long missing;

		draw(font, strings[index]);
		missing = missing_texels();
		if (missing > worst)
			worst = missing;
	}
	printf("first_frame_missing=%ld\n", worst);

	/* a menu screen's first frame: 72 draws, each adding a glyph of its own */
	uploaded = 0;
	for (index = 0; index < 72; index++)
	{
		char text[4] = { 0 };
		unsigned long code = 0x100 + index; /* Latin Extended-A, none drawn yet */

		text[0] = (char)(0xC0 | (code >> 6));
		text[1] = (char)(0x80 | (code & 0x3F));
		draw(font, text);
	}
	printf("first_frame_bytes=%llu\n", uploaded);
	printf("burst_missing=%ld\n", missing_texels());
	printf("overwrites=%d\n", overwrites);

	/* the atlas fills within a frame: earlier draws keep what they sampled, the glyph that does not fit waits
	for the next frame, which starts over */
	begin();
	for (step = 0; step < 400 && full_at < 0 && !overwrites; step++)
	{
		char text[4] = { 0 };
		unsigned long code = 0x400 + step; /* Cyrillic and onward at 480 pixels a capital: a few rows fill the atlas */

		text[0] = (char)(0xC0 | (code >> 6));
		text[1] = (char)(0x80 | (code & 0x3F));
		if (!text_hires_covers(big, code))
			continue;
		first_drawable = draw(big, text);
		filled++;
		if (first_drawable == 0)
			full_at = step;
		else if (missing_texels())
			missing_in_frame++;
	}
	printf("full_at=%d\n", full_at);
	printf("filled=%d\n", filled);
	printf("missing_while_filling=%d\n", missing_in_frame);
	printf("overwrites_after_fill=%d\n", overwrites);
	if (overwrites) /* proven broken: the phases below would only repaint the atlas over and over */
		return 0;
	begin();
	later = draw(font, "SELECT PROFILE");
	printf("next_frame_drawable=%d\n", later);
	printf("next_frame_missing=%ld\n", missing_texels());
	printf("fill_max_frame_bytes=%llu\n", max_frame_bytes);

	/* two displays with different pixel scales draw text in one frame: each scale gets its own glyphs at once, and
	going back to the first scale finds its glyphs again and uploads nothing */
	{
		int before = overwrites, second;
		unsigned long uploaded_before;
		struct text_hires_glyph first, other, again;

		begin();
		draw(font, "AB");
		text_hires_glyph(font, 'A', &first);
		probe_scale = 3.0f;
		second = draw(font, "AB");
		text_hires_glyph(font, 'A', &other);
		printf("scale_second_drawable=%d\n", second);
		printf("scale_second_missing=%ld\n", missing_texels());
		printf("scale_second_is_its_own=%d\n", memcmp(&first, &other, sizeof first) != 0);
		probe_scale = 2.0f;
		uploaded_before = uploaded;
		printf("scale_first_again_drawable=%d\n", draw(font, "AB"));
		text_hires_glyph(font, 'A', &again);
		printf("scale_first_again_uploaded=%lu\n", (unsigned long)(uploaded - uploaded_before));
		printf("scale_first_again_same=%d\n", memcmp(&first, &again, sizeof first) == 0);
		printf("scale_overwrites=%d\n", overwrites - before);
	}

	/* the worst case: the biggest font at the pixel scales of 1x, a phone, 4K and Vision Pro, a frame asking for
	far more glyphs than fit, over many frames and several atlas resets */
	{
		static const float scales[] = { 1.0f, 2.0f, 3.0f, 4.0f, 6.0f };
		unsigned int which;
		int frame, glyphs_drawn = 0;

		max_frame_bytes = 0;
		for (which = 0; which < sizeof scales / sizeof *scales; which++)
		{
			probe_scale = scales[which];
			for (frame = 0; frame < 40; frame++)
			{
				begin();
				for (step = 0; step < 60; step++)
				{
					char text[4] = { 0 };
					unsigned long code = 0x400 + (unsigned long)((frame * 60 + step) % 250);

					text[0] = (char)(0xC0 | (code >> 6));
					text[1] = (char)(0x80 | (code & 0x3F));
					if (text_hires_covers(big, code) && draw(big, text) > 0)
						glyphs_drawn++;
				}
			}
		}
		printf("worst_max_frame_bytes=%llu\n", max_frame_bytes);
		printf("worst_glyphs_drawn=%d\n", glyphs_drawn);
		probe_scale = 2.0f;
	}
	return 0;
}
'''


def run_probe(tmp_path, source_text: str, name: str) -> dict:
    folder = tmp_path / name
    folder.mkdir()
    (folder / "text_hires_under_test.c").write_text(source_text)
    data = FONT.read_bytes()
    padded = data + b"\0" * (-len(data) % 4)
    words = [int.from_bytes(padded[i:i + 4], "little") for i in range(0, len(padded), 4)]
    (folder / "font.inc").write_text(",\n".join(", ".join(f"0x{w:08x}u" for w in words[i:i + 8])
                                               for i in range(0, len(words), 8)) + "\n")
    program = folder / "probe.c"
    program.write_text(HARNESS.replace("FONT_SIZE", str(len(data))))
    binary = folder / "probe"
    # the folder first, for the file under test and the font; the sources' folder for its headers (and for
    # its ../../third_party include, which resolves from there)
    cc.build([program], output=binary, std="c11", quiet=True, port_stubs=True,
             includes=[folder, ROOT / "port/linux/src", ROOT / "port/linux/include"])
    output = subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout
    return {key: int(value) for key, value in re.findall(r"^(\w+)=(-?\d+)$", output, re.MULTILINE)}


def test_every_glyph_is_in_the_texture_at_its_first_draw(tmp_path):
    results = run_probe(tmp_path, SOURCE.read_text(), "current")
    assert results["first_frame_missing"] == 0
    assert results["first_frame_bytes"] <= FRAME_BUDGET
    assert results["burst_missing"] == 0
    assert results["overwrites"] == 0
    assert results["full_at"] > 0
    assert results["missing_while_filling"] == 0
    assert results["overwrites_after_fill"] == 0
    assert results["next_frame_drawable"] == len("SELECTPROFILE")  # the space draws nothing
    assert results["next_frame_missing"] == 0


def test_a_frame_never_puts_up_more_than_one_atlas(tmp_path):
    results = run_probe(tmp_path, SOURCE.read_text(), "budget")
    assert results["fill_max_frame_bytes"] <= FRAME_BUDGET
    assert results["worst_max_frame_bytes"] <= FRAME_BUDGET
    assert results["worst_glyphs_drawn"] > 0  # the budget defers glyphs, it does not starve the text


def test_two_pixel_scales_share_a_frame(tmp_path):
    results = run_probe(tmp_path, SOURCE.read_text(), "scale")
    assert results["scale_second_drawable"] == 2
    assert results["scale_second_missing"] == 0
    assert results["scale_second_is_its_own"] == 1
    assert results["scale_first_again_drawable"] == 2
    assert results["scale_first_again_uploaded"] == 0
    assert results["scale_first_again_same"] == 1
    assert results["scale_overwrites"] == 0


def mutated(old: str, new: str, text: str | None = None) -> str:
    text = SOURCE.read_text() if text is None else text
    assert text.count(old) == 1, old
    return text.replace(old, new)


def test_control_without_the_budget_goes_over(tmp_path):
    results = run_probe(tmp_path, mutated("if (!upload_fits(pack_y, pack_y + height + 2 * ATLAS_PADDING))",
                                          "if (0)"), "no_budget")
    assert results["worst_max_frame_bytes"] > FRAME_BUDGET


def test_control_without_the_deferral_overwrites(tmp_path):
    # without the budget too: a glyph over the budget would empty the atlas and try again forever
    no_budget = mutated("if (!upload_fits(pack_y, pack_y + height + 2 * ATLAS_PADDING))", "if (0)")
    results = run_probe(tmp_path, mutated("	if (drew_this_frame)\n	{\n		reset_pending = 1;",
                                          "	if (0)\n	{\n		reset_pending = 1;", no_budget), "no_deferral")
    assert results["overwrites_after_fill"] > 0


def test_control_without_the_scale_in_the_key_draws_the_wrong_size(tmp_path):
    results = run_probe(tmp_path, mutated("glyphs[slot].scale == scale", "1"), "no_scale_key")
    assert results["scale_second_is_its_own"] == 0
