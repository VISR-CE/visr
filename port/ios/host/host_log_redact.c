/* takes the private parts out of the log before SEND LOG uploads it. The file on the device keeps them: they
   are the player's own, and a problem with one friend's device is found by its name. Every line goes through the
   patterns below, whoever logged it. What no pattern can recognize (a player's name, the system's own words) is
   also marked where it is logged, with HOST_LOG_PRIVATE. */
#include "host_log_redact.h"

#include "host.h"

#include <ctype.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

/* a mark whose end is not on its line: how far to look for it (a name can hold a line break) */
#define MARK_SEARCH_BYTES 256
/* how far back a path can reach to the folder that says its files are the player's own */
#define PATH_SEARCH_BYTES 1024
/* a folder or a password of one character becomes "[name]" or "[code]": no text grows more than this */
#define GROWTH 6
#define COUNT(list) (sizeof(list) / sizeof *(list))

typedef struct { const char *at, *start, *end; } cursor;   /* start and end bound the whole text */
typedef struct { const char *at; size_t length; } span;

static int is_alnum(char c) { return isalnum((unsigned char)c) && !(c & 0x80); }
static int is_digit(char c) { return c >= '0' && c <= '9'; }
static int is_hex(char c) { return !(c & 0x80) && isxdigit((unsigned char)c); }
static int is_word(char c) { return is_alnum(c) || c == '_' || (c & 0x80); }
static int is_host(char c) { return is_word(c) || c == '-' || c == '.'; }
static int is_mail(char c) { return is_host(c) || c == '+' || c == '%'; }

/* the character before the cursor, or a line break at the start */
static char before(cursor c) { return c.at == c.start ? '\n' : c.at[-1]; }

static int begins(cursor c, const char *prefix) {
    size_t length = strlen(prefix);
    return (size_t)(c.end - c.at) >= length && !memcmp(c.at, prefix, length);
}

/* the text straight before `at` is `word`, in any case */
static int follows(cursor c, const char *at, const char *word) {
    size_t length = strlen(word);
    return (size_t)(at - c.start) >= length && !strncasecmp(at - length, word, length);
}

static int is_one_of(span text, const char *const *words, size_t count) {
    for (size_t i = 0; i < count; i++)
        if (strlen(words[i]) == text.length && !strncasecmp(words[i], text.at, text.length)) return 1;
    return 0;
}

/* the name ends with one of these, each starting at a dot or being all of it */
static int in_domain(span name, const char *const *domains, size_t count) {
    for (size_t i = 0; i < count; i++) {
        size_t length = strlen(domains[i]);
        if (name.length < length || strncasecmp(name.at + name.length - length, domains[i], length)) continue;
        if (name.length == length || name.at[name.length - length - 1] == '.') return 1;
    }
    return 0;
}

/* the word that says what the value at the cursor is ("version 1.2", "password='x'"), and whether = or : joins them */
static span label(cursor c, int *joined) {
    const char *stop = c.at, *at;
    *joined = 0;
    while (stop > c.start && c.at - stop < 3 && strchr(" =:('\"", stop[-1])) {
        if (stop[-1] == '=' || stop[-1] == ':') *joined = 1;
        stop--;
    }
    for (at = stop; at > c.start && stop - at < 16 && isalpha((unsigned char)at[-1]) && !(at[-1] & 0x80); at--) {}
    return (span){at, stop == c.at ? 0 : (size_t)(stop - at)};
}

static const char *line_end(cursor c) {
    const char *newline = memchr(c.at, '\n', (size_t)(c.end - c.at));
    return newline ? newline : c.end;
}

/* nothing private starts at a space or at punctuation, which is much of a log, but a mark, an IPv6 address and a
   file's name */
static int can_start(cursor c) {
    return is_word(*c.at) || *c.at == '[' || *c.at == ':' || before(c) == '/' || before(c) == '\\';
}

/* each of these returns the length of the private text at the cursor, or 0 */

/* the end of a marked value whose first end mark is at the cursor: a name can hold the same bytes, and then a later one
   without a start of its own ends it */
static size_t mark_end(cursor c, const char *at) {
    const char *stop = line_end((cursor){at, c.start, c.end}), *end = at + strlen(HOST_LOG_PRIVATE_CLOSE);
    for (at = end; at < stop; at++) {
        cursor here = {at, c.start, c.end};
        if (begins(here, HOST_LOG_PRIVATE_OPEN)) break;
        if (begins(here, HOST_LOG_PRIVATE_CLOSE)) end = at + strlen(HOST_LOG_PRIVATE_CLOSE);
    }
    return (size_t)(end - c.at);
}

