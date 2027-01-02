#ifndef HOST_LOG_PRIVATE_H
#define HOST_LOG_PRIVATE_H

/* for the host (host.h) and the guest (platform.h, errors.h): around a name, a join code, a link or a path to the
player's own file in a log line's format ("found " HOST_LOG_PRIVATE). The copy of the log that SEND LOG uploads leaves it
out (host_log_redact.c), and keeps the rest of the line. The control character tells the mark's end from a bracket in the
text; a mark without its end takes the rest of its line along. For a precision, put the conversion between the two halves:
HOST_LOG_PRIVATE_OPEN "%.64s" HOST_LOG_PRIVATE_CLOSE */
#define HOST_LOG_PRIVATE_OPEN "[private "
#define HOST_LOG_PRIVATE_CLOSE "\x1f]"
#define HOST_LOG_PRIVATE HOST_LOG_PRIVATE_OPEN "%s" HOST_LOG_PRIVATE_CLOSE

#endif
