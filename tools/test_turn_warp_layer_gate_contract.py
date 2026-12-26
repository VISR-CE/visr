"""Every change to a CAMetalLayer in the Apple hosts goes through the turn-warp presenter's gate (host_turn_warp.m).

The class of bug this guards: a presenter with no compositor feedback sharing a layer with code that changes it outside
a common gate. The SMOOTH VIEW presenter asks the layer for drawables on its own display-link thread; a property write
(sync, format, size, scale, color space, frame) made while its presents are out is the shape that hung the window server.
A first version of this test looked only at gpu_metal.m and only at receivers it named, and so missed the size and
scale writes in host_orientation.m and host_external.m: the writes are found here by scanning every host source. A
second version checked only that a function paused and resumed the same number of times, and so passed a write made
before the pause (the forced layout in `relayout_to_scene`): a write is gated here by where it sits.

Writes are found in four forms: `root.chain.property =`, `((Type *)expression).property =`, `[receiver selector].property
=` and `[receiver setProperty:]`, where the receiver may itself be a message. A write is a layer write unless it plainly
is not: its chain goes through a pipeline attachment, or every type its root is declared with in that file is something
other than a layer. An undeclared root, `id`, `CALayer`, `CAMetalLayer`, a cast to one of those, a message whose
selector names a layer or a chain through `.layer` counts as a layer. `frame` and `bounds` are written on every view, so
for those two a write counts only with positive evidence: a layer type, a chain through `.layer`, or a root whose name
says it is the metal view (`metal` in it), since the metal view's frame sets the layer's size.

Each layer write sits after more `host_turn_warp_pause` calls than `host_turn_warp_resume` calls in its function, or
inside a block that the function hands to `host_output_fence` with `output_mutate` (which pauses around it), or in a
helper whose every call site is gated by the same rule. And in host_turn_warp.m, `nextDrawable` is reached only in
`present`, after the pacing guard (`turn_warp_pacing_decide`) has said yes, and no present is scheduled for a later
time.

A library can write the layer too, where no scan of our sources sees it. SDL's Cocoa Metal view does at every resize,
unless SDL_HINT_VIDEO_METAL_AUTO_RESIZE_DRAWABLE is off when the view is made: so every SDL_Metal_CreateView turns it
off first on the native Mac and hands the view to host_macos_metal_view_ready, whose event watch does the write.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import source as probe_source  # noqa: E402

HOST = ROOT / 'port/ios/host'
MAC_HOST = ROOT / 'port/macos'
MAC_SERVICES = MAC_HOST / 'host_macos_services.m'
RENDERER = HOST / 'gpu_metal.m'
PRESENTER = HOST / 'host_turn_warp.m'
SOURCES = ('.m', '.mm', '.c', '.cpp', '.h', '.swift')
VIEW_PROPERTIES = ('frame', 'bounds')
PROPERTIES = ('displaySyncEnabled', 'pixelFormat', 'drawableSize', 'contentsScale', 'device', 'framebufferOnly',
              'wantsExtendedDynamicRangeContent', 'colorspace', 'maximumDrawableCount', 'presentsWithTransaction',
              'EDRMetadata', 'allowsNextDrawableTimeout', 'contentsGravity') + VIEW_PROPERTIES
_ALTERNATIVES = '|'.join(PROPERTIES)
_SETTERS = '|'.join(p[0].upper() + p[1:] for p in PROPERTIES)
_ASSIGN = r'\s*\.\s*(%s)\s*=(?!=)' % _ALTERNATIVES
# root identifier, then any chain of `.name` or `[index]`, then `.property =` (not `==`)
WRITE = re.compile(r'(?<![\w.\]])(\w+)((?:\s*\[[^\]\n]*\]|\s*\.\s*\w+)*?)' + _ASSIGN)
# `((Type *)expression).property =`
CAST = re.compile(r'\(\s*\(\s*(\w+)\s*\*\s*\)\s*([^()]*?)\)' + _ASSIGN)
# `[receiver selector].property =`, the receiver one message deep at most
MESSAGE = re.compile(r'\[\s*(?:\[[^\[\]]*\]|[^\[\]]+?)\s+(\w+)\s*\]((?:\s*\.\s*\w+)*?)' + _ASSIGN)
# `[receiver setProperty:]`, the receiver a chain or one message
SETTER = re.compile(r'\[\s*(\[[^\[\]]*\]|[^\[\]]+?)\s+set(%s)\s*:' % _SETTERS)
LAYER_TYPES = {'CAMetalLayer', 'CALayer', 'id'}
NOT_A_LAYER_CHAIN = re.compile(r'\b(?:colorAttachments|depthAttachment|stencilAttachment)\b')
LAYER_SELECTOR = re.compile(r'layer', re.I)
PAUSE = re.compile(r'\bhost_turn_warp_pause\s*\(')
RESUME = re.compile(r'\bhost_turn_warp_resume\s*\(')
MUTATION_BLOCK = re.compile(r'\bdispatch_block_t\s+(\w+)\s*=\s*\^\s*\{')


def _strip(text):
    text = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def _declared_types(text, name):
    """Every type `name` is declared with anywhere in text (`Type *name`, `Type name`)."""
    found = {m.group(1) for m in re.finditer(
        r'\b(\w+)\s*\*\s*(?:const\s+|__strong\s+|__weak\s+)?%s\b\s*(?=[=;,)])' % re.escape(name), text)}
    found |= {m.group(1) for m in re.finditer(r'\b(\w+)\s+%s\s*(?=[=;,)])' % re.escape(name), text)
              if m.group(1) not in ('return', 'else', 'case', 'goto', 'sizeof')}
    return found


def _is_layer(text, root, chain, prop=''):
    if re.search(r'\.\s*layer\b', chain):
        return True
    if NOT_A_LAYER_CHAIN.search(chain):
        return False
    types = _declared_types(text, root)
    if prop in VIEW_PROPERTIES:
        return bool(types & (LAYER_TYPES - {'id'})) or 'metal' in root.lower()
    return not types or bool(types & LAYER_TYPES)


def _scan(text):
    """(offset, property) for every layer property write in already stripped source text."""
    found = []
    for m in WRITE.finditer(text):
        if _is_layer(text, m.group(1), m.group(2), m.group(3)):
            found.append((m.start(), m.group(3)))
    for m in CAST.finditer(text):
        if m.group(1) in LAYER_TYPES - {'id'} and not NOT_A_LAYER_CHAIN.search(m.group(2)):
            found.append((m.start(), m.group(3)))
    for m in MESSAGE.finditer(text):
        if LAYER_SELECTOR.search(m.group(1)) or re.search(r'\.\s*layer\b', m.group(2)):
            found.append((m.start(), m.group(3)))
    for m in SETTER.finditer(text):
        receiver, prop = m.group(1).strip(), m.group(2)[0].lower() + m.group(2)[1:]
        if receiver.startswith('['):
            selector = re.search(r'(\w+)\s*\]$', receiver)
            if selector and LAYER_SELECTOR.search(selector.group(1)):
                found.append((m.start(), prop))
            continue
        root = re.match(r'\w+', receiver)
        if root and _is_layer(text, root.group(0), receiver[root.end():], prop):
            found.append((m.start(), prop))
    return sorted(set(found))


def _sources():
    """(path, stripped text) of every host source, the shared Apple host's and the native Mac's."""
    for path in sorted([*HOST.rglob('*'), *MAC_HOST.rglob('*')]):
        if path.suffix in SOURCES and path.is_file():
            yield path, _strip(path.read_text(errors='replace'))


def _layer_writes():
    """(file, line, offset, text) for every layer property write in the host sources, by scan."""
    writes = []
    for path, text in _sources():
        for offset, _ in _scan(text):
            writes.append((path, text.count('\n', 0, offset) + 1, offset, text))
    return writes


def _block_end(body, brace):
    depth = 0
    for i in range(brace, len(body)):
        depth += {'{': 1, '}': -1}.get(body[i], 0)
        if depth == 0:
            return i
    return len(body)


def _gated_at(body, offset):
    """True when position offset in a function body is inside the presenter's gate."""
    if len(PAUSE.findall(body, 0, offset)) > len(RESUME.findall(body, 0, offset)):
        return True
    for m in MUTATION_BLOCK.finditer(body):
        if m.end() <= offset <= _block_end(body, m.end() - 1) and re.search(
                r'\bhost_output_fence\s*\([^;]*\b%s\b[^;]*\boutput_mutate\b' % re.escape(m.group(1)), body):
            return True
    return False


