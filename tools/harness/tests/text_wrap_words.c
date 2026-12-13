/*
TEXT_WRAP_WORDS.C (test)

The real unicode text layout (parse_unicode_string, draw_unicode_string, draw_unicode_string_partial and the
measuring functions of draw_string.c) and the error dialog's layout (ui_widget.c), over two fake fonts whose glyphs
differ in advance, ink width and origin. A box that wraps breaks its lines at spaces, in the box it is drawn in, in
every justification: no word is split unless it is wider than the box alone, no glyph's ink passes the box's edge,
and a line is as full as it can be. test_text_wrap_words.py takes the code (under_test.inc) and its structures
(config.inc). Bug class: text measured in one box, drawn in another.
*/

#include <limits.h>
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
#define display_assert(message, file, line, fatal) ((void)0)
#define system_exit(code) exit(code)
#define text_filter_unicode(string) (string)

static short rectangle2d_width(rectangle2d const *rectangle)
{
	return (short)(rectangle->x1 - rectangle->x0);
}

/* the fonts: 0 the large one (9 units up, 3 down, 2 between lines, a line begins 3 in), 1 the small one */
struct font_header
{
	short ascending_height;
	short descending_height;
	short leading_height;
	short leading_width;
};
static struct font_header fonts[2] = { { 9, 3, 2, 3 }, { 6, 2, 1, 2 } };
#define LINE_HEIGHT(font) (fonts[font].ascending_height + fonts[font].descending_height + fonts[font].leading_height)

#include "config.inc"

static struct font_character glyphs[2][128];

static struct font_header *styled_font_get(long font_index, short style)
{
	return &fonts[font_index];
}

/* a glyph of either font. The large font's advances run from 4 to 8, its ink is a unit narrower than its advance or a
unit wider (it overhangs the next glyph), and its origin runs from -1 (drawn a unit right of the pen) to 2; a space
has no ink, less than none as the game's fonts have it. The small font is about half as wide. */
static struct font_character *font_get_character_by_ascii_code(struct font_header *header, word character)
{
	int font = (int)(header - fonts);
	struct font_character *glyph;

	if (character < 0x20 || character >= 128)
		return NULL;
	glyph = &glyphs[font][character];
	glyph->character = character;
	if (font == 0)
	{
		glyph->character_width = (short)(4 + character % 5);
		glyph->bitmap_width = (short)(glyph->character_width - 1 + (character % 3 == 0 ? 2 : 0));
		glyph->bitmap_origin_x = (short)(character % 4 - 1);
	}
	else
	{
		glyph->character_width = (short)(2 + character % 3);
		glyph->bitmap_width = (short)(glyph->character_width - 1);
		glyph->bitmap_origin_x = 0;
	}
	if (character == ' ')
	{
		glyph->bitmap_width = -2;
		glyph->bitmap_origin_x = 0;
	}
	glyph->bitmap_height = 12;
	glyph->bitmap_origin_y = header->ascending_height;
	return glyph;
}

typedef void (*draw_character_proc)(struct parse_string_state *state, struct font_header *font,
	struct font_character *character, pixel32 color, short x0, short y0, short x, short y, short dx, short dy);

/* the draw mode, as draw_string.c's own functions set it (the fonts here are indices) */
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

#define WRAP FLAG(_draw_text_wrap_horizontally_bit)

/* the glyphs with ink one draw drew: the character, where (as clipped) and how wide */
struct drawn { word character; short x, y, dx; };
static struct drawn drawn[1024];
static int drawn_count;

static void record(struct parse_string_state *state, struct font_header *header, struct font_character *character,
	pixel32 color, short x0, short y0, short x, short y, short dx, short dy)
{
	if (character->character != ' ' && drawn_count < 1024)
		drawn[drawn_count++] = (struct drawn){ character->character, x0, y0, dx };
}

static struct font_character *glyph_of(wchar_t character)
{
	return font_get_character_by_ascii_code(&fonts[font_drawing_globals.current_font_index], (word)character);
}

/* the text's line breaks ('\r', and "|n" as the parser reads it; a '\n' after a '\r' has no glyph and is no word's) */
static int break_at(wchar_t const *text, int index)
{
	return text[index] == L'\r' || text[index] == L'\n' ? 1 : text[index] == L'|' && text[index + 1] == L'n' ? 2 : 0;
}

