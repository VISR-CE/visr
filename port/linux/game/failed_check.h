/*
FAILED_CHECK.H

The journal of failed checks (failed_check.c).
*/

#ifndef __FAILED_CHECK_H
#define __FAILED_CHECK_H

/* Note a failed check (an assertion with its expression and its text, which is the expression again or a message; a
halt with no expression) in the journal file of the data folder, with what the game was doing
and the calling frames' addresses (stack_walk_addresses).
Called before the game stops for it, so the record is in the file when the process ends. Returns whether the game
stops at this check: always, today (failed_check_policy.h). */
boolean failed_check(char const *file, long line, char const *expression, char const *check);

#endif /* __FAILED_CHECK_H */