def _definitions(text, where):
    return {name: (brace + 1, text[brace + 1:end]) for name, start, brace, end in probe_source.definitions(text, where)}


def _write_gated(name, offset, functions, seen=()):
    """The write at offset in function name is gated there, or at every call site of name (recursively)."""
    body = functions[name][1]
    if _gated_at(body, offset):
        return True
    sites = [(caller, m.start()) for caller, (_, other) in functions.items() if caller != name
             for m in re.finditer(r'\b%s\s*\(' % re.escape(name), other)]
    return bool(sites) and all(caller not in seen and _write_gated(caller, at, functions, seen + (name,))
                               for caller, at in sites)


def _bare_writes(text, where='snippet'):
    """Lines of the layer writes in stripped source text that sit outside the gate."""
    functions = _definitions(text, where)
    bare = []
    for offset, _ in _scan(text):
        owner = next((name for name, (first, body) in functions.items() if first <= offset < first + len(body)), None)
        if owner is None or not _write_gated(owner, offset - functions[owner][0], functions):
            bare.append((text.count('\n', 0, offset) + 1, owner))
    return bare


def test_layer_writes_are_found_in_every_host_file_that_has_them():
    files = {path.name for path, *_ in _layer_writes()}
    # a scan that went blind would pass the rule below with nothing to check
    assert {'gpu_metal.m', 'host_orientation.m', 'host_external.m', 'host_macos_services.m'} <= files, files