/* from the mark's start to its own end; the text itself may hold brackets, or another mark */
static size_t marked(cursor c) {
    const char *stop, *at;
    int depth = 0;
    if (!begins(c, HOST_LOG_PRIVATE_OPEN)) return 0;
    stop = line_end(c);
    for (at = c.at; at < stop; at++) {
        cursor here = {at, c.start, c.end};
        if (begins(here, HOST_LOG_PRIVATE_OPEN)) depth++;
        else if (begins(here, HOST_LOG_PRIVATE_CLOSE) && !--depth) return mark_end(c, at);
    }
    /* cut off, or from a build that did not write an end: the rest of the line, or up to an end on the next ones */
    for (; at < c.end && at - stop < MARK_SEARCH_BYTES; at++) {
        cursor here = {at, c.start, c.end};
        if (begins(here, HOST_LOG_PRIVATE_OPEN)) break;
        if (begins(here, HOST_LOG_PRIVATE_CLOSE)) return mark_end(c, at);
    }
    return (size_t)(stop - c.at);
}

static size_t ipv4(cursor c) {
    static const char *const versions[] = {"version", "ver", "release", "revision"};
    const char *at = c.at;
    int part[4], home, joined;
    if (!is_digit(*at) || is_digit(before(c)) || (before(c) == '.' && c.at - c.start > 1 && is_digit(c.at[-2]))) return 0;
    for (int i = 0; i < 4; i++) {
        int digits = 0;
        if (i && (at == c.end || *at++ != '.')) return 0;
        for (part[i] = 0; at < c.end && is_digit(*at) && digits < 4; digits++) part[i] = part[i] * 10 + *at++ - '0';
        if (!digits || digits > 3 || part[i] > 255) return 0;
    }
    /* this device itself, any address, or a group of them: nobody's */
    if (part[0] == 127 || part[0] == 0 || (part[0] >= 224 && part[0] < 240) || (part[0] == 255 && part[3] == 255)) return 0;
    /* a home network's own ranges, which no version number looks like (10.x can be one) */
    home = (part[0] == 192 && part[1] == 168) || (part[0] == 172 && part[1] >= 16 && part[1] < 32)
        || (part[0] == 169 && part[1] == 254) || (part[0] == 100 && part[1] >= 64 && part[1] < 128);
    if (home) return (size_t)(at - c.at);
    if (at + 1 < c.end && *at == '.' && is_digit(at[1])) return 0;   /* five numbers */
    if ((before(c) == 'v' || before(c) == 'V') && (c.at - c.start == 1 || !is_word(c.at[-2])) && part[0] != 10) return 0;
    if (!(at + 1 < c.end && *at == ':' && is_digit(at[1])) && is_one_of(label(c, &joined), versions, COUNT(versions))) return 0;
    return (size_t)(at - c.at);
}

/* the colon before the cursor ends a label ("peer:"), and is not part of an address or a time */
static int after_label(cursor c) {
    const char *at = c.at - 1;
    while (at > c.start && is_word(at[-1]))
        if (!is_hex(*--at)) return 1;
    return 0;
}

/* an IPv6 address (with an IPv4 tail or a zone), or a hardware address such as an audio device's */
static size_t colon_address(cursor c) {
    const char *at = c.at;
    int colons = 0, doubled = 0, digits = 0, decimal = 0, dots = 0, pairs = 1, run = 0;
    if ((!is_hex(*at) && *at != ':') || is_alnum(before(c)) || (before(c) == ':' && !after_label(c))) return 0;
    for (; at < c.end && (is_hex(*at) || *at == ':' || (*at == '.' && colons)); at++) {
        if (*at == ':') {
            colons++;
            if (at > c.at && at[-1] == ':') doubled = 1;
            if (run != 2) pairs = 0;
            run = 0;
        } else {
            if (*at == '.') dots++;
            else if (is_digit(*at)) decimal = 1;
            digits++;
            run++;
        }
    }
    /* a word that runs into it is part of it, unless this can be code ("std::add") or a time */
    if (at < c.end && is_alnum(*at)) {
        if (colons < 7 && !(doubled && colons >= 3 && decimal)) return 0;
        while (at < c.end && is_alnum(*at)) at++;
    }
    while (at > c.at && (at[-1] == '.' || (at[-1] == ':' && !(at - c.at > 1 && at[-2] == ':')))) at--;
    if (!digits || !(doubled || colons >= 7 || (colons == 6 && dots >= 3)
            || (colons == 5 && pairs && run == 2))) return 0;
    if (at < c.end && *at == '%')
        for (at++; at < c.end && is_word(*at); at++) {}
    return (size_t)(at - c.at);
}

