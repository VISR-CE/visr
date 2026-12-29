/* what the copy of the log SEND LOG uploads leaves out: names, join codes, links and addresses */
#ifndef HOST_LOG_REDACT_H
#define HOST_LOG_REDACT_H

#include <stddef.h>

/* the text without its private parts, malloc'd (the caller frees it) and *out_length bytes long, or NULL
   without memory. Text marked with HOST_LOG_PRIVATE (host.h) goes, and so do IP and hardware addresses, .local
   host names, halo: links and the names in home folder, volume and player profile paths. */
char *host_log_redact(const char *text, size_t length, size_t *out_length);

#endif