def test_the_scan_tells_layers_from_descriptors():
    text = _strip('CAMetalLayer *layer; MTLRenderPipelineDescriptor *descriptor; struct plan plan; UIView *button;\n'
                  'descriptor.colorAttachments[0].pixelFormat = f; plan.device = d; layer.pixelFormat = f;\n'
                  'view.layer.contentsScale = s; mystery.drawableSize = z; button.frame = r; metal_view.frame = r;\n'
                  'layer.frame = r; self.layer.bounds = r;')
    found = [(m.group(1), _is_layer(text, m.group(1), m.group(2), m.group(3))) for m in WRITE.finditer(text)]
    assert found == [('descriptor', False), ('plan', False), ('layer', True), ('view', True), ('mystery', True),
                     ('button', False), ('metal_view', True), ('layer', True), ('self', True)], found


def test_the_scan_finds_casts_messages_and_nested_setters():
    text = _strip('void f(void) {\n'
                  '((CAMetalLayer *)thing).drawableSize = s;\n'
                  '((CAMetalLayer *)[view layer]).contentsGravity = g;\n'
                  '[view layer].allowsNextDrawableTimeout = NO;\n'
                  '[[view layer] setContentsScale:2];\n'
                  '[[view metalLayer] setFrame:r];\n'
                  '[layer setAllowsNextDrawableTimeout:NO];\n'
                  '((MTLRenderPipelineDescriptor *)d).pixelFormat = f;\n'
                  '[[view window] setFrame:r];\n'
                  '}\n')
    lines = [text.count('\n', 0, offset) + 1 for offset, _ in _scan(text)]
    assert lines == [2, 3, 4, 5, 6, 7], lines


def test_a_write_outside_the_pause_is_bare_even_when_the_counts_match():
    # finding 3's shape: the function pauses and resumes once each, but a write falls before or after the pair
    for shape in ('[view layoutIfNeeded]; layer.drawableSize = s; host_turn_warp_pause(); host_turn_warp_resume();',
                  'host_turn_warp_pause(); host_turn_warp_resume(); layer.drawableSize = s;',
                  'host_turn_warp_pause(); host_turn_warp_resume(); [[view layer] setFrame:r];'):
        text = _strip('CAMetalLayer *layer;\nstatic void relayout(void) {\n' + shape + '\n}\n')
        assert _bare_writes(text) == [(3, 'relayout')], shape
    text = _strip('CAMetalLayer *layer;\nstatic void relayout(void) {\n'
                  'host_turn_warp_pause(); layer.drawableSize = s; host_turn_warp_resume();\n}\n')
    assert _bare_writes(text) == []