/* a hardware address written with dashes: six pairs */
static size_t dash_address(cursor c) {
    const size_t length = 17;
    if (!is_hex(*c.at) || is_alnum(before(c)) || before(c) == '-' || (size_t)(c.end - c.at) < length) return 0;
    for (size_t i = 0; i < length; i++)
        if (i % 3 == 2 ? c.at[i] != '-' : !is_hex(c.at[i])) return 0;
    return c.at + length < c.end && is_alnum(c.at[length]) ? 0 : length;
}

/* the servers the app itself uses: which one answered is useful, and says nothing about the player */
static int is_public_server(span name) {
    static const char *const servers[] = {"visr.gg", "github.com", "raw.githubusercontent.com", "apple.com", "icloud.com",
        "halo.milenko.org", "master.opencommunityedition.com", "test.mosquitto.org", "broker.hivemq.com", "broker.emqx.io",
        "stun.l.google.com", "stun.cloudflare.com"};
    return in_domain(name, servers, COUNT(servers));
}

/* a dotted name in a place where only a host's stands: before a port, or after a word that says so */
static int in_host_place(cursor c, span name) {
    static const char *const labels[] = {"resolved", "host", "hostname", "server"};
    static const char *const files[] = {"c", "h", "m", "mm", "cc", "cpp", "hpp", "inc", "swift", "metal", "py", "js",
        "xml", "json", "toml", "txt", "log", "md", "map", "bin", "dat", "sav", "iso", "zip", "png", "jpg", "wav", "bik",
        "dylib", "framework"};
    const char *at = name.at + name.length, *port = at + 1, *last = at;
    int joined;
    while (last > name.at && isalpha((unsigned char)last[-1]) && !(last[-1] & 0x80)) last--;
    if (last == name.at || last[-1] != '.' || at - last < 2 || memchr(name.at, '_', name.length)) return 0;
    if (is_one_of((span){last, (size_t)(at - last)}, files, COUNT(files))) return 0;
    if (at < c.end && *at == ':') {
        while (port < c.end && is_digit(*port)) port++;
        if (port - at > 2 && port - at < 7 && (port == c.end || !is_word(*port))) return 1;
    }
    return is_one_of(label(c, &joined), labels, COUNT(labels));
}

static size_t host_name(cursor c) {
    static const char *const at_home[] = {"local", "lan", "home", "internal", "localdomain", "intranet", "corp",
        "fritz.box", "ts.net", "arpa"};
    static const char *const outside[] = {"com", "net", "org", "edu", "gov", "io", "gg", "uk", "ca", "de", "fr", "nl", "eu",
        "xyz", "com.au", "net.au"};
    const char *at = c.at;
    span name;
    if (!is_word(*at) || is_host(before(c))) return 0;
    while (at < c.end && is_host(*at)) at++;
    while (at > c.at && at[-1] == '.') at--;
    name = (span){c.at, (size_t)(at - c.at)};
    if (!memchr(name.at, '.', name.length) || *name.at == '_') return 0;   /* _halo._udp.local is a kind of service */
    if (in_domain(name, at_home, COUNT(at_home))) return name.length;
    if (is_public_server(name)) return 0;
    if (in_host_place(c, name)) return name.length;
    if (!in_domain(name, outside, COUNT(outside))) return 0;
    /* an identifier, written the other way around */
    return begins(c, "com.") || begins(c, "org.") || begins(c, "net.") ? 0 : name.length;
}

static size_t mail_address(cursor c) {
    static const char *const files[] = {"png", "jpg", "jpeg", "heic", "astc", "ktx", "map", "bin", "json", "toml"};
    const char *at = c.at, *domain, *last = NULL;
    if (!is_word(*at) || is_mail(before(c))) return 0;
    while (at < c.end && is_mail(*at)) at++;
    if (at == c.end || *at != '@') return 0;
    for (domain = ++at; at < c.end && is_host(*at); at++) {}
    while (at > domain && at[-1] == '.') at--;
    for (const char *dot = domain; dot < at; dot++)
        if (*dot == '.') last = dot + 1;
    if (!last || last == domain + 1 || at - last < 2) return 0;
    for (const char *letter = last; letter < at; letter++)
        if (is_digit(*letter) || *letter == '_') return 0;
    return is_one_of((span){last, (size_t)(at - last)}, files, COUNT(files)) ? 0 : (size_t)(at - c.at);
}

