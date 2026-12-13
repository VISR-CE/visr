/*
METAL_COMPILE_CALLS.H

The only places the app asks Metal's compiler for anything: a library from source, a precompiled library loaded
from a file, a function specialized with constants, a render pipeline, a compute pipeline. Each call names its
requester (a static string) and is entered in the compile ledger (metal_compile_ledger.h) with the phase the game
was in, so the count of requests made during play is complete by construction. tools/test_metal_compile_calls.py
fails on a library load (from source, a file, data or the default library), a specialization, a pipeline or a
binary archive call anywhere else in port/ios unless it is listed there with a reason.

Getting a function out of a library by name alone ([library newFunctionWithName:]) compiles nothing and is
called directly.
*/
#ifndef METAL_COMPILE_CALLS_H
#define METAL_COMPILE_CALLS_H

#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>

#include "metal_compile_ledger.h"

/* enters one request in the ledger and logs it if it was made in a menu or in play (gpu_metal.m) */
void metal_compile_note(int kind, const char *requester, CFTimeInterval started);
/* A worker the launch started, which no frame waits for, says so around its requests (nonzero, then zero when it
is done): they are entered as the launch's even when they end after the first frame. Only presenter_prepare.h's
launch build does. */
void metal_compile_launch_work(int launch);
/* gpu_metal.m: 1 while shaders and pipelines compile off the game thread (display.async_shaders), when the
presenters (presenter_prepare.h) build theirs on a worker too */
int gpu_metal_async_compiles(void);

static inline id<MTLLibrary> metal_compile_library(id<MTLDevice> device, NSString *source, MTLCompileOptions *options,
	const char *requester, NSError **error)
{
	CFTimeInterval started = CACurrentMediaTime();
	id<MTLLibrary> library = [device newLibraryWithSource:source options:options error:error];

	metal_compile_note(METAL_LEDGER_LIBRARY, requester, started);
	return library;
}

/* A precompiled library (a .metallib in the app): nothing is compiled, but the first load reads the file and hands
it to the driver, which costs time wherever it happens */
static inline id<MTLLibrary> metal_compile_library_file(id<MTLDevice> device, NSURL *url, const char *requester,
	NSError **error)
{
	CFTimeInterval started = CACurrentMediaTime();
	id<MTLLibrary> library = [device newLibraryWithURL:url error:error];

	metal_compile_note(METAL_LEDGER_LIBRARY, requester, started);
	return library;
}

static inline id<MTLFunction> metal_compile_function(id<MTLLibrary> library, NSString *name,
	MTLFunctionConstantValues *values, const char *requester, NSError **error)
{
	CFTimeInterval started = CACurrentMediaTime();
	id<MTLFunction> function = [library newFunctionWithName:name constantValues:values error:error];

	metal_compile_note(METAL_LEDGER_FUNCTION, requester, started);
	return function;
}

static inline id<MTLRenderPipelineState> metal_compile_render_pipeline(id<MTLDevice> device,
	MTLRenderPipelineDescriptor *descriptor, MTLPipelineOption options, MTLRenderPipelineReflection **reflection,
	const char *requester, NSError **error)
{
	CFTimeInterval started = CACurrentMediaTime();
	id<MTLRenderPipelineState> pipeline = [device newRenderPipelineStateWithDescriptor:descriptor options:options
		reflection:reflection error:error];

	metal_compile_note(METAL_LEDGER_RENDER_PIPELINE, requester, started);
	return pipeline;
}

/* A pipeline the descriptor's binary archives hold, or nil: Metal compiles nothing on a miss, so only a hit is
entered (a device with an empty archive compiles it, in the call that follows the miss there). */
static inline id<MTLRenderPipelineState> metal_compile_render_pipeline_archived(id<MTLDevice> device,
	MTLRenderPipelineDescriptor *descriptor, const char *requester)
{
	CFTimeInterval started = CACurrentMediaTime();
	id<MTLRenderPipelineState> pipeline = [device newRenderPipelineStateWithDescriptor:descriptor
		options:MTLPipelineOptionFailOnBinaryArchiveMiss reflection:nil error:nil];

	if (pipeline)
		metal_compile_note(METAL_LEDGER_RENDER_PIPELINE, requester, started);
	return pipeline;
}

static inline id<MTLComputePipelineState> metal_compile_compute_pipeline(id<MTLDevice> device, id<MTLFunction> function,
	const char *requester, NSError **error)
{
	CFTimeInterval started = CACurrentMediaTime();
	id<MTLComputePipelineState> pipeline = function ? [device newComputePipelineStateWithFunction:function error:error] : nil;

	metal_compile_note(METAL_LEDGER_COMPUTE_PIPELINE, requester, started);
	return pipeline;
}

#endif
