/* Exercise the production worker with deterministic fake drawables, never a display. */
#include "test_wait.h"
#import <Foundation/Foundation.h>
#import <QuartzCore/CAMetalLayer.h>
#import <Metal/Metal.h>
#include <os/lock.h>
#include <assert.h>
#include "gpu.h"
#define HALO_DUO_DUAL 1
#include "secondary_drawable_worker.h"

@interface ProbeLayer : NSObject
@property(nonatomic,strong) dispatch_semaphore_t entered, gate;
@property(nonatomic,strong) id<CAMetalDrawable> sample;
@end
@implementation ProbeLayer
- (id<CAMetalDrawable>)nextDrawable
{
    dispatch_semaphore_signal(self.entered);
    if (self.gate) assert(dispatch_semaphore_wait(self.gate, TEST_WAIT_SEMAPHORE_TIMEOUT) == 0);
    return self.sample;
}
@end

static ProbeLayer *layer(void)
{
    ProbeLayer *result = [ProbeLayer new];
    result.entered = dispatch_semaphore_create(0);
    result.sample = (id<CAMetalDrawable>)[NSObject new];
    return result;
}
static void entered(ProbeLayer *value)
{
    assert(dispatch_semaphore_wait(value.entered, TEST_WAIT_SEMAPHORE_TIMEOUT) == 0);
}
static id<CAMetalDrawable> ready(VISRSecondaryDrawables *state)
{
    os_unfair_lock_lock(&state->lock);
    id<CAMetalDrawable> value = state->ready;
    os_unfair_lock_unlock(&state->lock);
    return value;
}
static BOOL idle(VISRSecondaryDrawables *state)
{
    os_unfair_lock_lock(&state->lock);
    BOOL busy = state->busy;
    os_unfair_lock_unlock(&state->lock);
    return !busy;
}
static void finished(VISRSecondaryDrawables *state)
{
    if (!TEST_WAIT_UNTIL(idle(state))) assert(!"secondary drawable worker did not finish");
}
int main(void)
{
    @autoreleasepool {
        VISRSecondaryDrawables *state = nil;
        ProbeLayer *first = layer();
        secondary_drawable_request(&state, (id)first, 1);
        entered(first); finished(state);
        assert(ready(state) == first.sample);
        assert(secondary_drawable_take(&state, (id)first, 1) == first.sample);
        /* Consuming must start a replacement in this frame, without another poll. */
        entered(first); finished(state);
        assert(ready(state) == first.sample);
        secondary_drawable_request(&state, nil, 2);
        assert(!ready(state));

        first.gate = dispatch_semaphore_create(0);
        secondary_drawable_request(&state, (id)first, 3);
        entered(first);
        /* These calls return while nextDrawable is still blocked. */
        secondary_drawable_request(&state, nil, 4);
        ProbeLayer *second = layer();
        secondary_drawable_request(&state, (id)second, 5);
        dispatch_semaphore_signal(first.gate);
        finished(state);
        assert(!ready(state));
        secondary_drawable_request(&state, (id)second, 5);
        entered(second); finished(state);
        assert(ready(state) == second.sample);
        secondary_drawable_request(&state, nil, 6);
        /* Reusing the same layer with a new identity still invalidates ready. */
        secondary_drawable_request(&state, (id)second, 7);
        entered(second); finished(state);
        second.sample = (id<CAMetalDrawable>)[NSObject new];
        secondary_drawable_request(&state, (id)second, 8);
        entered(second); finished(state);
        assert(ready(state) == second.sample);
        secondary_drawable_request(&state, nil, 9);
    }
    puts("secondary drawable worker: passed");
    return 0;
}
