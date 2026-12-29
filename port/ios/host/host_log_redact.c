/* takes the private parts out of the log before SEND LOG uploads it. The file on the device keeps them: they
   are the player's own, and a problem with one friend's device is found by its name. What no pattern can
   recognize (a device's name, a join code) is marked where it is logged, with HOST_LOG_PRIVATE. */
#include "host_log_redact.h"

#include "host.h"

#include <ctype.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

/* a mark whose end is not on its line: how far to look for it (a name can hold a line break) */
#define MARK_SEARCH_BYTES 256
/* the shortest match, "::1", becomes "[address]": no text grows more than this */
#define GROWTH 4

typedef struct { const char *at, *start, *end; } cursor;   /* start and end bound the whole text */

static int is_word(char c) { return isalnum((unsigned char)c) || c == '_' || (c & 0x80); }

static int begins(cursor c, const char *prefix) {
    size_t length = strlen(prefix);
    return (size_t)(c.end - c.at) >= length && !memcmp(c.at, prefix, length);
}

static int at_word_start(cursor c) { return c.at == c.start || !is_word(c.at[-1]); }

static const char *line_end(cursor c) {
    const char *newline = memchr(c.at, '\n', (size_t)(c.end - c.at));
    return newline ? newline : c.end;
}

/* each of these returns the length of the private text at the cursor, or 0 */

static size_t marked(cursor c) {
    const char *stop = line_end(c), *close;
    if (!begins(c, HOST_LOG_PRIVATE_OPEN)) return 0;
    /* the last bracket on the line: the text itself may hold one */
    for (close = stop; close > c.at; close--)
        if (close[-1] == ']') return (size_t)(close - c.at);
    for (close = stop; close < c.end && close - stop < MARK_SEARCH_BYTES; close++)
        if (*close == ']') return (size_t)(close + 1 - c.at);
    return (size_t)(stop - c.at);
}

static size_t ipv4(cursor c) {
    const char *at = c.at;
    if (!at_word_start(c) || (c.at > c.start && c.at[-1] == '.')) return 0;
    for (int part = 0; part < 4; part++) {
        int value = 0, digits = 0;
        if (part && (at == c.end || *at++ != '.')) return 0;
        for (; at < c.end && isdigit((unsigned char)*at) && digits < 4; digits++) value = value * 10 + *at++ - '0';
        if (!digits || digits > 3 || value > 255) return 0;
    }
    if (at < c.end && (is_word(*at) || (*at == '.' && at + 1 < c.end && isdigit((unsigned char)at[1])))) return 0;
    /* this device itself, or any address: nobody's */
    if (begins(c, "127.") || begins(c, "0.0.0.0")) return 0;
    return (size_t)(at - c.at);
}

/* an IPv6 address (with an IPv4 tail or a zone), or a hardware address such as an audio device's */
/* the colon before the cursor ends a label ("peer:"), and is not part of an address or a time */
static int after_label(cursor c) {
    const char *at = c.at - 1;
    while (at > c.start && is_word(at[-1]))
        if (!isxdigit((unsigned char)*--at)) return 1;
    return 0;
}

static size_t colon_address(cursor c) {
    const char *at = c.at;
    int colons = 0, doubled = 0, digits = 0, pairs = 1, run = 0;
    if (!at_word_start(c) || (c.at > c.start && c.at[-1] == ':' && !after_label(c))) return 0;
    for (; at < c.end && (isxdigit((unsigned char)*at) || *at == ':' || (*at == '.' && colons)); at++) {
        if (*at == ':') {
            colons++;
            if (at > c.at && at[-1] == ':') doubled = 1;
            if (run != 2) pairs = 0;
            run = 0;
        } else {
            digits++;
            run++;
        }
    }
    if (at < c.end && is_word(*at)) return 0;
    while (at > c.at && (at[-1] == '.' || (at[-1] == ':' && !(at - c.at > 1 && at[-2] == ':')))) at--;
    if (!digits || !(doubled || colons >= 7 || (colons == 5 && pairs && run == 2))) return 0;
    if (at < c.end && *at == '%')
        for (at++; at < c.end && is_word(*at); at++) {}
    return (size_t)(at - c.at);
}

