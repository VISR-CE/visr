/* what the copy of the log SEND LOG uploads leaves out: names, codes, links, addresses and paths */
#ifndef HOST_LOG_REDACT_H
#define HOST_LOG_REDACT_H

#include <stddef.h>

/* the text without its private parts, malloc'd (the caller frees it) and *out_length bytes long, or NULL
   without memory. On every line, marked or not: IP and hardware addresses, host names (the app's own servers
   stay), web and halo: links, join codes and passwords after their label, email addresses, device names such as
   "Sam's iPhone", and the names in home folder, volume and player file paths. Text marked with HOST_LOG_PRIVATE
   (host.h) goes too: a mark is for what has no pattern, such as a player's name. */
char *host_log_redact(const char *text, size_t length, size_t *out_length);

#endif