/* whether the word text[start, end) can be drawn on a line of its own in a box `width` wide: the test's own sum,
from the glyph table (a glyph's ink ends at pen - origin + ink width) */
static int word_fits_alone(wchar_t const *text, int start, int end, short width)
{
	short pen = fonts[font_drawing_globals.current_font_index].leading_width;
	int index;

	for (index = start; index < end; index++)
	{
		struct font_character *glyph = glyph_of(text[index]);

		if (index > start && pen - glyph->bitmap_origin_x + glyph->bitmap_width > width)
			return 0;
		pen += glyph->character_width;
	}
	return 1;
}

/* the sum of the advances of text[start, end) */
static short advance(wchar_t const *text, int start, int end)
{
	short sum = 0;
	int index;

	for (index = start; index < end; index++)
		if (!break_at(text, index) && !(index > 0 && break_at(text, index - 1) == 2))
			sum += glyph_of(text[index])->character_width;
	return sum;
}

/* draws `text` in `box` (tall enough for every line) with the wrap flag, left justified, and checks the lines it made
against the text and the glyph table; then centered and right justified, where the lines must be the same ones, each
placed by its own width but never with its ink left of the box (a glyph of a line wider than its box is clipped at the box's edge, as the game clips it).
Returns the number of lines with ink, and leaves the left-justified glyphs in `drawn`. */
static int check_text(wchar_t const *text, rectangle2d box)
{
	static short glyph_offset[1024], glyph_line_width[1024], glyph_line_ink_left[1024], glyph_y[1024];   /* a glyph in its line, left justified */
	short const justification = _text_justification_left;
	short other;
	static int glyph_index[1024];   /* a drawn glyph's index in the text */
	static int word_start[1024], word_end[1024];   /* the word a drawn glyph is of */
	struct font_header *font = &fonts[font_drawing_globals.current_font_index];
	short width = (short)(box.x1 - box.x0);
	int expected = 0;
	int any_long_word = 0;
	int lines = 0;
	int index, first;

	for (index = 0; text[index]; index++)
	{
		int start = index;

		if (text[index] == L' ')
			continue;
		if (break_at(text, index))
		{
			index += break_at(text, index) - 1;
			continue;
		}
		while (text[index] && text[index] != L' ' && !break_at(text, index))
			index++;
		if (!word_fits_alone(text, start, index, width))
			any_long_word = 1;
		for (; start < index; start++, expected++)
		{
			glyph_index[expected] = start;
			word_start[expected] = expected && word_end[expected - 1] == index ? word_start[expected - 1] : start;
			word_end[expected] = index;
		}
		index--;
	}

	font_drawing_globals.current_justification = justification;
	font_drawing_globals.current_flags = WRAP;
	draw_string_set_indents(0, 0);
	draw_string_port_reports_clear();
	drawn_count = 0;
	draw_unicode_string(record, &box, NULL, NULL, 0, text);

	CHECK(drawn_count == expected, "width %d, justification %d: %d glyphs drawn of %d (%ls)", width, justification,
		drawn_count, expected, text);
	CHECK(!draw_string_port_line_not_drawn(), "width %d: a line was left out of a box with room (%ls)", width, text);
	CHECK(!!draw_string_port_cut_a_word() == any_long_word, "width %d, justification %d: a word cut is reported %d, "
		"and a word is wider than the box %d (%ls)", width, justification, draw_string_port_cut_a_word(),
		any_long_word, text);

	for (first = 0; first < drawn_count; )
	{
		int last = first;   /* the line's glyphs: [first, last] */
		int line_start, line_end, paragraph_end, next;
		int forced;
		short pen, line_width, line_ink_left;

		while (last + 1 < drawn_count && drawn[last + 1].y == drawn[first].y)
			last++;
		lines++;
		CHECK(first == 0 || drawn[first].y > drawn[first - 1].y, "width %d: a line above the one before (%ls)", width,
			text);
		for (index = first; index <= last; index++)
			CHECK(drawn[index].character == (word)text[glyph_index[index]], "width %d: glyph %d is '%c', not '%c' (%ls)",
				width, index, drawn[index].character, (char)text[glyph_index[index]], text);

		/* where the line starts in the text: at its first glyph when the line before was broken, at the paragraph's
		start (its spaces too) when not; and whether it ends its paragraph */
		line_start = glyph_index[first];
		while (line_start > 0 && text[line_start - 1] == L' ')
			line_start--;
		if (line_start > 0 && !break_at(text, line_start - 1) && !(line_start > 1 && break_at(text, line_start - 2) == 2))
			line_start = glyph_index[first];
		/* (a paragraph that starts with spaces: its first word is on a line of its own, after a line of the spaces,
		when it does not fit after them) */
		if (line_start < glyph_index[first])
		{
			short word_pen = (short)(font->leading_width + advance(text, line_start, glyph_index[first]));

			for (index = glyph_index[first]; index < word_end[first]; index++)
			{
				struct font_character *glyph = glyph_of(text[index]);

				if (word_pen - glyph->bitmap_origin_x + glyph->bitmap_width > width)
					line_start = glyph_index[first];
				word_pen += glyph->character_width;
			}
		}
		line_end = glyph_index[last] + 1;
		for (paragraph_end = line_end; text[paragraph_end] == L' '; paragraph_end++)
			;
		next = last + 1 < drawn_count ? glyph_index[last + 1] : -1;
		if (next != paragraph_end)
			line_end = paragraph_end;   /* (a line that ends its paragraph keeps the spaces at its end) */

		/* a word is whole unless it is wider than the box alone */
		forced = 0;
		if (first > 0 && word_start[first] == word_start[first - 1])
		{
			CHECK(!word_fits_alone(text, word_start[first], word_end[first], width),
				"width %d, justification %d: a word that fits a line is split at '%c' (%ls)", width, justification,
				drawn[first].character, text);
			forced = 1;
		}

		/* where the line is drawn: the pen of its first glyph, by the justification, from its width (its advances,
		without the spaces at the end of a broken line) */
		line_width = advance(text, line_start, line_end);
		pen = (short)(box.x0 + font->leading_width + advance(text, line_start, glyph_index[first]) -
			glyph_of(drawn[first].character)->bitmap_origin_x);
		CHECK(drawn[first].x == pen,
			"width %d, justification %d: the line of '%c' starts at %d, not %d (%ls)", width, justification,
			drawn[first].character, drawn[first].x, pen, text);

		line_ink_left = SHRT_MAX;
		for (index = first; index <= last; index++)
		{
			struct font_character *glyph = glyph_of(drawn[index].character);

			glyph_offset[index] = advance(text, line_start, glyph_index[index]);
			glyph_line_width[index] = line_width;
			glyph_y[index] = drawn[index].y;
			if (glyph->bitmap_width > 0 && glyph_offset[index] - glyph->bitmap_origin_x < line_ink_left)
				line_ink_left = (short)(glyph_offset[index] - glyph->bitmap_origin_x);
		}
		for (index = first; index <= last; index++)
			glyph_line_ink_left[index] = line_ink_left;

		/* every glyph is whole and inside the box (but the first of a line no glyph fits) */
		for (index = first; index <= last; index++)
			if (index > first || !forced)
					CHECK(drawn[index].dx == glyph_of(drawn[index].character)->bitmap_width &&
						drawn[index].x + drawn[index].dx <= box.x1,
						"width %d: the ink of '%c' is cut or past the edge: %d wide at %d, the edge %d (%ls)", width,
						drawn[index].character, drawn[index].dx, drawn[index].x, box.x1, text);

		/* the line is as full as it can be: the glyph the next line starts with would not have fit here */
		CHECK(next < 0 || next == paragraph_end || break_at(text, paragraph_end), "width %d: glyphs out of order (%ls)",
			width, text);
		if (next >= 0 && next == paragraph_end)
		{
			short next_pen = (short)(box.x0 + font->leading_width + advance(text, line_start, next));
			int fits = 1;

			for (index = next; index < word_end[last + 1] && fits; index++)
			{
				struct font_character *glyph = glyph_of(text[index]);

				fits = next_pen - glyph->bitmap_origin_x + glyph->bitmap_width <= box.x1;
				next_pen += glyph->character_width;
				if (word_start[last + 1] == word_start[last])
					break;   /* (a cut word: only its next letter must not fit) */
			}
			CHECK(!fits, "width %d, justification %d: the line before '%c' had room for what follows (%ls)", width,
				justification, drawn[last + 1].character, text);
		}
		first = last + 1;
	}

	for (other = _text_justification_right; other <= _text_justification_center; other++)
	{
		int recorded = 0;

		font_drawing_globals.current_justification = other;
		draw_string_port_reports_clear();
		drawn_count = 0;
		draw_unicode_string(record, &box, NULL, NULL, 0, text);
		CHECK(!!draw_string_port_cut_a_word() == any_long_word, "width %d, justification %d: a word cut is reported %d, "
			"and a word is wider than the box %d (%ls)", width, other, draw_string_port_cut_a_word(), any_long_word, text);
		for (index = 0; index < expected; index++)
		{
			struct font_character *glyph = glyph_of(text[glyph_index[index]]);
			short pen = (short)(other == _text_justification_center ? ((width - glyph_line_width[index]) >> 1) + box.x0 :
				width + box.x0 - font->leading_width - glyph_line_width[index]);
			short x0, x1;

			/* a line whose ink would start left of the box starts its ink at the edge, never right of where the
			left-justified line starts */
			if (pen + glyph_line_ink_left[index] < box.x0)
			{
				pen = (short)(box.x0 - glyph_line_ink_left[index]);
				if (pen > box.x0 + font->leading_width)
					pen = (short)(box.x0 + font->leading_width);
			}
			x0 = (short)(pen + glyph_offset[index] - glyph->bitmap_origin_x);
			x1 = (short)(x0 + glyph->bitmap_width);

			x0 = x0 < box.x0 ? box.x0 : x0;
			x1 = x1 > box.x1 ? box.x1 : x1;
			if (x1 <= x0)
				continue;   /* (wholly outside the box) */
			CHECK(recorded < drawn_count && drawn[recorded].character == (word)text[glyph_index[index]] &&
				drawn[recorded].x == x0 && drawn[recorded].dx == x1 - x0 && drawn[recorded].y == glyph_y[index],
				"width %d, justification %d: glyph %d '%c' at %d,%d %d wide, not at %d,%d %d wide: the lines are not the "
				"left-justified ones, placed by their widths with their ink in the box (%ls)", width, other, index, (char)text[glyph_index[index]],
				recorded < drawn_count ? drawn[recorded].x : -1, recorded < drawn_count ? drawn[recorded].y : -1,
				recorded < drawn_count ? drawn[recorded].dx : -1, x0, glyph_y[index], x1 - x0, text);
			recorded++;
		}
		CHECK(recorded == drawn_count, "width %d, justification %d: %d glyphs drawn, %d expected (%ls)", width, other,
			drawn_count, recorded, text);
	}
	font_drawing_globals.current_justification = _text_justification_left;
	drawn_count = 0;
	draw_string_port_reports_clear();
	draw_unicode_string(record, &box, NULL, NULL, 0, text);

	return lines;
}