static size_t local_host_name(cursor c) {
    static const char suffix[] = ".local";
    const size_t length = sizeof suffix - 1;
    const char *at = c.at;
    if (!at_word_start(c) || (c.at > c.start && (c.at[-1] == '-' || c.at[-1] == '.'))) return 0;
    while (at < c.end && (is_word(*at) || *at == '-' || *at == '.')) at++;
    while (at > c.at && at[-1] == '.') at--;
    return (size_t)(at - c.at) > length && !strncasecmp(at - length, suffix, length) ? (size_t)(at - c.at) : 0;
}

static size_t join_link(cursor c) {
    const char *at = c.at + 5;
    if (!at_word_start(c) || (size_t)(c.end - c.at) < 5 || strncasecmp(c.at, "halo:", 5)) return 0;
    while (at < c.end && !isspace((unsigned char)*at) && !strchr("\"'<>)", *at)) at++;
    return at - c.at > 5 ? (size_t)(at - c.at) : 0;
}

/* a folder named after somebody: the length of its name, just after the folder that holds it */
/* the text at the cursor is inside single quotes: the nearest one before it on its line opens a quotation */
static int in_quotes(cursor c) {
    for (const char *at = c.at; at > c.start && at[-1] != '\n'; at--)
        if (at[-1] == '\'') {
            if (at - 1 == c.start || !is_word(at[-2])) return 1;
            if (!is_word(*at)) return 0;
        }
    return 0;
}

static size_t personal_folder(cursor c) {
    static const char *const holders[] = {"/Users/", "/Volumes/", "player_profiles/", "player_profiles\\"};
    for (size_t i = 0; i < sizeof holders / sizeof *holders; i++) {
        size_t length = strlen(holders[i]);
        if ((size_t)(c.at - c.start) >= length && !memcmp(c.at - length, holders[i], length)) {
            const char *at = c.at, *quote = NULL;
            /* an apostrophe is part of the name (Sam's Disk, James' Disk) unless the path is in quotes: then the
               last one that can close them ends it, which takes too much of the line rather than too little */
            for (; at < c.end && !strchr("/\\\"\n", *at); at++)
                if (*at == '\'' && (at + 1 == c.end || !is_word(at[1]))) quote = at;
            return (size_t)((quote && (at == c.end || *at == '\n') && in_quotes(c) ? quote : at) - c.at);
        }
    }
    return 0;
}

char *host_log_redact(const char *text, size_t length, size_t *out_length) {
    static const struct { size_t (*match)(cursor c); const char *instead; } rules[] = {
        {marked, "[private]"}, {personal_folder, "[name]"}, {join_link, "[link]"}, {colon_address, "[address]"},
        {ipv4, "[address]"}, {local_host_name, "[host]"},
    };
    char *out = malloc(length * GROWTH + 1), *to = out;
    cursor c = {text, text, text + length};
    if (!out) return NULL;
    while (c.at < c.end) {
        size_t matched = 0;
        for (size_t i = 0; i < sizeof rules / sizeof *rules && !matched; i++) {
            matched = rules[i].match(c);
            if (matched) to = stpcpy(to, rules[i].instead);
        }
        if (matched) c.at += matched;
        else *to++ = *c.at++;
    }
    *to = 0;
    *out_length = (size_t)(to - out);
    return out;
}

void host_log_plain_format(const char *format, char *plain, size_t size) {
    size_t length = 0, mark = strlen(HOST_LOG_PRIVATE);
    while (*format && length + 1 < size) {
        if (!strncmp(format, HOST_LOG_PRIVATE, mark)) {
            if (length + 2 >= size) break;
            plain[length++] = '%';
            plain[length++] = 's';
            format += mark;
        } else plain[length++] = *format++;
    }
    if (size) plain[length] = 0;
}
