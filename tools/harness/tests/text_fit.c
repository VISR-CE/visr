/*
TEXT_FIT.C (test)

The fit rule of the menus' text (ui_widget.c's ui_widget_port_text_fit and the real layout of draw_string.c under it),
over the menus' real fonts (config.inc holds their line metrics and glyph table from tools/menu_font_metrics.json): a
text is drawn whole, or it ends in an ellipsis after the last word that fits. No glyph is cut at the box's edge, no
word is broken across lines, no line is left out below the box. test_text_fit.py takes the code (under_test.inc).
Bug class: text that passes its box (SELECT MAP's tiles drew "The Silent Cartog" and "Assault on the Cc").
*/

#include <wchar.h>
#include "harness.h"

typedef unsigned short word;
typedef unsigned long pixel32;
typedef struct { short x, y; } point2d;
typedef struct { short x0, y0, x1, y1; } rectangle2d;
typedef struct { real alpha, red, green, blue; } real_argb_color;
struct rasterizer_dynamic_screen_geometry_parameters { int unused; };

#define SHORT_MAX 32767
#define SHORT_MIN (-32768)
#define NUMBER_OF_TEXT_STYLES 5
#define _text_style_plain (-1)
#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))
#define display_assert(message, file, line, fatal) ((void)0)
#define system_exit(code) exit(code)
#define text_filter_unicode(string) (string)

static short rectangle2d_width(rectangle2d const *rectangle)
{
	return (short)(rectangle->x1 - rectangle->x0);
}

/* the fonts: 0 the large one, 1 the small one (FONT_LINES and FONT_GLYPHS, config.inc) */
struct font_header
{
	short ascending_height;
	short descending_height;
	short leading_height;
	short leading_width;
};

#include "config.inc"

static struct font_header fonts[2] = FONT_LINES;
static short const font_glyphs[2][256][3] = FONT_GLYPHS;   /* advance, ink width, origin; an advance of 0: no glyph */
static struct font_character glyphs[2][256];
#define LINE_HEIGHT(font) (fonts[font].ascending_height + fonts[font].descending_height + fonts[font].leading_height)

static struct font_header *styled_font_get(long font_index, short style)
{
	return &fonts[font_index];
}

static struct font_character *font_get_character_by_ascii_code(struct font_header *header, word character)
{
	int font = (int)(header - fonts);
	struct font_character *glyph;

	if (character < 0x20 || character >= 256 || !font_glyphs[font][character][0])
		return NULL;
	glyph = &glyphs[font][character];
	glyph->character = character;
	glyph->character_width = font_glyphs[font][character][0];
	glyph->bitmap_width = font_glyphs[font][character][1];
	glyph->bitmap_origin_x = font_glyphs[font][character][2];
	glyph->bitmap_height = (short)(header->ascending_height + header->descending_height);
	glyph->bitmap_origin_y = header->ascending_height;
	return glyph;
}

typedef void (*draw_character_proc)(struct parse_string_state *state, struct font_header *font,
	struct font_character *character, pixel32 color, short x0, short y0, short x, short y, short dx, short dy);

static void draw_string_set_draw_mode(long font_index, short style, short justification, unsigned long flags,
	real_argb_color const *color);
static void draw_string_set_indents(short initial_indent, short paragraph_indent);

#define ustrlen(string) ((long)wcslen(string))

#include "under_test.inc"

static void draw_string_set_draw_mode(long font_index, short style, short justification, unsigned long flags,
	real_argb_color const *color)
{
	font_drawing_globals.current_font_index = font_index;
	font_drawing_globals.current_style = style;
	font_drawing_globals.current_justification = justification;
	font_drawing_globals.current_flags = flags;
}

/* the glyphs with ink one draw drew: the character, where (as clipped) and how wide and tall */
struct drawn { word character; short x, y, dx, dy; };
static struct drawn drawn[1024];
static int drawn_count;

