/*
FAILED_CHECK_JOURNAL.H

The journal of failed checks: which places have failed and how often in this run, which failures get a record, and
a record's text. failed_check.c fills in a record from the game and appends the text to a file in the data folder.
Nothing here or there sends it anywhere.

A record is one line of JSON:

	{"time":1798100000,"build":"0.6.26 (20261224.1)","file":"c:\\halo\\SOURCE\\ai\\actors.c","line":1414,
	 "expression":"swarm->unit_count<=...","check":"swarm->unit_count<=...","shape":"range","kind":"stop","stopped":true,"count":1,"map":"levels\\b30\\b30",
	 "game":"campaign","role":"host","tick":5121,"calls":["0012ab34","0012cd56"]}

It holds what the game was doing and where, and nothing about the player: no names, addresses or device identifiers.

Plain C with no game types, so that tools/test_failed_check_journal.py builds it as it is.
*/

#ifndef __FAILED_CHECK_JOURNAL_H
#define __FAILED_CHECK_JOURNAL_H

#include <stdio.h>
#include <string.h>

enum
{
	/* places counted one by one in a run; the rest share one count */
	FAILED_CHECK_MAXIMUM_PLACES = 512,
	/* records for failures the game carried on past, in a run */
	FAILED_CHECK_MAXIMUM_RECORDS = 64,
	/* and at most one for a place in this long */
	FAILED_CHECK_PLACE_SECONDS = 60,
	FAILED_CHECK_MAXIMUM_CALLS = 16,
	FAILED_CHECK_RECORD_SIZE = 8192,
	/* the journal file is set aside as its one older copy when it has grown past this */
	FAILED_CHECK_MAXIMUM_FILE_BYTES = 256 * 1024
};

struct failed_check_place
{
	const char *file; /* NULL: the place shared by those past the table's size */
	long line;
	unsigned long count;
	long long recorded_seconds;
	int recorded;
};

struct failed_check_journal
{
	struct failed_check_place places[FAILED_CHECK_MAXIMUM_PLACES + 1];
	int place_count;
	int record_count;
};

struct failed_check_record
{
	long long time; /* seconds since 1970 */
	const char *build;
	const char *file;
	long line;
	const char *expression; /* "" for a halt */
	const char *check; /* the expression again, or the check's own message */
	const char *shape;
	const char *kind;
	int stopped;
	unsigned long count;
	const char *map;
	const char *game;
	const char *role;
	long tick; /* -1: no game time */
	unsigned long calls[FAILED_CHECK_MAXIMUM_CALLS]; /* the calling frames' addresses, nearest first */
	int call_count;
};

static struct failed_check_place *failed_check_place_find(struct failed_check_journal *journal, const char *file,
	long line)
{
	struct failed_check_place *place;
	int index;

	for (index = 0; index < journal->place_count; index++)
	{
		place = &journal->places[index];
		if (place->line == line && (place->file == file || (file && place->file && !strcmp(place->file, file))))
		{
			return place;
		}
	}

	if (file && journal->place_count < FAILED_CHECK_MAXIMUM_PLACES)
	{
		place = &journal->places[journal->place_count++];
	}
	else
	{
		/* the shared place is the table's last entry, and is never searched for */
		place = &journal->places[FAILED_CHECK_MAXIMUM_PLACES];
		file = NULL;
		line = 0;
	}

	place->file = file;
	place->line = line;
	return place;
}

/* Count a failure at a place and say whether it gets a record. A failure that stops the game always does: it is
the last thing the run writes. One the game carries on past does unless its place had one in the last minute or the
run has had its share. Returns the place's count, this failure included. */
static unsigned long failed_check_note(struct failed_check_journal *journal, const char *file, long line,
	long long now_seconds, int stops, int *record)
{
	struct failed_check_place *place = failed_check_place_find(journal, file, line);

	place->count++;
	*record = stops
		|| (journal->record_count < FAILED_CHECK_MAXIMUM_RECORDS
			&& (!place->recorded || now_seconds - place->recorded_seconds >= FAILED_CHECK_PLACE_SECONDS
				|| now_seconds < place->recorded_seconds));

	if (*record)
	{
		place->recorded = 1;
		place->recorded_seconds = now_seconds;
		if (!stops)
		{
			journal->record_count++;
		}
	}

	return place->count;
}

