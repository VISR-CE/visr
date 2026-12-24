/* POSIX <sys/resource.h>: setpriority, to the extent of the platform layer's
background threads (port/windows/src/win32_posix.c). */

#ifndef __HALO_WINDOWS_SYS_RESOURCE_H
#define __HALO_WINDOWS_SYS_RESOURCE_H

#define PRIO_PROCESS 0

/* the calling thread only, as on Linux with PRIO_PROCESS and zero: who must
be zero, and any priority above zero is one step below normal */
int setpriority(int which, int who, int priority);

#endif