static void record(struct parse_string_state *state, struct font_header *header, struct font_character *character,
	pixel32 color, short x0, short y0, short x, short y, short dx, short dy)
{
	if (character->character != ' ' && drawn_count < 1024)
		drawn[drawn_count++] = (struct drawn){ character->character, x0, y0, dx, dy };
}

static int is_space(wchar_t character)
{
	return character == L' ' || character == L'\r' || character == L'\n' || character == L'\t';
}

/* a text box as widget_instance_render_text_box draws one: the box wraps when it holds two lines of its font, the
text goes through the fit rule, and a box flagged "bottom" starts its text lower. Then, of what was drawn: every
glyph with ink of the text drawn is there whole, inside the box; no word of it is on two lines; it is the text itself,
or whole words of it from its start and "..." with one word more not fitting, or (only when its first word and "..."
do not fit) letters of its first word and "...". Returns the lines drawn; `shown` is the text drawn. */
static int check_box(wchar_t const *text, rectangle2d box, int font, short justification, int bottom, wchar_t *shown)
{
	static wchar_t fitted[UI_TEXT_FIT_CAPACITY];
	rectangle2d bounds = box, text_bounds;
	boolean line_left_out;
	wchar_t const *display;
	short line_height = (short)LINE_HEIGHT(font);
	int index, glyph, lines = 0, length, shown_length;
	short last_y = SHORT_MIN, shift = 0;

	draw_string_set_draw_mode(font, NONE, justification,
		box.y1 - box.y0 >= 2 * line_height ? UI_DRAW_TEXT_WRAP_HORIZONTALLY : 0, NULL);
	draw_string_set_indents(0, 0);
	display = ui_widget_port_text_fit(&bounds, text, fitted, &text_bounds, &line_left_out);
	if (bottom)
	{
		shift = ui_widget_port_text_bottom_shift(&bounds, &text_bounds, line_height);
		bounds.y0 += shift;
	}
	drawn_count = 0;
	draw_string_port_reports_clear();
	draw_unicode_string(record, &bounds, NULL, NULL, 0, display);
	wcscpy(shown, display);
	length = (int)wcslen(text);
	shown_length = (int)wcslen(display);

	/* what was drawn is the text shown, every glyph whole and inside the box */
	if (display == text && (draw_string_port_cut_a_word() || draw_string_port_line_not_drawn() ||
		draw_string_port_line_cut()))
	{
		/* the text as it was, though it does not fit: only in a box too small for its first letter and an ellipsis */
		wchar_t least[8] = { text[0], L'.', L'.', L'.', 0 };

		CHECK(ui_widget_port_text_overflows(&box, least, &text_bounds), "\"%ls\" is drawn as it is in a box %d by %d, "
			"which holds \"%ls\"", text, box.x1 - box.x0, box.y1 - box.y0, least);
		return 0;
	}
	CHECK(!draw_string_port_cut_a_word() && !draw_string_port_line_not_drawn() && !draw_string_port_line_cut(),
		"\"%ls\" shown as \"%ls\" in a box %d by %d does not fit", text, display, box.x1 - box.x0, box.y1 - box.y0);
	for (index = 0, glyph = 0; display[index]; index++)
	{
		struct font_character *character = font_get_character_by_ascii_code(&fonts[font], (word)display[index]);

		if (is_space(display[index]) || !character || character->bitmap_width <= 0)
			continue;
		CHECK(glyph < drawn_count && drawn[glyph].character == (word)display[index],
			"\"%ls\": the glyph '%lc' (%d) was not drawn", display, (wint_t)display[index], index);
		/* (a centered or right-justified line of a box that wraps is placed by its advances, so its first glyph's ink
		may pass the left edge by its origin, as the game places it; a line that does not wrap is whole) */
		CHECK(drawn[glyph].dx >= character->bitmap_width - (justification == _text_justification_left ||
				box.y1 - box.y0 < 2 * line_height ? 0 : 3) &&
			drawn[glyph].dy == character->bitmap_height,
			"\"%ls\": '%lc' is cut to %d by %d of %d by %d", display, (wint_t)display[index], drawn[glyph].dx,
			drawn[glyph].dy, character->bitmap_width, character->bitmap_height);
		CHECK(drawn[glyph].x >= box.x0 && drawn[glyph].x + drawn[glyph].dx <= box.x1 && drawn[glyph].y >= box.y0 &&
			drawn[glyph].y + drawn[glyph].dy <= box.y1, "\"%ls\": '%lc' at %d, %d is outside the box", display,
			(wint_t)display[index], drawn[glyph].x, drawn[glyph].y);
		/* a word is on one line */
		if (index > 0 && !is_space(display[index - 1]) && glyph > 0)
			CHECK(drawn[glyph].y == drawn[glyph - 1].y, "\"%ls\": a word is broken at '%lc' (%d)", display,
				(wint_t)display[index], index);
		if (drawn[glyph].y != last_y)
		{
			lines++;
			last_y = drawn[glyph].y;
		}
		glyph++;
	}
	CHECK(glyph == drawn_count, "\"%ls\": %d glyphs drawn for %d", display, drawn_count, glyph);
	CHECK(lines * line_height <= box.y1 - box.y0, "\"%ls\": %d lines in a box %d tall", display, lines,
		box.y1 - box.y0);
	if (bottom && lines)
		CHECK(last_y == box.y0 + ((box.y1 - box.y0) / line_height - 1) * line_height,
			"\"%ls\": the last line is at %d in a box from %d to %d (shift %d)", display, last_y, box.y0, box.y1, shift);

	/* the text, or its words and an ellipsis */
	if (wcscmp(display, text))
	{
		int kept = shown_length - 3;

		CHECK(kept > 0 && !wcscmp(display + kept, L"...") && !wcsncmp(display, text, kept) && kept < length,
			"\"%ls\" shown as \"%ls\": not its start and an ellipsis", text, display);
		CHECK(!is_space(display[kept - 1]), "\"%ls\": the ellipsis follows a space", display);
		if (!(is_space(text[kept]) || text[kept] == L',' || text[kept] == L'.' || text[kept] == L':' ||
			text[kept] == L';'))
		{
			static wchar_t first[UI_TEXT_FIT_CAPACITY];

			for (index = 0; text[index] && !is_space(text[index]); index++)
				first[index] = text[index];
			CHECK(kept < index, "\"%ls\" shown as \"%ls\": the ellipsis is inside a word", text, display);
			while (index > 0 && (first[index - 1] == L',' || first[index - 1] == L'.' || first[index - 1] == L':' ||
				first[index - 1] == L';'))
				index--;
			wcscpy(first + index, L"...");
			CHECK(ui_widget_port_text_overflows(&box, first, &text_bounds),
				"\"%ls\" shown as \"%ls\" though \"%ls\" fits", text, display, first);
		}
		else
		{
			static wchar_t longer[UI_TEXT_FIT_CAPACITY];
			int next = kept;

			/* as much as fits: the same with the next word does not */
			while (text[next] && (is_space(text[next]) || text[next] == L',' || text[next] == L'.' ||
				text[next] == L':' || text[next] == L';'))
				next++;
			while (text[next] && !is_space(text[next]))
				next++;
			while (next > kept && (text[next - 1] == L',' || text[next - 1] == L'.' || text[next - 1] == L':' ||
				text[next - 1] == L';'))
				next--;
			if (next > kept && next < length)
			{
				wcsncpy(longer, text, next);
				wcscpy(longer + next, L"...");
				CHECK(ui_widget_port_text_overflows(&box, longer, &text_bounds),
					"\"%ls\" shown as \"%ls\" though \"%ls\" fits", text, display, longer);
			}
		}
	}
	else
		CHECK(!line_left_out, "\"%ls\" drawn whole, with a line said to be left out", text);

	return lines;
}

