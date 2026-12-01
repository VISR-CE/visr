/*
LIBC_ALLOCATOR.H

Include after cseries.h in a file that uses the C library's allocator instead of the game's tracked one
(the map-share hashing thread allocates what the game's thread frees; the game's heap has no lock). It
removes every name cseries.h maps to the game's allocator, so allocation and free stay in one family.
tools/test_allocator_class.py fails a file that removes some of the names but not all of them.
*/

#ifndef __LIBC_ALLOCATOR_H
#define __LIBC_ALLOCATOR_H

#undef malloc
#undef free
#undef realloc
#undef calloc
#undef strdup
#undef _strdup
#undef strndup

#endif
