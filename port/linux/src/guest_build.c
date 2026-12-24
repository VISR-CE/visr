/*
GUEST_BUILD.C

How this build treats what the game leaves unwritten, said at startup. A build whose stack locals are cleared
(configure.py --guest-auto-init) can play a scene out differently from one whose locals hold what the stack held, so
a log or a benchmark report names the mode it was made with.

The iOS host reads the same line out of the guest's image (tools/ios_embed_guest.py) for its own log and the
benchmark report, so the two cannot disagree. The line is therefore one constant, words and all.
*/

#include "platform.h"

#if defined(HALO_AUTO_INIT_ZERO)
#define GUEST_BUILD_AUTO_INIT "zero"
#elif defined(HALO_AUTO_INIT_PATTERN)
#define GUEST_BUILD_AUTO_INIT "pattern"
#else
#define GUEST_BUILD_AUTO_INIT "off"
#endif

#ifdef HALO_GUEST_LAYOUT_PAD
#define GUEST_BUILD_LAYOUT_PAD "on"
#else
#define GUEST_BUILD_LAYOUT_PAD "off"
#endif

const char *guest_build_description(void)
{
	return "halo-guest-build auto-init=" GUEST_BUILD_AUTO_INIT " layout-pad=" GUEST_BUILD_LAYOUT_PAD;
}

void guest_build_log(void)
{
	platform_log("%s", guest_build_description());
}
