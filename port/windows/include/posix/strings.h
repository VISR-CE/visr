/* POSIX <strings.h>: the case-insensitive comparisons, which the Windows C
runtime declares in <string.h> under its own names. */

#ifndef __HALO_WINDOWS_STRINGS_H
#define __HALO_WINDOWS_STRINGS_H

#include <string.h>

#define strcasecmp _stricmp
#define strncasecmp _strnicmp

#endif
