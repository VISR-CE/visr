"""A string's glyphs are all in the high-res text atlas's GPU texture for the first draw that uses them, and the
uploads that put them there stay small (a menu screen's first frames once put up 72 whole 16 MB atlases, over 1 GB
held at once, and tvOS ended the app on an Apple TV HD).

The probe compiles the whole `text_hires.c` against a GPU stand-in that keeps a shadow of the atlas texture and
counts the bytes uploaded. In one frame it lays out several strings with disjoint characters (one of them not ASCII)
and binds the atlas after each, as the rasterizer does at each draw; after every bind the shadow's alpha must equal
the atlas the CPU rasterized, and a rows upload may only write texels no earlier draw could have sampled. Then it
fills the atlas within a frame: the glyph that does not fit is not drawn that frame, the texture keeps what earlier
draws sampled, and the next frame starts over with every glyph drawable again.

Two older versions of the file are the controls: the one that uploaded the atlas at most once a frame (missing
glyphs on a string's first frame) and the one that uploaded it whole at every bind (over the byte budget).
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
# the commit before the change, whose atlas went up at most once a frame
CAPPED_REVISION = "8c5e18eb7"
# the 72 first-frame strings of a menu screen, each with a glyph of its own, may put up this many bytes
FIRST_FRAME_BUDGET = 32 << 20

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
float halo_screen_pixel_scale(void) { return 2.0f; }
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
	uploaded += size;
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
	uploaded += size;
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
	text_hires_begin_frame();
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
	printf("overwrites=%d\n", overwrites);

	/* the atlas fills within a frame: earlier draws keep what they sampled, the glyph that does not fit waits
	for the next frame, which starts over */
	text_hires_begin_frame();
	for (step = 0; step < 400 && full_at < 0; step++)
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
	text_hires_begin_frame();
	later = draw(font, "SELECT PROFILE");
	printf("next_frame_drawable=%d\n", later);
	printf("next_frame_missing=%ld\n", missing_texels());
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
    assert results["first_frame_bytes"] <= FIRST_FRAME_BUDGET
    assert results["overwrites"] == 0
    assert results["full_at"] > 0
    assert results["missing_while_filling"] == 0
    assert results["overwrites_after_fill"] == 0
    assert results["next_frame_drawable"] == len("SELECTPROFILE")  # the space draws nothing
    assert results["next_frame_missing"] == 0


def capped_source() -> str:
    return subprocess.run(["git", "-C", str(ROOT), "show", f"{CAPPED_REVISION}:port/linux/src/text_hires.c"],
                          check=True, capture_output=True, text=True).stdout


def test_control_once_a_frame_misses_glyphs(tmp_path):
    results = run_probe(tmp_path, capped_source(), "capped")
    assert results["first_frame_missing"] > 0


def test_control_whole_upload_at_every_bind_is_over_budget(tmp_path):
    uncapped = capped_source().replace("dirty_top < dirty_bottom && upload_frame != current_frame",
                                       "dirty_top < dirty_bottom")
    assert "upload_frame != current_frame" not in uncapped
    results = run_probe(tmp_path, uncapped, "uncapped")
    assert results["first_frame_missing"] == 0
    assert results["first_frame_bytes"] > FIRST_FRAME_BUDGET
