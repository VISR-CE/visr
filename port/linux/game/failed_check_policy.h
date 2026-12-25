/*
FAILED_CHECK_POLICY.H

What a failed check (an assertion, a halt) does. Every check has one kind, from two things: the shape of its
expression and the folder its source file is in. The shape decides first, because it says what carrying on would
do: past a check that a pointer is set the game reads through NULL, past a check of an index it reads or writes
outside an array, and past a place marked unreachable the code after it was never written to run. Those stop in
every folder. Only a check of a value (an equality, a flag) takes its folder's kind. A short list of exceptions by
file and original line holds the checks that reading has shown to belong elsewhere. The shape is worked out from
the expression's operators by failed_check_shape, never from what a message says.

Today every check stops the game whatever its kind, as it always has: failed_check_stops answers for the game, and
the kind is only written to the journal (failed_check.c), where it shows which failures a later build would carry on
past. tools/test_failed_check_policy.py holds every check in source/ to exactly one kind.

This header is plain C with no game types, so that the test builds it as it is.
*/

#ifndef __FAILED_CHECK_POLICY_H
#define __FAILED_CHECK_POLICY_H

#include <stddef.h>

enum
{
	/* the game cannot go on: what the check guards is memory, a file or another machine's view of the game */
	_failed_check_stop = 0,
	/* only this frame's picture or sound can be wrong */
	_failed_check_continue,
	/* the game's state may be wrong from here on: carry on, and say so in reports and saved games made after it */
	_failed_check_continue_and_mark,
	NUMBER_OF_FAILED_CHECK_KINDS,

	_failed_check_no_kind = -1
};

/* the shape of a check's expression (failed_check_shape) */
enum
{
	/* no expression (a halt, or display_assert and system_exit written out), FALSE, !"text" */
	_failed_check_shape_unreachable = 0,
	/* names only, joined by && || ! -> . []: "widget", "group->shader", "dest && src" */
	_failed_check_shape_pointer,
	/* a call or a macro with arguments and no comparison: "valid_real(x)", "TEST_FLAG(flags, bit)" */
	_failed_check_shape_call,
	/* a comparison by order: "index>=0 && index<count", "depth < 32" */
	_failed_check_shape_range,
	/* what is left: an equality, a test of bits, arithmetic */
	_failed_check_shape_value,
	NUMBER_OF_FAILED_CHECK_SHAPES
};

/* which shapes take their folder's kind; the others stop in every folder. A range check stops because most guard a
subscript; one that reading shows to be a plain range of values (a gain from 0 to 1) goes on the exception list. */
static const unsigned char failed_check_shape_takes_folder_kind[NUMBER_OF_FAILED_CHECK_SHAPES] =
{
	0, /* unreachable */
	0, /* pointer */
	0, /* call */
	0, /* range */
	1, /* value */
};

struct failed_check_folder
{
	const char *folder;
	short kind;
};

struct failed_check_exception
{
	const char *file;
	long line;
	short kind;
};

/* every folder of source/ that holds a check, with the kind of its checks of a value; a check in a folder that is
not here has no kind, and the test fails */
static const struct failed_check_folder failed_check_folders[] =
{
	{ "ai", _failed_check_continue_and_mark },
	{ "devices", _failed_check_continue_and_mark },
	{ "game", _failed_check_continue_and_mark },
	{ "hs", _failed_check_continue_and_mark },
	{ "items", _failed_check_continue_and_mark },
	{ "objects", _failed_check_continue_and_mark },
	{ "physics", _failed_check_continue_and_mark },
	{ "scenario", _failed_check_continue_and_mark },
	{ "units", _failed_check_continue_and_mark },

	{ "bitmaps", _failed_check_continue },
	{ "effects", _failed_check_continue },
	{ "interface", _failed_check_continue },
	{ "rasterizer", _failed_check_continue },
	{ "render", _failed_check_continue },
	{ "sound", _failed_check_continue },
	{ "text", _failed_check_continue },

	{ "cache", _failed_check_stop },
	{ "memory", _failed_check_stop },
	{ "networking", _failed_check_stop },
	{ "saved games", _failed_check_stop },

	/* not read yet: these stop until someone has read their checks */
	{ "bink", _failed_check_stop },
	{ "bungie_net", _failed_check_stop },
	{ "camera", _failed_check_stop },
	{ "cseries", _failed_check_stop },
	{ "cutscene", _failed_check_stop },
	{ "dialogs", _failed_check_stop },
	{ "input", _failed_check_stop },
	{ "main", _failed_check_stop },
	{ "math", _failed_check_stop },
	{ "models", _failed_check_stop },
	{ "shaders", _failed_check_stop },
	{ "structures", _failed_check_stop },
	{ "tag_files", _failed_check_stop },
	{ "tool", _failed_check_stop },
};

