"""The app leaves once: a quit's fallback that comes due inside the exit's own waits does not start the exit again."""
from pathlib import Path
import subprocess
import sys

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parents[1]
HOST = "port/ios/host/host_main.m"

PROBE = r'''
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include "port/ios/host/host_save_writer.h"
#undef TARGET_OS_TV
#define TARGET_OS_TV 0
#define HALO_NATIVE_MAC 1
#define HOST_LOG_INFO 0
#define SDL_EVENT_QUIT 1
typedef struct { int type; } SDL_Event;
static int SDL_PushEvent(SDL_Event *event) { return event->type == SDL_EVENT_QUIT; }
#define host_logf(...) ((void)0)
static int host_on_main_thread(void) { return 1; }
static int host_game_thread_enabled(void) { return 1; }
static void host_main_async(void (^block)(void)) { (void)block; }
static void host_turn_warp_leaving(void) {}
static void host_spatial_rumble_hold(int held) { (void)held; }
int host_save_writer_wait(double seconds) { (void)seconds; return 1; }
static void host_shader_upload_suspend(void) {}
static void host_perf_reports_finish(int failed) { (void)failed; }
/* fake: the main queue, holding the fallback until the test runs it */
static void (^fallback)(void);
static void later(dispatch_time_t when, dispatch_queue_t queue, void (^block)(void)) { (void)when; (void)queue; fallback = [block copy]; }
#define dispatch_after later
/* fake: the wait for the last upload turns the main run loop, which runs the fallback that has come due */
static int uploads;
static void host_cloud_saves_leaving(double seconds) {
    (void)seconds;
    if (++uploads == 1 && fallback) fallback();
}
static void leave(int code) { printf("uploads=%d code=%d\n", uploads, code); fflush(stdout); _exit(0); }
#define exit leave
void host_exit(int code);
'''

MAIN = r'''
int main(int count, char **arguments) {
    (void)arguments;
    @autoreleasepool {
        quit_request();
        assert(fallback);
        /* one argument: the game never takes the quit, and the fallback alone ends the app */
        if (count > 1) fallback(); else host_exit(7);
    }
    return 1;
}
'''


@pytest.mark.skipif(sys.platform != "darwin" or not cc.available(apple=True), reason="Foundation probe requires macOS")
def test_a_quit_fallback_does_not_reenter_the_exit(tmp_path):
    text = probe_source.text(ROOT / HOST)
    parts = [PROBE]
    if probe_source.defined_in(text, "exit_once"):
        parts += ["static atomic_int exit_begun;", probe_source.function_in(text, "exit_once")]
    parts += [probe_source.function_in(text, name) for name in ("host_exit", "quit_request")]
    program = tmp_path / "quit.m"
    program.write_text("\n".join([*parts, MAIN]))
    binary = tmp_path / "quit"
    cc.build([program], output=binary, flags=["-fobjc-arc", "-fblocks", f"-I{ROOT}", "-framework", "Foundation"], apple=True)

    def run(*arguments):
        return subprocess.run([str(binary), *arguments], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)

    taken = run()
    assert taken.stdout == "uploads=1 code=7\n", taken.stderr
    # still the way out when nothing takes the quit
    ignored = run("ignored")
    assert ignored.stdout == "uploads=1 code=0\n", ignored.stderr
