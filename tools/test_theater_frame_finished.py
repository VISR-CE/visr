"""A frame taken from the Compositor is always finished in a way the Compositor allows.

Bug class: a frame taken and then given up. The Compositor has three frames. Asking for one that was never ended aborts
the app, and so does ending one with a drawable that was never presented. The theater gave frames up in both ways: the
space pausing under an open frame left it unended (the abort after coming back from the background), and a game frame
that drew nothing, a hold and an exit ended theirs unpresented. The probe is the Compositor's rules (read from the
framework's own checks), and runs each way out of an open frame against them.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import cc, source  # noqa: E402

THEATER = ROOT / 'port/ios/host/host_theater.m'
FUNCTIONS = ('drawable_present_blank', 'frame_finish', 'host_theater_frame_end', 'host_theater_frame_end_if_owner',
             'host_theater_frame_end_for_hold', 'host_theater_frame_end_empty', 'host_theater_frame_ready')
PRELUDE = r'''
#import <Metal/Metal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
enum { cp_layer_renderer_state_paused = 1, cp_layer_renderer_state_running, cp_layer_renderer_state_invalidated };
enum { cp_drawable_state_available, cp_drawable_state_rendering, cp_drawable_state_presenting };
struct drawable { int state; };
struct frame { int submitted; struct drawable drawables[2]; };
struct renderer { int state; unsigned next; struct frame ring[3]; };
typedef struct drawable *cp_drawable_t;
typedef struct frame *cp_frame_t;
typedef struct renderer *cp_layer_renderer_t;
static int presents;
static void client_bug(const char *what) { fprintf(stderr, "Compositor abort: %s\n", what); exit(3); }
static int cp_layer_renderer_get_state(cp_layer_renderer_t layer) { return layer->state; }
static id<MTLDevice> cp_layer_renderer_get_device(cp_layer_renderer_t layer) { return nil; }
static int cp_drawable_get_state(cp_drawable_t drawable) { return drawable->state; }
static size_t cp_drawable_get_texture_count(cp_drawable_t drawable) { return 0; }
static id<MTLTexture> cp_drawable_get_color_texture(cp_drawable_t drawable, size_t index) { return nil; }
static id<MTLTexture> cp_drawable_get_depth_texture(cp_drawable_t drawable, size_t index) { return nil; }
static void cp_drawable_encode_present(cp_drawable_t drawable, id<MTLCommandBuffer> commands)
{
	if (drawable->state != cp_drawable_state_rendering)
		client_bug("a drawable was presented twice");
	drawable->state = cp_drawable_state_presenting;
	presents++;
}
static void cp_frame_end_submission(cp_frame_t frame)
{
	if (!frame->submitted)
		client_bug("an end without a start");
	for (int index = 0; index < 2; index++)
		if (frame->drawables[index].state != cp_drawable_state_presenting)
			client_bug("ended before its drawable was presented");
	frame->submitted = 0;
}
#define HOST_LOG_ERROR 0
#define HOST_LOG_INFO 0
#define HOST_MAIN_WAIT_OPEN_FRAME 0
static void host_logf(int level, const char *format, ...) {}
static void host_main_wait_allow_in(int zone) {}
static unsigned long host_main_forbidden_waits_in(int zone) { return 0; }
static int game_thread;
static int host_game_thread_enabled(void) { return game_thread; }
static int on_loop_thread(void) { return 1; }
static struct renderer space;
static cp_layer_renderer_t layer_renderer = &space;
static int host_theater_active(void) { return layer_renderer != NULL; }
static cp_frame_t open_frame;
static size_t open_count;
static cp_drawable_t open_drawables[4];
'''
MAIN = r'''
static void take(void)
{
	struct frame *frame = &space.ring[space.next++ % 3];
	if (frame->submitted)
		client_bug("more than 3 frames in flight");
	frame->submitted = 1;
	open_frame = frame;
	open_count = 2;
	for (int index = 0; index < 2; index++)
	{
		frame->drawables[index].state = cp_drawable_state_rendering;
		open_drawables[index] = &frame->drawables[index];
	}
}
int main(int count, char **arguments)
{
	int way = atoi(arguments[1]);
	game_thread = atoi(arguments[2]);
	for (int round = 0; round < 7; round++)
	{
		space.state = cp_layer_renderer_state_running;
		take();
		presents = 0;
		switch (way)
		{
		case 0: space.state = cp_layer_renderer_state_paused; if (host_theater_frame_ready()) return 1; break;
		case 1: host_theater_frame_end(); break;                      /* the game drew nothing */
		case 2: host_theater_frame_end_if_owner(); break;             /* an exit */
		case 3: host_theater_frame_end_for_hold(); if (!game_thread) host_theater_frame_end(); break;
		case 4: host_theater_frame_end_empty(nil, 0); break;
		case 5: cp_drawable_encode_present(open_drawables[0], nil); host_theater_frame_end_empty(nil, 1); break;
		case 6: cp_drawable_encode_present(open_drawables[0], nil); host_theater_frame_end(); break;
		case 7:                                                       /* the space closed: nothing of it is touched */
			space.state = cp_layer_renderer_state_invalidated;
			if (host_theater_frame_ready() || presents) return 1;
			space = (struct renderer){ 0 };
			continue;
		}
		if (open_frame || open_count || presents != 2)
			return 1;
	}
	return 0;
}
'''


def _source(edit=None):
    text = ''.join(source.function(THEATER, name) for name in FUNCTIONS)
    if edit:
        assert edit[0] in text, edit[0]
        text = text.replace(*edit)
    return PRELUDE + text + MAIN


@pytest.fixture(scope='module')
def build(tmp_path_factory):
    def make(edit=None):
        folder = tmp_path_factory.mktemp('theater')
        path = folder / 'probe.m'
        path.write_text(_source(edit))
        cc.build([path], output=folder / 'probe', std='gnu11', relaxed=['unused-function', 'unused-parameter'],
                 options=['-fobjc-arc', '-framework', 'Metal', '-framework', 'Foundation'])
        return folder / 'probe'
    return make


def _run(probe, way, thread):
    return subprocess.run([str(probe), str(way), str(thread)], capture_output=True, text=True)


needs_apple = pytest.mark.skipif(not cc.available(apple=True), reason='An Objective-C compiler and Metal are required')


@needs_apple
def test_every_way_out_of_an_open_frame_is_one_the_compositor_allows(build):
    probe = build()
    for way in range(8):
        for thread in (0, 1):
            run = _run(probe, way, thread)
            assert run.returncode == 0, (way, thread, run.stderr)


@needs_apple
@pytest.mark.parametrize('edit, way, caught', [
    (('cp_frame_end_submission(open_frame);', ';'), 0, 'more than 3 frames'),
    (('drawable_present_blank(blank_queue, open_drawables[index]);', ';'), 1, 'ended before its drawable'),
])
def test_the_probe_notices_a_frame_left_unfinished(build, edit, way, caught):
    assert caught in _run(build(edit), way, 1).stderr


def test_one_place_gives_the_open_frame_up():
    text = THEATER.read_text()
    assert text.count('cp_frame_end_submission(') == 1
    assert text.count('open_frame = NULL') == 1