def test_a_helper_is_gated_only_when_every_call_site_is():
    helper = 'CAMetalLayer *layer;\nstatic void resize(void) {\nlayer.drawableSize = s;\n}\n'
    good = 'static void a(void) { host_turn_warp_pause(); resize(); host_turn_warp_resume(); }\n'
    early = 'static void b(void) { resize(); host_turn_warp_pause(); host_turn_warp_resume(); }\n'
    assert _bare_writes(_strip(helper + good)) == []
    assert _bare_writes(_strip(helper + good + early)) == [(3, 'resize')]


def test_a_block_handed_to_output_mutate_is_gated():
    text = _strip('CAMetalLayer *layer;\nstatic void setup(void) {\n'
                  'dispatch_block_t mutation=^{ layer.device = d; };\n'
                  'host_output_fence((__bridge void *)mutation,3,wait,output_mutate,release);\n'
                  'layer.pixelFormat = f;\n}\n')
    assert _bare_writes(text) == [(5, 'setup')]


def test_every_layer_write_is_inside_the_gate():
    bare = []
    for path, text in _sources():
        bare += [f'{path.name}:{line} ({owner or "outside any function"})'
                 for line, owner in _bare_writes(text, str(path))]
    assert not bare, f'layer properties written outside host_turn_warp_pause/resume: {bare}'


def test_a_forced_layout_next_to_layer_writes_is_inside_the_gate():
    # a forced layout resizes the metal view's layer itself, so a function that gates its layer writes gates it too
    bare = []
    for path, text in _sources():
        for name, (_, body) in _definitions(text, str(path)).items():
            if not PAUSE.search(body):
                continue
            bare += [f'{path.name}:{name}' for m in re.finditer(r'\blayoutIfNeeded\b', body)
                     if not _gated_at(body, m.start())]
    assert not bare, f'layoutIfNeeded outside host_turn_warp_pause/resume: {bare}'


HINT_OFF = re.compile(r'\bSDL_SetHint\s*\(\s*SDL_HINT_VIDEO_METAL_AUTO_RESIZE_DRAWABLE\s*,\s*"0"\s*\)')
CREATE_VIEW = re.compile(r'\bSDL_Metal_CreateView\s*\(')


def _views_sdl_resizes(text, where='snippet'):
    """Functions that make an SDL Metal view without taking its resizing over (hint off before, hand-over after)."""
    return [name for name, (_, body) in _definitions(text, where).items() for m in CREATE_VIEW.finditer(body)
            if not HINT_OFF.search(body, 0, m.start())
            or not re.search(r'\bhost_macos_metal_view_ready\s*\(', body[m.end():])]


def test_sdl_never_writes_the_layer_behind_the_gate():
    makers = [path.name for path, text in _sources() if CREATE_VIEW.search(text)]
    assert makers == ['host_sdl.c'], makers
    left = [f'{path.name}:{name}' for path, text in _sources() for name in _views_sdl_resizes(text, str(path))]
    assert not left, f'SDL resizes the layer itself, outside host_turn_warp_pause/resume: {left}'
    # nothing turns SDL's resizing back on
    hints = [path.name for path, text in _sources() for _ in re.finditer('METAL_AUTO_RESIZE_DRAWABLE', text)]
    assert hints == ['host_sdl.c'], hints


def test_a_view_sdl_would_resize_is_found():
    hint = 'SDL_SetHint(SDL_HINT_VIDEO_METAL_AUTO_RESIZE_DRAWABLE, "0"); '
    create, ready = 'view = SDL_Metal_CreateView(window); ', 'host_macos_metal_view_ready(window, view); '
    for body, expected in ((hint + create + ready, []), (create + ready, ['make']), (create + hint + ready, ['make']),
                           (hint + create, ['make']), (hint.replace('"0"', '"1"') + create + ready, ['make'])):
        assert _views_sdl_resizes('static void make(void) {\n' + body + '\n}\n') == expected, body


def test_the_mac_host_resizes_the_layer_in_sdls_place():
    functions = _functions(MAC_SERVICES)
    assert re.search(r'SDL_AddEventWatch\(\s*metal_view_resized\b', functions['host_macos_metal_view_ready'])
    assert {prop for _, prop in _scan('CAMetalLayer *layer;' + functions['metal_view_resized'])} == {
        'contentsScale', 'drawableSize'}


def _functions(path):
    text = _strip(path.read_text())
    return {name: body for name, (_, body) in _definitions(text, str(path)).items()}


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
