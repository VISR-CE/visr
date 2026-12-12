"""Every change to the shown CAMetalLayer goes through the turn-warp presenter's gate (gpu_metal.m, host_turn_warp.m).

The class of bug this guards: a presenter with no compositor feedback sharing a layer with code that changes it outside
a common gate. The SMOOTH VIEW presenter asks the layer for drawables on its own display-link thread; a property write
(sync, format, size, scale, color space) made while its presents are out is the shape that hung the window server.

So a layer property write in gpu_metal.m sits in a gated function (one that calls `host_turn_warp_pause` and
`host_turn_warp_resume` the same number of times, or hands its change to `output_mutate`, which does), or in a helper
whose every caller is gated. And in host_turn_warp.m, `nextDrawable` is reached only in `present`, after the pacing
guard (`turn_warp_pacing_decide`) has said yes, and no present is scheduled for a later time.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import source as probe_source  # noqa: E402

RENDERER = ROOT / 'port/ios/host/gpu_metal.m'
PRESENTER = ROOT / 'port/ios/host/host_turn_warp.m'
PROPERTIES = ('displaySyncEnabled', 'pixelFormat', 'drawableSize', 'contentsScale', 'device', 'framebufferOnly',
              'wantsExtendedDynamicRangeContent', 'colorspace', 'maximumDrawableCount', 'presentsWithTransaction',
              'EDRMetadata')
LAYERS = ('layer', 'target', 'shown', 'built_in', 'window_layer')
WRITE = re.compile(r'\b(?:%s)\s*\.\s*(?:%s)\s*=(?!=)' % ('|'.join(LAYERS), '|'.join(PROPERTIES)))


def _strip(text):
    text = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def _functions(path):
    text = _strip(path.read_text())
    return {name: text[brace + 1:end] for name, start, brace, end in probe_source.definitions(text, str(path))}


def _gated(body):
    pauses = len(re.findall(r'\bhost_turn_warp_pause\s*\(', body))
    resumes = len(re.findall(r'\bhost_turn_warp_resume\s*\(', body))
    return (pauses > 0 and pauses == resumes) or bool(re.search(r'\bhost_output_fence\s*\([^;]*\boutput_mutate\b', body))


def _covered(name, functions, seen=()):
    """name is gated, or every function calling it is covered."""
    if _gated(functions[name]):
        return True
    callers = [other for other, body in functions.items()
               if other != name and re.search(r'\b%s\s*\(' % re.escape(name), body)]
    return bool(callers) and all(caller not in seen and _covered(caller, functions, seen + (name,))
                                 for caller in callers)


def test_layer_writes_are_found():
    functions = _functions(RENDERER)
    writers = {name for name, body in functions.items() if WRITE.search(body)}
    # the known writers: a rename or a move must still be seen by the rule below
    assert {'hdr_layer_configure', 'frame_rate_sync', 'output_change', 'output_cap_layer', 'layer_format_follow',
            'gpu_metal_initialize'} <= writers, writers


def test_every_layer_write_is_inside_the_gate():
    functions = _functions(RENDERER)
    bare = [name for name, body in functions.items() if WRITE.search(body) and not _covered(name, functions)]
    assert not bare, f'layer properties written outside host_turn_warp_pause/resume: {bare}'


def test_output_mutate_pauses_around_the_change():
    body = _functions(RENDERER)['output_mutate']
    pause, run, resume = (body.find(token) for token in ('host_turn_warp_pause', 'mutation()', 'host_turn_warp_resume'))
    assert 0 <= pause < run < resume, body


def test_display_sync_is_written_off_the_frame_path():
    body = _functions(RENDERER)['frame_rate_sync']
    write = body.find('displaySyncEnabled =')
    assert write > body.find('host_main_async'), 'displaySyncEnabled is written on the frame path'


def test_next_drawable_only_after_the_pacing_guard():
    functions = _functions(PRESENTER)
    users = [name for name, body in functions.items() if 'nextDrawable' in body]
    assert users == ['present'], users
    body = functions['present']
    decide = body.find('turn_warp_pacing_decide(')
    assert 0 <= decide < body.find('nextDrawable'), 'nextDrawable is reached before turn_warp_pacing_decide'
    assert re.search(r'if\s*\(\s*choice\s*==\s*TURN_WARP_SKIP\s*\)', body[decide:body.find('nextDrawable')])


def test_no_present_is_scheduled_ahead():
    text = _strip(PRESENTER.read_text())
    assert not re.search(r'\b(?:atTime|presentAtTime|afterMinimumDuration)\b', text)