/* append `text` to the record as a JSON string, cut to `maximum` characters of it; returns the new length */
static int failed_check_append_string(char *buffer, int size, int length, const char *text, int maximum)
{
	static const char digits[] = "0123456789abcdef";
	int count;

	if (length < size - 1)
	{
		buffer[length++] = '"';
	}

	for (count = 0; text && *text && count < maximum && length < size - 8; text++, count++)
	{
		unsigned char character = (unsigned char)*text;

		if (character == '"' || character == '\\')
		{
			buffer[length++] = '\\';
			buffer[length++] = (char)character;
		}
		else if (character < 0x20 || character >= 0x7f)
		{
			/* a control character, or a byte of text that may not be UTF-8 */
			buffer[length++] = '\\';
			buffer[length++] = 'u';
			buffer[length++] = '0';
			buffer[length++] = '0';
			buffer[length++] = digits[character >> 4];
			buffer[length++] = digits[character & 15];
		}
		else
		{
			buffer[length++] = (char)character;
		}
	}

	if (length < size - 1)
	{
		buffer[length++] = '"';
	}

	buffer[length] = 0;
	return length;
}

static int failed_check_append(char *buffer, int size, int length, const char *text)
{
	for (; *text && length < size - 1; text++)
	{
		buffer[length++] = *text;
	}

	buffer[length] = 0;
	return length;
}

/* a record's line, with its newline, in `buffer` of FAILED_CHECK_RECORD_SIZE or more; returns its length */
static int failed_check_record_format(char *buffer, int size, const struct failed_check_record *record)
{
	char number[64];
	int length = 0;
	int index;

	buffer[0] = 0;
	snprintf(number, sizeof(number), "{\"time\":%lld,\"build\":", record->time);
	length = failed_check_append(buffer, size, length, number);
	length = failed_check_append_string(buffer, size, length, record->build, 64);
	length = failed_check_append(buffer, size, length, ",\"file\":");
	length = failed_check_append_string(buffer, size, length, record->file, 128);
	snprintf(number, sizeof(number), ",\"line\":%ld,\"expression\":", record->line);
	length = failed_check_append(buffer, size, length, number);
	length = failed_check_append_string(buffer, size, length, record->expression, 300);
	length = failed_check_append(buffer, size, length, ",\"check\":");
	length = failed_check_append_string(buffer, size, length, record->check, 300);
	length = failed_check_append(buffer, size, length, ",\"shape\":");
	length = failed_check_append_string(buffer, size, length, record->shape, 32);
	length = failed_check_append(buffer, size, length, ",\"kind\":");
	length = failed_check_append_string(buffer, size, length, record->kind, 32);
	snprintf(number, sizeof(number), ",\"stopped\":%s,\"count\":%lu,\"map\":", record->stopped ? "true" : "false",
		record->count);
	length = failed_check_append(buffer, size, length, number);
	length = failed_check_append_string(buffer, size, length, record->map, 128);
	length = failed_check_append(buffer, size, length, ",\"game\":");
	length = failed_check_append_string(buffer, size, length, record->game, 32);
	length = failed_check_append(buffer, size, length, ",\"role\":");
	length = failed_check_append_string(buffer, size, length, record->role, 32);
	snprintf(number, sizeof(number), ",\"tick\":%ld,\"calls\":[", record->tick);
	length = failed_check_append(buffer, size, length, number);

	for (index = 0; index < record->call_count && index < FAILED_CHECK_MAXIMUM_CALLS; index++)
	{
		snprintf(number, sizeof(number), "%s\"%08lx\"", index ? "," : "", record->calls[index]);
		length = failed_check_append(buffer, size, length, number);
	}

	length = failed_check_append(buffer, size, length, "]}\n");
	return length;
}

#endif /* __FAILED_CHECK_JOURNAL_H */
