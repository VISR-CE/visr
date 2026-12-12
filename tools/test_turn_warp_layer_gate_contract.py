"""Every change to a CAMetalLayer in the iOS host goes through the turn-warp presenter's gate (port/ios/host, host_turn_warp.m).

The class of bug this guards: a presenter with no compositor feedback sharing a layer with code that changes it outside
a common gate. The SMOOTH VIEW presenter asks the layer for drawables on its own display-link thread; a property write
(sync, format, size, scale, color space) made while its presents are out is the shape that hung the window server.
A first version of this test looked only at gpu_metal.m and only at receivers it named, and so missed the size and
scale writes in host_orientation.m and host_external.m: the writes are found here by scanning every host source.

A write is a layer write unless it plainly is not: its chain goes through a pipeline attachment, or every type its root
is declared with in that file is something other than a layer. An undeclared root, `id`, `CALayer`, `CAMetalLayer` or a
chain through `.layer` counts as a layer. Each layer write sits in a gated function (one that calls
`host_turn_warp_pause` and `host_turn_warp_resume` the same number of times, or hands its change to `output_mutate`,
which does), or in a helper whose every caller in the same file is gated. And in host_turn_warp.m, `nextDrawable` is
reached only in `present`, after the pacing guard (`turn_warp_pacing_decide`) has said yes, and no present is scheduled
for a later time.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import source as probe_source  # noqa: E402

HOST = ROOT / 'port/ios/host'
RENDERER = HOST / 'gpu_metal.m'
PRESENTER = HOST / 'host_turn_warp.m'
SOURCES = ('.m', '.mm', '.c', '.cpp', '.h', '.swift')
PROPERTIES = ('displaySyncEnabled', 'pixelFormat', 'drawableSize', 'contentsScale', 'device', 'framebufferOnly',
              'wantsExtendedDynamicRangeContent', 'colorspace', 'maximumDrawableCount', 'presentsWithTransaction',
              'EDRMetadata')
# root identifier, then any chain of `.name` or `[index]`, then `.property =` (not `==`)
WRITE = re.compile(r'(?<![\w.\]])(\w+)((?:\s*\[[^\]\n]*\]|\s*\.\s*\w+)*?)\s*\.\s*(%s)\s*=(?!=)'
                   % '|'.join(PROPERTIES))
SETTER = re.compile(r'\[\s*([^\[\]]+?)\s+set(%s)\s*:' % '|'.join(p[0].upper() + p[1:] for p in PROPERTIES))
LAYER_TYPES = {'CAMetalLayer', 'CALayer', 'id'}
NOT_A_LAYER_CHAIN = re.compile(r'\b(?:colorAttachments|depthAttachment|stencilAttachment)\b')


def _strip(text):
    text = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def _functions(path):
    text = _strip(path.read_text())
    return {name: text[brace + 1:end] for name, start, brace, end in probe_source.definitions(text, str(path))}


def _declared_types(text, name):
    """Every type `name` is declared with anywhere in text (`Type *name`, `Type name`)."""
    found = {m.group(1) for m in re.finditer(
        r'\b(\w+)\s*\*\s*(?:const\s+|__strong\s+|__weak\s+)?%s\b\s*(?=[=;,)])' % re.escape(name), text)}
    found |= {m.group(1) for m in re.finditer(r'\b(\w+)\s+%s\s*(?=[=;,)])' % re.escape(name), text)
              if m.group(1) not in ('return', 'else', 'case', 'goto', 'sizeof')}
    return found


def _is_layer(text, root, chain):
    if re.search(r'\.\s*layer\b', chain):
        return True
    if NOT_A_LAYER_CHAIN.search(chain):
        return False
    types = _declared_types(text, root)
    return not types or bool(types & LAYER_TYPES)


def _layer_writes():
    """(file, line, offset, text) for every layer property write in the host sources, by scan."""
    writes = []
    for path in sorted(HOST.iterdir()):
        if path.suffix not in SOURCES:
            continue
        text = _strip(path.read_text(errors='replace'))
        for m in WRITE.finditer(text):
            if _is_layer(text, m.group(1), m.group(2)):
                writes.append((path, text.count('\n', 0, m.start()) + 1, m.start(), text))
        for m in SETTER.finditer(text):
            root = m.group(1).split('.')[0].strip()
            if _is_layer(text, root, m.group(1)[len(root):]):
                writes.append((path, text.count('\n', 0, m.start()) + 1, m.start(), text))
    return writes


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


def test_layer_writes_are_found_in_every_host_file_that_has_them():
    files = {path.name for path, *_ in _layer_writes()}
    # a scan that went blind would pass the rule below with nothing to check
    assert {'gpu_metal.m', 'host_orientation.m', 'host_external.m'} <= files, files


def test_the_scan_tells_layers_from_descriptors():
    text = _strip('CAMetalLayer *layer; MTLRenderPipelineDescriptor *descriptor; struct plan plan;\n'
                  'descriptor.colorAttachments[0].pixelFormat = f; plan.device = d; layer.pixelFormat = f;\n'
                  'view.layer.contentsScale = s; mystery.drawableSize = z;')
    found = [(m.group(1), _is_layer(text, m.group(1), m.group(2))) for m in WRITE.finditer(text)]
    assert found == [('descriptor', False), ('plan', False), ('layer', True), ('view', True), ('mystery', True)], found


def test_every_layer_write_is_inside_the_gate():
    bare = []
    tables = {}
    for path, line, offset, text in _layer_writes():
        if path not in tables:
            tables[path] = (probe_source.definitions(text, str(path)), _functions(path))
        definitions, functions = tables[path]
        owner = next((name for name, start, brace, end in definitions if brace < offset < end), None)
        if owner is None or not _covered(owner, functions):
            bare.append(f'{path.name}:{line} ({owner or "outside any function"})')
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