/* checks whose shape and folder give them the wrong kind, by the file name and line the check itself gives, or with
line 0 every check in the file; each must name a check that exists and change its kind (the test fails for one that
does not) */
static const struct failed_check_exception failed_check_exceptions[] =
{
	/* the screens that write a profile or a game type as each value changes: a wrong list index there becomes the
	active profile or an entry of the profile cache, in a file */
	{ "ui_widget_event_handler_functions.c", 0, _failed_check_stop },
	{ "ui_widget_game_data_input_functions.c", 0, _failed_check_stop },
	/* a swarm whose count of units differs from its actor's: the swarm's arrays are then indexed past their count */
	{ "actors.c", 1414, _failed_check_stop },
};

#define FAILED_CHECK_NUMBER_OF_FOLDERS ((int)(sizeof(failed_check_folders) / sizeof(failed_check_folders[0])))
#define FAILED_CHECK_NUMBER_OF_EXCEPTIONS ((int)(sizeof(failed_check_exceptions) / sizeof(failed_check_exceptions[0])))

static int failed_check_separator(char character)
{
	return character == '\\' || character == '/';
}

static char failed_check_lower(char character)
{
	return character >= 'A' && character <= 'Z' ? (char)(character - 'A' + 'a') : character;
}

/* whether the path component of `length` characters at `component` is `name`, whatever its case */
static int failed_check_component_is(const char *component, size_t length, const char *name)
{
	size_t index;

	for (index = 0; index < length; index++)
	{
		if (!name[index] || failed_check_lower(component[index]) != name[index])
		{
			return 0;
		}
	}

	return !name[length];
}

/* the file name of a check's path: what follows its last separator */
static const char *failed_check_file_name(const char *file)
{
	const char *name = file;

	for (; file && *file; file++)
	{
		if (failed_check_separator(*file))
		{
			name = file + 1;
		}
	}

	return name ? name : "";
}

/* the folder of source/ a check's file is in, as an index into failed_check_folders, or -1: the component after
"source" where the path has one ("c:\halo\SOURCE\ai\actors.c", "source/objects/widgets/glow.c"), the first that is
not ".." otherwise ("..\math\real_math.h"). A path with no folder ("game_state.c") has none. */
static int failed_check_folder_index(const char *file)
{
	const char *component = file;
	const char *first = NULL;
	size_t first_length = 0;
	int after_source = 0;
	int index;

	while (component && *component)
	{
		const char *end = component;

		while (*end && !failed_check_separator(*end))
		{
			end++;
		}

		if (!*end)
		{
			break; /* the file name */
		}

		if (after_source || (!first && !failed_check_component_is(component, (size_t)(end - component), "..")
			&& !failed_check_component_is(component, (size_t)(end - component), ".")))
		{
			first = component;
			first_length = (size_t)(end - component);
			if (after_source)
			{
				break;
			}
		}

		after_source = failed_check_component_is(component, (size_t)(end - component), "source");
		component = end + 1;
	}

	if (first)
	{
		for (index = 0; index < FAILED_CHECK_NUMBER_OF_FOLDERS; index++)
		{
			if (failed_check_component_is(first, first_length, failed_check_folders[index].folder))
			{
				return index;
			}
		}
	}

	return -1;
}

/* the exception for a check, as an index into failed_check_exceptions, or -1 */
static int failed_check_exception_index(const char *file, long line)
{
	const char *name = failed_check_file_name(file);
	size_t length = 0;
	int index;

	while (name[length])
	{
		length++;
	}

	for (index = 0; index < FAILED_CHECK_NUMBER_OF_EXCEPTIONS; index++)
	{
		if ((failed_check_exceptions[index].line == line || !failed_check_exceptions[index].line)
			&& failed_check_component_is(name, length, failed_check_exceptions[index].file))
		{
			return index;
		}
	}

	return -1;
}

static int failed_check_name_character(char character)
{
	return (character >= 'a' && character <= 'z') || (character >= 'A' && character <= 'Z')
		|| (character >= '0' && character <= '9') || character == '_';
}

