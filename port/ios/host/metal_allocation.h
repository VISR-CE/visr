/* What the Metal backend does when the device has no memory for a buffer it asks for (gpu_metal.m): plain C, so a
probe can run it with an allocator that fails on demand (port/ios/tests/metal_allocation_probe.c).

The class: a `newBufferWithLength:` whose nil result was used as a buffer. A message to nil does nothing, but its
`contents` is NULL and its `length` 0, so a copy into it wrote through address 0 and a chunk made of it could never
hold anything. Every such request goes through metal_allocate_patiently, and its caller decides what a nil that
survives the wait means. None of this runs while allocations succeed: the first call is the request itself. */
#ifndef METAL_ALLOCATION_H
#define METAL_ALLOCATION_H

/* makes length bytes, or returns NULL */
typedef void *(*metal_allocate_function)(void *context, unsigned long length);
/* gives the system a chance to free memory: waits for the GPU to finish what is committed, whose buffers it then
lets go of */
typedef void (*metal_allocation_wait_function)(void *context);

/* the tries after the first, each behind a wait */
#define METAL_ALLOCATION_RETRIES 1

/* length bytes from make: at once when it has them (no wait is made), else again after each wait, METAL_ALLOCATION_RETRIES
times at most; NULL when every try failed. *waits, if given, counts the waits made */
static inline void *metal_allocate_patiently(metal_allocate_function make, metal_allocation_wait_function wait,
	void *context, unsigned long length, unsigned *waits)
{
	void *made = make(context, length);
	unsigned retry;

	if (waits)
		*waits = 0;
	for (retry = 0; !made && retry < METAL_ALLOCATION_RETRIES; retry++)
	{
		if (wait)
			wait(context);
		if (waits)
			++*waits;
		made = make(context, length);
	}
	return made;
}

/* a write into a buffer (gpu_metal_buffer_write) */
enum metal_write_plan
{
	/* nothing queued or running reads the range: the bytes go into the buffer as it is */
	METAL_WRITE_IN_PLACE,
	/* a queued or running command buffer reads it: the buffer gets new storage with the old contents and the write */
	METAL_WRITE_RENAMED,
	/* as RENAMED, but there is no memory for the new storage: the commands that read the buffer run first (the open
	command buffer is committed if it is one of them, and the GPU is waited for), then the bytes go in place. Slow,
	and right: what was queued drew with the old bytes */
	METAL_WRITE_AFTER_WAIT,
};

/* unused_range: the caller says no queued draw reads the range (GPU_WRITE_UNUSED); busy: a command buffer recorded
or running uses the buffer; storage: whether new storage could be made (asked for only when the first two say a rename
is needed, so pass the result of that request, or 0 before making it to learn whether to make it) */
static inline enum metal_write_plan metal_write_plan(int unused_range, int busy, int storage)
{
	if (unused_range || !busy)
		return METAL_WRITE_IN_PLACE;
	return storage ? METAL_WRITE_RENAMED : METAL_WRITE_AFTER_WAIT;
}

/* a transient chunk's length for a request of size bytes: never smaller than the set's chunk size */
static inline unsigned long metal_chunk_length(unsigned long size, unsigned long chunk_size)
{
	return size > chunk_size ? size : chunk_size;
}

#endif