static int has(span text, const char *part) {
    size_t length = strlen(part);
    for (size_t i = 0; i + length <= text.length; i++)
        if (!strncasecmp(text.at + i, part, length)) return 1;
    return 0;
}

/* a web address the app uses for everybody: one of its servers, with nothing that says who asked or for what */
static int is_public_link(span rest) {
    size_t host = 0;
    span name, path;
    while (host < rest.length && rest.at[host] && !strchr("/?#:@ \n\"'<>)", rest.at[host])) host++;
    name = (span){rest.at, host};
    path = (span){rest.at + host, rest.length - host};
    if (memchr(rest.at, '@', rest.length) || memchr(rest.at, '?', rest.length) || memchr(rest.at, '#', rest.length)) return 0;
    if (!is_public_server(name) || has(path, "join")) return 0;
    /* these serve everybody's pages */
    if (has(name, "github")) return has(path, "/VISR-CE/") || has(path, "/ChupathingyCE/");
    return 1;
}

static size_t web_link(cursor c) {
    const char *at = c.at, *rest;
    if ((size_t)(c.end - at) > 5 && !strncasecmp(at, "halo:", 5)) rest = at + 5;
    else {
        if (is_alnum(before(c)) || !is_alnum(*at) || is_digit(*at)) return 0;
        while (at < c.end && at - c.at < 24 && (is_alnum(*at) || strchr("+-.", *at)) && *at) at++;
        rest = at + 3;
        if (c.end - at < 4 || memcmp(at, "://", 3) || (at - c.at == 4 && !strncasecmp(c.at, "file", 4))) return 0;
    }
    for (at = rest; at < c.end && *at && !isspace((unsigned char)*at) && !strchr("\"'<>)", *at); at++) {}
    while (at > rest && strchr(".,;:", at[-1])) at--;
    if (at == rest) return 0;
    if (rest[-1] == '/' && is_public_link((span){rest, (size_t)(at - rest)})) return 0;
    return (size_t)(at - c.at);
}

/* a join code (port/linux/src/p2p_code.h): eight characters without look-alikes, a dash in the middle or none */
static int is_join_code(span text) {
    int letters = 0, digits = 0, capitals = 0;
    if (text.length != 8 && !(text.length == 9 && text.at[4] == '-')) return 0;
    for (size_t i = 0; i < text.length; i++) {
        char c = text.at[i];
        if (i == 4 && text.length == 9) continue;
        if (!is_alnum(c) || strchr("01ILOilo", c)) return 0;
        if (is_digit(c)) digits++;
        else letters++;
        if (c >= 'A' && c <= 'Z') capitals++;
    }
    return letters && (capitals == letters || digits || (text.length == 9 && !capitals));
}

static int only_letters_of(span text, const char *letters) {
    for (size_t i = 0; i < text.length; i++)
        if (isalpha((unsigned char)text.at[i]) && !strchr(letters, text.at[i])) return 0;
    return 1;
}

/* the cursor is where a log line puts a join code: after a word that announces one, in a room's topic, or alone in
   brackets */
static int is_code_place(cursor c, size_t length) {
    static const char *const places[] = {"code", "invite", "join", "joining", "joined", "lobby", "room"};
    int joined;
    return is_one_of(label(c, &joined), places, COUNT(places)) || follows(c, c.at, "visr/") ||
        (before(c) == '[' && c.at + length < c.end && c.at[length] == ']');
}

/* a join code at the cursor, however it is written. Away from the places above, eight characters are one only when
   they cannot be a word (capitals and digits), a hash (ABCDEF) or a pixel format (A8R8G8B8). */