/* the width of a line of `text` as it is drawn, from the glyph table: from the box's edge to the last glyph's ink */
static short ink_width(wchar_t const *text, int font)
{
	short pen = fonts[font].leading_width, right = 0;
	int index;

	for (index = 0; text[index]; index++)
	{
		struct font_character *character = font_get_character_by_ascii_code(&fonts[font], (word)text[index]);

		if (character->bitmap_width > 0)
			right = (short)(pen - character->bitmap_origin_x + character->bitmap_width);
		pen += character->character_width;
	}
	return right;
}

static unsigned long seed = 12345;
static int roll(int count)
{
	seed = seed * 1103515245UL + 12345UL;
	return (int)((seed >> 16) % (unsigned long)count);
}

int main(int argc, char **argv)
{
	char const *case_name = argc > 1 ? argv[1] : "";
	static wchar_t shown[UI_TEXT_FIT_CAPACITY];

	if (!strcmp(case_name, "select-map-tile-captions"))
	{
		/* a tile's name box (TILE_NAME_WIDTH by TILE_NAME_HEIGHT, the small font, "bottom"): the stock maps' names
		are whole, on one line or two, the last line at the tile's foot */
		static wchar_t const *const stock[] = { STOCK_MAP_NAMES };
		rectangle2d box = { 100, 200, 100 + TILE_NAME_WIDTH, 200 + TILE_NAME_HEIGHT };
		int index, lines;

		CHECK(TILE_NAME_HEIGHT == 2 * LINE_HEIGHT(1), "the name box is %d tall, two lines are %d", TILE_NAME_HEIGHT,
			2 * LINE_HEIGHT(1));
		for (index = 0; index < (int)NUMBEROF(stock); index++)
		{
			lines = check_box(stock[index], box, 1, _text_justification_left, TRUE, shown);
			CHECK(!wcscmp(shown, stock[index]), "\"%ls\" is shown as \"%ls\"", stock[index], shown);
			CHECK(lines == (ink_width(stock[index], 1) > TILE_NAME_WIDTH ? 2 : 1), "\"%ls\" takes %d lines",
				stock[index], lines);
		}
		lines = check_box(L"The Silent Cartographer", box, 1, _text_justification_left, TRUE, shown);
		CHECK(lines == 2 && !wcscmp(shown, L"The Silent Cartographer"), "%d lines of \"%ls\"", lines, shown);
		lines = check_box(L"Assault on the Control Room", box, 1, _text_justification_left, TRUE, shown);
		CHECK(lines == 2 && !wcscmp(shown, L"Assault on the Control Room"), "%d lines of \"%ls\"", lines, shown);
		lines = check_box(L"Halo", box, 1, _text_justification_left, TRUE, shown);
		CHECK(lines == 1 && drawn[0].y == box.y0 + LINE_HEIGHT(1), "Halo is at %d in a box from %d", drawn[0].y, box.y0);
		/* a custom map's long name: two lines, the second ending in an ellipsis after a whole word */
		lines = check_box(L"Extinction Reloaded: The Community Edition, Final Version 2", box, 1,
			_text_justification_left, TRUE, shown);
		CHECK(lines == 2 && wcsstr(shown, L"...") && wcscmp(shown, L"..."), "%d lines of \"%ls\"", lines, shown);
		/* a name of one word wider than the tile: its letters and the ellipsis, on one line */
		lines = check_box(L"bloodgulch_remastered_final_v2_fixed", box, 1, _text_justification_left, TRUE, shown);
		CHECK(lines == 1 && wcsstr(shown, L"...") && !wcsncmp(shown, L"bloodgulch", 10), "%d lines of \"%ls\"", lines,
			shown);
		/* the tile without a picture: the same names centered in its taller box */
		box.y1 = (short)(box.y0 + 48);
		for (index = 0; index < (int)NUMBEROF(stock); index++)
			check_box(stock[index], box, 1, _text_justification_center, FALSE, shown);
		return 0;
	}

	if (!strcmp(case_name, "any-text-any-box"))
	{
		/* texts of real words in boxes of every width, one to three lines tall, both fonts, every justification */
		static wchar_t const *const words[] = { L"The", L"Silent", L"Cartographer", L"Assault", L"on", L"the",
			L"Control", L"Room,", L"a", L"Truth", L"and", L"Reconciliation.", L"343", L"Guilty", L"Spark", L"I",
			L"Chiron", L"TL-34", L"Extinction:", L"Reloaded", L"of", L"Community;", L"v2" };
		int trial;

		for (trial = 0; trial < 4000; trial++)
		{
			static wchar_t text[256];
			int font = roll(2), count = 1 + roll(8), index, held = 1 + roll(3);
			rectangle2d box;

			text[0] = 0;
			for (index = 0; index < count; index++)
			{
				if (index)
					wcscat(text, roll(8) ? L" " : L"  ");
				wcscat(text, words[roll((int)NUMBEROF(words))]);
			}
			box.x0 = (short)(roll(200) - 20);
			box.y0 = (short)(roll(200) - 20);
			box.x1 = (short)(box.x0 + 24 + roll(260));
			/* (a box of whole lines: the next line's baseline is at or below its bottom) */
			box.y1 = (short)(box.y0 + held * LINE_HEIGHT(font) + roll(fonts[font].ascending_height + 1));
			check_box(text, box, font, (short)roll(3), roll(2), shown);
		}
		return 0;
	}

	if (!strcmp(case_name, "a-line-that-only-just-fits"))
	{
		/* a line that does not wrap whose last glyph's ink ends at the box's edge is whole; a unit narrower, it ends
		in an ellipsis after a word (the game's own test would turn the last glyph down a unit early) */
		static wchar_t const *const texts[] = { L"RED TEAM", L"The Library", L"Capture the Flag", L"2 MINUTES" };
		int font, index;

		for (font = 0; font < 2; font++)
			for (index = 0; index < (int)NUMBEROF(texts); index++)
			{
				short width = ink_width(texts[index], font);
				rectangle2d box = { 40, 40, (short)(40 + width), (short)(40 + LINE_HEIGHT(font)) };

				check_box(texts[index], box, font, _text_justification_left, FALSE, shown);
				CHECK(!wcscmp(shown, texts[index]), "\"%ls\" in a box as wide as its ink is shown as \"%ls\"",
					texts[index], shown);
				box.x1--;
				check_box(texts[index], box, font, _text_justification_left, FALSE, shown);
				CHECK(wcscmp(shown, texts[index]) && wcsstr(shown, L"..."), "\"%ls\" in a box a unit narrower than "
					"its ink is shown as \"%ls\"", texts[index], shown);
			}
		return 0;
	}

	if (!strcmp(case_name, "a-line-below-the-box"))
	{
		/* three lines of text in a box of two: two lines, the second ending in an ellipsis, and the text is said to
		have had a line left out (an authored text's report) */
		static wchar_t fitted[UI_TEXT_FIT_CAPACITY];
		wchar_t const *text = L"Defend the Control Room against wave after wave of Covenant troops.";
		rectangle2d box = { 0, 0, 150, (short)(2 * LINE_HEIGHT(1)) }, text_bounds;
		boolean line_left_out = FALSE;
		int lines = check_box(text, box, 1, _text_justification_left, FALSE, shown);

		CHECK(lines == 2 && wcsstr(shown, L"..."), "%d lines of \"%ls\"", lines, shown);
		draw_string_set_draw_mode(1, NONE, _text_justification_left, UI_DRAW_TEXT_WRAP_HORIZONTALLY, NULL);
		ui_widget_port_text_fit(&box, text, fitted, &text_bounds, &line_left_out);
		CHECK(line_left_out, "a line left out is not said");
		/* authored breaks count as lines */
		lines = check_box(L"One\r\nTwo\r\nThree", box, 1, _text_justification_left, FALSE, shown);
		CHECK(lines == 2 && !wcsncmp(shown, L"One\r\nTwo...", 11), "%d lines of \"%ls\"", lines, shown);
		return 0;
	}

	fprintf(stderr, "unknown case %s\n", case_name);
	return 2;
}