/* The shape of a check's expression, as the compiler writes it out (#expr), from its operators alone. Text in
quotes is passed over. An expression with a comparison by order is a range whatever else it holds; then one with a
call is a call; then one with any other operator is a value; one with none is a pointer. */
static short failed_check_shape(const char *expression)
{
	const char *text = expression;
	const char *name = NULL; /* the start of the name just read, while nothing but spaces has followed it */
	size_t name_length = 0;
	int ordered = 0, call = 0, other = 0, names = 0, numbers_only = 1, text_negated = 0, anything = 0;
	char previous = 0; /* the last character that was not a space */

	if (!text)
	{
		return _failed_check_shape_unreachable;
	}

	while (*text)
	{
		char character = *text;

		if (character == ' ' || character == '\t' || character == '\n' || character == '\r')
		{
			text++;
			continue;
		}

		anything = 1;
		if (character == '"' || character == '\'')
		{
			/* a string or a character: !"unreachable" is the idiom for a place that is never reached */
			if (character == '"' && previous == '!')
			{
				text_negated = 1;
			}
			for (text++; *text && *text != character; text++)
			{
				if (*text == '\\' && text[1])
				{
					text++;
				}
			}
			if (*text)
			{
				text++;
			}
			name = NULL;
			previous = character;
			continue;
		}

		if (failed_check_name_character(character))
		{
			const char *start = text;

			while (failed_check_name_character(*text))
			{
				text++;
			}
			name = start;
			name_length = (size_t)(text - start);
			if (!(*start >= '0' && *start <= '9'))
			{
				names++;
				if (!failed_check_component_is(start, name_length, "false"))
				{
					numbers_only = 0;
				}
			}
			else if (!(name_length == 1 && *start == '0'))
			{
				numbers_only = 0;
			}
			previous = text[-1];
			continue;
		}

		switch (character)
		{
		case '(':
			/* a name and then a parenthesis is a call, or a macro that may hide anything; sizeof is neither */
			if (name && !failed_check_component_is(name, name_length, "sizeof"))
			{
				call = 1;
			}
			break;
		case ')': case '[': case ']': case '.': case ',':
			break;
		case '!':
			if (text[1] == '=')
			{
				other = 1;
				text++;
			}
			break;
		case '-':
			if (text[1] == '>')
			{
				text++;
			}
			else
			{
				other = 1;
			}
			break;
		case '&': case '|':
			if (text[1] == character)
			{
				text++;
			}
			else
			{
				other = 1;
			}
			break;
		case '<': case '>':
			if (text[1] == character)
			{
				other = 1; /* a shift */
				text++;
			}
			else
			{
				ordered = 1;
				if (text[1] == '=')
				{
					text++;
				}
			}
			break;
		default:
			other = 1;
			if (text[1] == '=')
			{
				text++;
			}
			break;
		}

		name = NULL;
		previous = character;
		text++;
	}

	if (!anything || text_negated || (names + other + call + ordered == 0) || (numbers_only && !other && !call && !ordered))
	{
		/* nothing, !"text", 0, FALSE */
		return _failed_check_shape_unreachable;
	}

	return ordered ? _failed_check_shape_range
		: call ? _failed_check_shape_call
		: other ? _failed_check_shape_value
		: _failed_check_shape_pointer;
}

static const char *failed_check_shape_name(short shape)
{
	switch (shape)
	{
	case _failed_check_shape_pointer: return "pointer";
	case _failed_check_shape_call: return "call";
	case _failed_check_shape_range: return "range";
	case _failed_check_shape_value: return "value";
	default: return "unreachable";
	}
}

/* a check's kind from the tables alone: _failed_check_no_kind for a check of a value in a file in no listed folder */
static short failed_check_listed_kind(const char *file, long line, const char *expression)
{
	int exception = failed_check_exception_index(file, line);
	short shape;
	int folder;

	if (exception >= 0)
	{
		return failed_check_exceptions[exception].kind;
	}

	folder = failed_check_folder_index(file);
	if (folder < 0)
	{
		return _failed_check_no_kind;
	}

	shape = failed_check_shape(expression);
	return failed_check_shape_takes_folder_kind[shape] ? failed_check_folders[folder].kind : _failed_check_stop;
}

/* a check's kind: a check the tables do not know (the port's own code, a path with no folder) stops */
static short failed_check_kind(const char *file, long line, const char *expression)
{
	short kind = failed_check_listed_kind(file, line, expression);

	return kind == _failed_check_no_kind ? _failed_check_stop : kind;
}

static const char *failed_check_kind_name(short kind)
{
	switch (kind)
	{
	case _failed_check_continue: return "continue";
	case _failed_check_continue_and_mark: return "continue-and-mark";
	default: return "stop";
	}
}

/* whether the game stops at a failed check of this kind: always, in this build. The one place that changes when
kinds other than "stop" take effect. */
static int failed_check_stops(short kind)
{
	(void)kind;
	return 1;
}

#endif /* __FAILED_CHECK_POLICY_H */