static size_t join_code(cursor c) {
    const char *at = c.at;
    int digits = 0, capitals = 1;
    span value;
    while (at < c.end && (is_word(*at) || *at == '-') && at - c.at < 10) at++;
    value = (span){c.at, (size_t)(at - c.at)};
    /* its halves with a space between them: ABCD 2345 */
    if (value.length == 4 && c.end - at > 4 && *at == ' ' && is_code_place(c, 9) &&
        (at + 5 == c.end || !(is_word(at[5]) || at[5] == '-'))) {
        char whole[8];
        int capital = 0;
        memcpy(whole, c.at, 4);
        memcpy(whole + 4, at + 1, 4);
        for (size_t i = 0; i < sizeof(whole); i++) {
            if (whole[i] >= 'a' && whole[i] <= 'z') return 0;
            if (is_digit(whole[i])) digits = 1;
            else capital = 1;
        }
        return capital && digits && is_join_code((span){whole, sizeof(whole)}) ? 9 : 0;
    }
    if (!is_join_code(value) || (at + 1 < c.end && *at == '.' && is_word(at[1]))) return 0;
    for (size_t i = 0; i < value.length; i++) {
        capitals &= !(value.at[i] >= 'a' && value.at[i] <= 'z');
        digits |= is_digit(value.at[i]);
    }
    if (is_code_place(c, value.length) || (value.length == 9 && capitals)) return value.length;
    return digits && (capitals || value.length == 9) && !only_letters_of(value, "ABCDEFabcdef") &&
        !only_letters_of(value, "ABGRX") ? value.length : 0;
}

static size_t code(cursor c) {
    static const char *const secrets[] = {"password", "passcode", "token", "secret", "bearer"};
    static const char *const states[] = {"0", "1", "yes", "no", "on", "off", "true", "false", "none", "null", "set", "unset"};
    const char *at = c.at;
    int joined, digits = 0, letters = 0;
    span name, value;
    if (!is_word(*at) || is_word(before(c)) || strchr("-.", before(c))) return 0;
    if (follows(c, at, "/join/") || follows(c, at, "?join=") || follows(c, at, "&join=")) {
        while (at < c.end && (is_word(*at) || *at == '-')) at++;
        return (size_t)(at - c.at);
    }
    if (join_code(c)) return join_code(c);
    if (!strchr(" =:'\"", before(c))) return 0;
    name = label(c, &joined);
    if (!is_one_of(name, secrets, COUNT(secrets))) return 0;
    for (at = c.at; at < c.end && !isspace((unsigned char)*at) && !strchr("\"',;)]", *at); at++) {
        if (is_digit(*at)) digits = 1;
        else letters = 1;
    }
    value = (span){c.at, (size_t)(at - c.at)};
    return (joined ? !is_one_of(value, states, COUNT(states)) : digits && letters) ? value.length : 0;
}

/* the text at the cursor is inside single quotes: the nearest one before it on its line opens a quotation */
static int in_quotes(cursor c) {
    for (const char *at = c.at; at > c.start && at[-1] != '\n'; at--)
        if (at[-1] == '\'') {
            if (at - 1 == c.start || !is_word(at[-2])) return 1;
            if (!is_word(*at)) return 0;
        }
    return 0;
}

/* a folder named after somebody: the length of its name, just after the folder that holds it */
static size_t personal_folder(cursor c) {
    static const char *const holders[] = {"/Users/", "\\Users\\", "/home/", "/Volumes/", "player_profiles/", "player_profiles\\"};
    if (before(c) != '/' && before(c) != '\\') return 0;
    for (size_t i = 0; i < COUNT(holders); i++)
        if (follows(c, c.at, holders[i])) {
            const char *at = c.at, *quote = NULL;
            /* a quote is part of the name (Sam's Disk, James' Disk) unless the path is in quotes: then the last one
               that can close them ends it, which takes too much of the line rather than too little */
            for (; at < c.end && !strchr("/\\\n", *at); at++) {
                int closes = at + 1 == c.end || !is_word(at[1]);
                if (*at == '"' && closes) break;
                if (*at == '\'' && closes) quote = at;
            }
            return (size_t)((quote && (at == c.end || *at == '\n') && in_quotes(c) ? quote : at) - c.at);
        }
    return 0;
}

/* the path at the cursor is below a folder where the player keeps files of their own */
static int among_own_files(cursor c) {
    static const char *const folders[] = {"Documents/", "Downloads/", "Desktop/", "Inbox/", "File Provider Storage/"};
    for (const char *at = c.at; at > c.start && at[-1] != '\n' && c.at - at < PATH_SEARCH_BYTES; at--) {
        if (at[-1] != '/') continue;
        for (size_t i = 0; i < COUNT(folders); i++)
            if (follows(c, at, folders[i])) return 1;
    }
    return 0;
}

/* a file or folder the player named, told from the app's own by what those never have: a space, an apostrophe or a
   letter outside ASCII. A file keeps its extension */
