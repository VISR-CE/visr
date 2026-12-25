/* metal_allocation.h: what the Metal backend does when the device has no memory for a buffer. The allocator here
fails on demand; the class is a nil buffer used as one (a copy through its NULL contents, a chunk of no length). */
#include "metal_allocation.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

struct allocator
{
	/* the next `failures` requests return NULL; a wait frees memory when `wait_frees` is set */
	unsigned failures, wait_frees;
	unsigned requests, waits;
	unsigned long last_length;
	/* what happened, in order: 'a' a request, 'w' a wait */
	char order[16];
	unsigned char storage[64];
};

static void note(struct allocator *allocator, char what)
{
	size_t length = strlen(allocator->order);

	assert(length + 1 < sizeof(allocator->order));
	allocator->order[length] = what;
}

static void *allocate(void *context, unsigned long length)
{
	struct allocator *allocator = context;

	note(allocator, 'a');
	allocator->requests++;
	allocator->last_length = length;
	if (allocator->failures)
	{
		allocator->failures--;
		return NULL;
	}
	return allocator->storage;
}

static void wait_for_memory(void *context)
{
	struct allocator *allocator = context;

	note(allocator, 'w');
	allocator->waits++;
	if (allocator->wait_frees)
		allocator->failures = 0;
}

/* a buffer written while a queued command buffer reads it, as gpu_metal_buffer_write does it: returns where the bytes
went. NULL would be the bug (the copy through a nil buffer's contents) */
static unsigned char *write_while_busy(struct allocator *allocator, unsigned char *current, int *waited_for_gpu)
{
	unsigned char *renamed = metal_allocate_patiently(allocate, wait_for_memory, allocator, 64, NULL);

	*waited_for_gpu = 0;
	if (metal_write_plan(0, 1, renamed != NULL) == METAL_WRITE_RENAMED)
		return renamed;
	*waited_for_gpu = 1;
	return current;
}

int main(void)
{
	struct allocator allocator;
	unsigned waits = 99;
	unsigned char current[64];
	int waited_for_gpu;

	/* memory lasts: one request, no wait, nothing else runs */
	memset(&allocator, 0, sizeof(allocator));
	assert(metal_allocate_patiently(allocate, wait_for_memory, &allocator, 4096, &waits) == allocator.storage);
	assert(!strcmp(allocator.order, "a") && waits == 0 && allocator.last_length == 4096);
	/* (the count is optional, and so is the wait) */
	memset(&allocator, 0, sizeof(allocator));
	assert(metal_allocate_patiently(allocate, NULL, &allocator, 1, NULL) == allocator.storage);

	/* one failure, and the wait frees memory: asked again after the wait, and made */
	memset(&allocator, 0, sizeof(allocator));
	allocator.failures = 5;
	allocator.wait_frees = 1;
	assert(metal_allocate_patiently(allocate, wait_for_memory, &allocator, 4096, &waits) == allocator.storage);
	assert(!strcmp(allocator.order, "awa") && waits == 1);

	/* none even then: NULL after a bounded number of tries, each retry behind its wait */
	memset(&allocator, 0, sizeof(allocator));
	allocator.failures = 100;
	assert(!metal_allocate_patiently(allocate, wait_for_memory, &allocator, 4096, &waits));
	assert(allocator.requests == 1 + METAL_ALLOCATION_RETRIES && allocator.waits == METAL_ALLOCATION_RETRIES);
	assert(waits == METAL_ALLOCATION_RETRIES && allocator.order[0] == 'a' && allocator.order[1] == 'w');
	/* (without a wait function the retries are still bounded) */
	memset(&allocator, 0, sizeof(allocator));
	allocator.failures = 100;
	assert(!metal_allocate_patiently(allocate, NULL, &allocator, 4096, &waits));
	assert(allocator.requests == 1 + METAL_ALLOCATION_RETRIES && waits == METAL_ALLOCATION_RETRIES);

	/* the write plan: in place when nothing reads the range or the buffer, whatever memory there is */
	assert(metal_write_plan(1, 1, 0) == METAL_WRITE_IN_PLACE && metal_write_plan(1, 0, 1) == METAL_WRITE_IN_PLACE);
	assert(metal_write_plan(0, 0, 0) == METAL_WRITE_IN_PLACE && metal_write_plan(0, 0, 1) == METAL_WRITE_IN_PLACE);
	assert(metal_write_plan(0, 1, 1) == METAL_WRITE_RENAMED);
	assert(metal_write_plan(0, 1, 0) == METAL_WRITE_AFTER_WAIT);

	/* a busy buffer's write: into new storage while there is memory */
	memset(&allocator, 0, sizeof(allocator));
	assert(write_while_busy(&allocator, current, &waited_for_gpu) == allocator.storage && !waited_for_gpu);
	/* and with none, into the buffer it has once the GPU is done with it: never through NULL */
	memset(&allocator, 0, sizeof(allocator));
	allocator.failures = 100;
	assert(write_while_busy(&allocator, current, &waited_for_gpu) == current && waited_for_gpu);

	/* a chunk is never smaller than its set's size, and holds a larger request whole */
	assert(metal_chunk_length(100, 4096) == 4096 && metal_chunk_length(4096, 4096) == 4096);
	assert(metal_chunk_length(5000, 4096) == 5000 && metal_chunk_length(0, 4096) == 4096);
	printf("PASS: a failed Metal allocation is retried after a wait and never used as a buffer\n");
	return 0;
}
