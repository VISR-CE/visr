#ifndef HOST_DEVELOPMENT_ENV_H
#define HOST_DEVELOPMENT_ENV_H
#include <stddef.h>
#include <stdlib.h>
/* An environment variable that is a debugging or measurement aid: read in development builds, absent from release
builds, so nothing outside the app can change how a shipped one behaves. Read every such switch through this. Plain
getenv is for the names a release build may read, which tools/test_release_environment.py lists with their reasons. */
static inline const char *host_development_getenv(const char *name) {
#ifdef HALO_DEVELOPMENT_HOOKS
    return getenv(name);
#else
    (void)name;
    return NULL;
#endif
}
#endif