static size_t personal_file(cursor c) {
    const char *at = c.at;
    int own = 0;
    if (before(c) != '/' || !is_word(*at)) return 0;
    for (; at < c.end && !strchr("/\\\":,(\n", *at); at++) {
        if (*at == '.') {
            const char *extension = at + 1;
            while (extension < c.end && is_alnum(*extension)) extension++;
            if (extension - at > 1 && extension - at < 7 && isalpha((unsigned char)at[1])
                && (extension == c.end || !is_host(*extension) || (*extension == '.' && !(extension + 1 < c.end && is_word(extension[1])))))
                return own && among_own_files(c) ? (size_t)(at - c.at) : 0;
        }
        if (*at == ' ' || *at == '\'' || (*at & 0x80)) own = 1;
    }
    return own && at < c.end && *at == '/' && at[-1] != ' ' && among_own_files(c) ? (size_t)(at - c.at) : 0;
}

/* the length of the kind of device at the cursor, or 0 */
static size_t device_kind(cursor c) {
    static const char *const kinds[] = {"iPad", "iPhone", "iPod", "iMac", "MacBook", "Mac", "Apple TV", "Vision Pro",
        "Apple Watch", "AirPods", "HomePod"};
    for (size_t i = 0; i < COUNT(kinds); i++) {
        size_t length = strlen(kinds[i]);
        if ((size_t)(c.end - c.at) >= length && !strncasecmp(c.at, kinds[i], length)
            && (c.at + length == c.end || !is_word(c.at[length]))) return length;
    }
    return 0;
}

/* the owner in a word like "Sam's" or "James'", with either apostrophe; its length is 0 without one */
static span owner(span word) {
    static const char *const ends[] = {"'s", "\xe2\x80\x99s", "s'", "s\xe2\x80\x99"};
    for (size_t i = 0; i < COUNT(ends); i++) {
        size_t length = strlen(ends[i]);
        if (word.length > length && !strncasecmp(word.at + word.length - length, ends[i], length))
            return (span){word.at, word.length - length};
    }
    return (span){word.at, 0};
}

/* the name a device gets from its owner: "Sam's iPad", "The Smiths' old Apple TV", "Sams-iPad" */
static size_t device_name(cursor c) {
    static const char *const nobody[] = {"player", "device", "host", "user", "friend", "Apple", "VISR", "game", "other", "it",
        "that", "thi", "this", "let", "today", "machine"};
    cursor next = c;
    if (!is_word(*c.at) || is_word(before(c)) || before(c) == '-') return 0;
    for (int words = 0; words < 4; words++) {
        span word = {next.at, 0}, who;
        size_t kind;
        while (next.at < c.end && (is_word(*next.at) || *next.at == '\'')) next.at++;
        word.length = (size_t)(next.at - word.at);
        if (!word.length || next.at == c.end) return 0;
        if (!words && *next.at == '-' && isupper((unsigned char)*word.at) && next.at[-1] == 's' && next.at + 1 < c.end) {
            next.at++;
            kind = device_kind(next);
            return kind && (*next.at == 'i' || isupper((unsigned char)*next.at)) ? (size_t)(next.at - c.at) + kind : 0;
        }
        if (*next.at != ' ' || ++next.at == c.end) return 0;
        who = owner(word);
        if (who.length) {
            if (is_one_of(who, nobody, COUNT(nobody))) return 0;
            kind = device_kind(next);
            if (!kind) {
                while (next.at < c.end && is_word(*next.at)) next.at++;
                if (next.at == c.end || *next.at != ' ' || ++next.at == c.end) return 0;
                kind = device_kind(next);
            }
            return kind ? (size_t)(next.at - c.at) + kind : 0;
        }
        if (!isupper((unsigned char)*word.at) && !(*word.at & 0x80)) return 0;
    }
    return 0;
}

char *host_log_redact(const char *text, size_t length, size_t *out_length) {
    static const struct { size_t (*match)(cursor c); const char *instead; } rules[] = {
        {marked, "[private]"}, {personal_folder, "[name]"}, {personal_file, "[name]"}, {mail_address, "[email]"},
        {web_link, "[link]"}, {code, "[code]"}, {dash_address, "[address]"}, {colon_address, "[address]"},
        {ipv4, "[address]"}, {host_name, "[host]"}, {device_name, "[device]"},
    };
    char *out = malloc(length * GROWTH + 1), *to = out;
    cursor c = {text, text, text + length};
    if (!out) return NULL;
    while (c.at < c.end) {
        size_t matched = 0, first = can_start(c) ? 0 : COUNT(rules);
        for (size_t i = first; i < COUNT(rules) && !matched; i++) {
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