static rectangle2d box_of(short width)
{
	rectangle2d box = { 10, 20, 10, 2000 };

	box.x1 = (short)(box.x0 + width);
	return box;
}

static wchar_t const *const texts[] =
{
	L"Start your own game with CREATE GAME.",
	L"Custom Campaign",
	L"Looking for public games...",
	L"Players from the Server Browser must type it to join; an invite link needs none.",
	L"a b cc ddd eeee fffff gggggg hhhhhhh iiiiiiii",
	L"Il Il Il lI lI WWW MMM iii lll III",
	L"two  spaces  between   words    and     more",
	L"A line.\rAnother, authored.\r\rA paragraph after a blank line, long enough to wrap twice or more.",
	L"Bars|nbreak a line too|n|nand twice makes a blank one",
	L"Supercalifragilisticexpialidocious is a word wider than most boxes",
	L"   A paragraph that starts with spaces,\r  and another, both long enough to wrap",
};

int main(int argc, char **argv)
{
	const char *case_name = argc > 1 ? argv[1] : "";
	unsigned int text_index;
	short width;

	font_drawing_globals.current_font_index = 0;
	font_drawing_globals.current_style = _text_style_plain;

	/* the two that showed it: the server browser's empty list ("Start your own game wit" over "h CREATE GAME.") and
	SELECT MAP's last card ("Custom Campaig" over "n"), at every width from a word's up */
	CASE("the-browser-hint-and-the-campaign-card")
	{
		for (width = 80; width <= 260; width++)
		{
			CHECK(check_text(texts[0], box_of(width)) >= 1, "no line");
			CHECK(check_text(texts[1], box_of(width)) >= 1, "no line");
		}
		return 0;
	}
	/* the class: whatever the text, the width and the justification, a word is whole, a glyph is inside the box and
	a line is as full as it can be */
	CASE("any-width-every-justification")
	{
		for (text_index = 0; text_index < sizeof(texts) / sizeof(texts[0]); text_index++)
			for (width = 24; width <= 300; width++)
				check_text(texts[text_index], box_of(width));
		return 0;
	}
	/* a box drawn narrower than the text's own (a row's text ends where its value begins): the lines are the draw
	box's, measured or drawn */
	CASE("a-draw-box-narrower-than-the-widget")
	{
		rectangle2d widget_box = box_of(222);
		rectangle2d draw_box = widget_box;
		rectangle2d text_bounds, cursor_bounds;
		int lines;

		draw_box.x0 += 9;
		draw_box.x1 -= 110;
		lines = check_text(texts[0], draw_box);
		CHECK(lines > check_text(texts[0], widget_box), "the narrower box has no more lines");
		font_drawing_globals.current_flags = WRAP;
		draw_unicode_string_compute_bounds(&draw_box, texts[0], &text_bounds, &cursor_bounds);
		CHECK(text_bounds.x1 <= draw_box.x1 && text_bounds.x0 >= draw_box.x0, "measured ink %d to %d outside %d to %d",
			text_bounds.x0, text_bounds.x1, draw_box.x0, draw_box.x1);
		CHECK(cursor_bounds.y1 - draw_box.y0 == (lines - 1) * LINE_HEIGHT(0) + fonts[0].ascending_height +
			fonts[0].descending_height, "measured %d units tall for %d lines", cursor_bounds.y1 - draw_box.y0, lines);
		return 0;
	}
	/* a word wider than the box is cut at letters, each glyph whole on its line, and that is reported; a text whose
	words fit reports nothing */
	CASE("a-word-longer-than-the-box")
	{
		static wchar_t const long_word[] = L"Supercalifragilisticexpialidocious";

		for (width = 24; width <= 120; width++)
		{
			CHECK(check_text(long_word, box_of(width)) > 1, "one line at %d", width);
			CHECK(draw_string_port_cut_a_word(), "no word cut reported at %d", width);
		}
		check_text(texts[0], box_of(120));
		CHECK(!draw_string_port_cut_a_word(), "a word cut reported for words that fit");
		return 0;
	}
	/* authored breaks stay, a blank line stays a line, and two spaces never start a line */
	CASE("authored-breaks-and-double-spaces")
	{
		short line = LINE_HEIGHT(0);

		check_text(L"one\rtwo\r\rfour", box_of(200));
		CHECK(drawn_count == 10 && drawn[3].y == drawn[0].y + line && drawn[6].y == drawn[0].y + 3 * line,
			"lines at %d, %d, %d", drawn[0].y, drawn[3].y, drawn[6].y);
		check_text(L"one|ntwo|n|nfour", box_of(200));
		CHECK(drawn_count == 10 && drawn[3].y == drawn[0].y + line && drawn[6].y == drawn[0].y + 3 * line,
			"bar lines at %d, %d, %d", drawn[0].y, drawn[3].y, drawn[6].y);
		for (width = 24; width <= 300; width++)
			check_text(texts[6], box_of(width));
		return 0;
	}
	/* a glyph drawn right of its pen (a negative origin) at the box's edge: on the line when its ink ends at the edge,
	on the next line a unit narrower */
	CASE("a-negative-origin-at-the-edge")
	{
		static wchar_t const text[] = L"xx $";   /* '$' is 36: origin -1 */
		struct font_character *glyph = glyph_of(L'$');
		short exact = (short)(fonts[0].leading_width + advance(text, 0, 3) - glyph->bitmap_origin_x + glyph->bitmap_width);

		CHECK(glyph->bitmap_origin_x == -1, "the font's '$' has origin %d", glyph->bitmap_origin_x);
		CHECK(check_text(text, box_of(exact)) == 1, "wrapped where the ink fits");
		CHECK(check_text(text, box_of((short)(exact - 1))) == 2, "one line where the ink does "
			"not fit");
		return 0;
	}
	/* a line below the box's bottom is left out, and that is reported; only then */
	CASE("a-line-not-drawn")
	{
		rectangle2d box = box_of(120);

		box.y1 = (short)(box.y0 + LINE_HEIGHT(0));   /* (room for one line: the second's baseline is below it) */
		font_drawing_globals.current_justification = _text_justification_left;
		font_drawing_globals.current_flags = WRAP;
		draw_string_port_reports_clear();
		drawn_count = 0;
		draw_unicode_string(record, &box, NULL, NULL, 0, texts[0]);
		CHECK(draw_string_port_line_not_drawn(), "a line left out is not reported");
		CHECK(drawn_count > 0 && drawn_count < 31 && drawn[drawn_count - 1].y == drawn[0].y, "%d glyphs drawn", drawn_count);
		draw_string_port_reports_clear();
		draw_unicode_string(record, &box, NULL, NULL, 0, L"Start");
		draw_unicode_string(record, &box, NULL, NULL, 0, L"Start \r");
		CHECK(!draw_string_port_line_not_drawn(), "a line left out is reported for text that fits");
		box.y1 = (short)(box.y0 + 4 * LINE_HEIGHT(0));
		draw_unicode_string(record, &box, NULL, NULL, 0, texts[0]);
		CHECK(!draw_string_port_line_not_drawn(), "a line left out is reported for a box with room");
		return 0;
	}
	/* the text after an icon (draw_string_and_hack_in_icons): measured from a cursor in the middle of a line, drawn in
	the box the measurement gives; its words are whole and it is drawn where it was measured */
	CASE("a-piece-from-a-cursor")
	{
		static wchar_t const piece[] = L" to select a profile for this player";
		short cursor_x;

		for (width = 130; width <= 260; width += 7)
			for (cursor_x = 0; cursor_x < 60; cursor_x += 11)
			{
				rectangle2d box = box_of(width);
				rectangle2d draw_bounds;
				rectangle2d cursor_bounds = box;
				static struct drawn measured[1024];
				int measured_count, index;

				font_drawing_globals.current_justification = _text_justification_left;
				font_drawing_globals.current_flags = WRAP;
				cursor_bounds.x0 = (short)(box.x0 + cursor_x);
				draw_unicode_string_compute_bounds_from_cursor(&box, piece, &draw_bounds, &cursor_bounds);
				drawn_count = 0;
				draw_unicode_string(record, &box, NULL, NULL, 0, piece);
				memcpy(measured, drawn, sizeof(drawn));
				measured_count = drawn_count;
				draw_string_port_reports_clear();
				drawn_count = 0;
				draw_unicode_string(record, &draw_bounds, NULL, NULL, 0, piece);
				CHECK(drawn_count == measured_count && drawn_count == 29, "width %d, cursor %d: %d glyphs drawn, %d "
					"measured", width, cursor_x, drawn_count, measured_count);
				CHECK(!draw_string_port_cut_a_word(), "width %d, cursor %d: a word cut", width, cursor_x);
				CHECK(drawn[0].x >= box.x0 + cursor_x, "width %d: the piece starts at %d, left of its cursor %d", width,
					drawn[0].x, box.x0 + cursor_x);
				for (index = 0; index < drawn_count; index++)
				{
					CHECK(drawn[index].x == measured[index].x && drawn[index].y == measured[index].y, "width %d, cursor "
						"%d: glyph %d drawn at %d,%d, measured at %d,%d", width, cursor_x, index, drawn[index].x,
						drawn[index].y, measured[index].x, measured[index].y);
					CHECK(drawn[index].x + drawn[index].dx <= box.x1 &&
						drawn[index].dx == glyph_of(drawn[index].character)->bitmap_width, "width %d, cursor %d: the ink "
						"of glyph %d is cut", width, cursor_x, index);
				}
				/* (the words: to select a profile for this player) */
				{
					static int const word_lengths[] = { 2, 6, 1, 7, 3, 4, 6 };
					int word_index, glyph = 0;

					for (word_index = 0; word_index < 7; word_index++)
						for (index = 0; index < word_lengths[word_index]; index++, glyph++)
							CHECK(index == 0 || drawn[glyph].y == drawn[glyph - 1].y, "width %d, cursor %d: word %d is "
								"split", width, cursor_x, word_index);
				}
			}
		return 0;
	}
	/* the error dialog: its text's authored breaks joined, its box narrowed and centered, and the text wrapped at
	words there in the large font, or in the small one when it would be too tall or has a word too long: wrapped
	then too */
	CASE("the-dialog-falls-back-wrapping")
	{
		static wchar_t const original[] = L"The game you tried to join\r\nis no longer available, or its host\r\nhas "
			L"closed it.\r\n\r\nChoose another game from the list and try once more.";
		wchar_t text[256];
		rectangle2d bounds = { 100, 50, 400, 300 };
		real_argb_color color = { 1, 1, 1, 1 };
		long font;
		int lines;

		/* room for it in the large font: the large font, wrapping */
		wcscpy(text, original);
		font = ui_widget_port_error_text_layout(text, &bounds, 200, 250, 0, 1, _text_justification_left, &color);
		CHECK(font == 0 && font_drawing_globals.current_font_index == 0, "font %ld for a text that fits", font);
		CHECK(font_drawing_globals.current_flags == WRAP, "the large font does not wrap (flags %lu)",
			(unsigned long)font_drawing_globals.current_flags);
		CHECK(bounds.x0 == 150 && bounds.x1 == 350, "the box is %d to %d, not centered 200 wide", bounds.x0, bounds.x1);
		CHECK(!wcsstr(text, L"join\r") && wcsstr(text, L"join is no longer") && wcsstr(text, L"it.\r\n\r\nChoose"),
			"the authored breaks: %ls", text);
		bounds.y1 = 2000;
		lines = check_text(text, bounds);
		CHECK(lines >= 4, "%d lines", lines);

		/* too tall in the large font: the small font, wrapping as well */
		wcscpy(text, original);
		bounds = (rectangle2d){ 100, 50, 400, 300 };
		font = ui_widget_port_error_text_layout(text, &bounds, 200, 5 * LINE_HEIGHT(0), 0, 1, _text_justification_center,
			&color);
		CHECK(font == 1 && font_drawing_globals.current_font_index == 1, "font %ld for a text too tall", font);
		CHECK(font_drawing_globals.current_flags == WRAP, "the small font does not wrap (flags %lu)",
			(unsigned long)font_drawing_globals.current_flags);
		CHECK(font_drawing_globals.current_justification == _text_justification_center, "the justification is lost");
		drawn_count = 0;
		draw_string_port_reports_clear();
		draw_unicode_string(record, &bounds, NULL, NULL, 0, text);
		CHECK(drawn_count > 0 && drawn[drawn_count - 1].y > drawn[0].y + 2 * LINE_HEIGHT(1), "the small font's text is "
			"not wrapped: its last glyph is at %d, its first at %d", drawn[drawn_count - 1].y, drawn[0].y);
		CHECK(!draw_string_port_line_not_drawn() && !draw_string_port_cut_a_word(), "the small font's text does not fit");

		/* a word too long for a line of the large font: the small font */
		wcscpy(text, L"Supercalifragilisticexpialidocious");
		bounds = (rectangle2d){ 100, 50, 400, 300 };
		font = ui_widget_port_error_text_layout(text, &bounds, 130, 250, 0, 1, _text_justification_left, &color);
		CHECK(font == 1, "font %ld for a word too long", font);
		/* and no small font in the map: the large one, still wrapping */
		bounds = (rectangle2d){ 100, 50, 400, 300 };
		font = ui_widget_port_error_text_layout(text, &bounds, 130, 250, 0, NONE, _text_justification_left, &color);
		CHECK(font == 0 && font_drawing_globals.current_flags == WRAP, "font %ld, flags %lu without a small font", font,
			(unsigned long)font_drawing_globals.current_flags);
		return 0;
	}

	fprintf(stderr, "unknown case %s\n", case_name);
	return 2;
}
