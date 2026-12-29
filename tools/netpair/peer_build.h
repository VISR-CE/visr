/* What a peer library was built from: this tree, this tree without the fixes in build.py's RELEASED, or the tree of an
earlier version, which has neither those nor the ones before them. build.py names it, peer.c exports it, driver.c reads
it to know which failures to expect. */
#ifndef __NETPAIR_PEER_BUILD_H
#define __NETPAIR_PEER_BUILD_H

enum { BUILD_CURRENT, BUILD_RELEASED, BUILD_EARLIER };

#endif
