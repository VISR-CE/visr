"""A settings screen that edits the profile, opened with no profile, asks for a new profile's name first.

The main menu's SETTINGS opens with no profile, so the device's settings (audio, video, graphics, network) work; a
screen whose rows read and write the profile being edited (the controller's settings, the keyboard's bindings, the
mouse's) cannot, and runs the name keyboard the main menu's other items run, then opens on the new profile
(port/linux/game/menu_tags.c's pc_menu_screen_open and menu_definition_edits_profile, menu_functions.c's
pc_menu_profile_prompt_begin and pc_menu_profile_name_saved).

port/ios/tests/menu_load_probe.c loads the shipped menus through the real builder, opens every settings widget with no
profile and prints whether it asked; this test works out, from the menus' files alone, which ones edit the profile,
and the two must agree for every screen, on every platform set that has it. Which screens edit the profile is never
written down by name: it is what their widgets do.
"""
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

import test_menu_builder_loads as loads
from probekit import cc, source

pytestmark = pytest.mark.skipif(sys.platform != 'darwin' or not shutil.which('xcrun'),
                                reason='needs the Apple toolchain (xcrun)')

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus'
TAGS = ROOT / 'port/linux/game/menu_tags.c'
SETTINGS = 'pc\\xbox\\settings\\'
# the function that loads the keyboard's bindings from the profile being edited (they have no setting rows); a widget
# that runs it declares edits_profile="true" (tools/xbox_menus.py), which is what the engine reads
BINDINGS = 'port controls init'


def tag_name(name: str) -> str:
    return name if '\\' in name else 'pc\\' + name.replace('/', '\\')


def menus():
    """{tag name: widget element} and {tag name: its children's tag names} for every widget in the menus' files,
    patches.xml's rows counted as children of the lists they go into."""
    widgets, children = {}, {}
    for path in sorted(MENUS.rglob('*.xml')):
        root = ET.parse(path).getroot()
        for widget in root.iter('widget'):
            name = tag_name(widget.get('name'))
            widgets[name] = widget
            children.setdefault(name, set()).update(tag_name(c.get('widget')) for c in widget.iterfind('child'))
        for patch in root.iter('patch'):
            rows = {tag_name(r.get('widget')) for r in patch.iter('row') if r.get('widget')}
            children.setdefault(tag_name(patch.get('list')), set()).update(rows)
    return widgets, children


def edits_profile(name, widgets, children, seen=None) -> bool:
    """The widget, or one under it, is bound to one of the profile's settings or declares edits_profile="true"."""
    seen = set() if seen is None else seen
    if name in seen:
        return False
    seen.add(name)
    widget = widgets.get(name)
    if widget is not None:
        if (widget.get('setting') or '').startswith('profile.'):
            return True
        if widget.get('edits_profile') == 'true':
            return True
    return any(edits_profile(child, widgets, children, seen) for child in children.get(name, ()))


def screens(widgets):
    """The settings screens: what an open names, under the settings prefix."""
    opened = set()
    for widget in widgets.values():
        for on in widget.iter('on'):
            if on.get('open'):
                opened.add(tag_name(on.get('open')))
    for path in sorted(MENUS.rglob('*.xml')):
        for row in ET.parse(path).getroot().iter('row'):
            if row.get('open'):
                opened.add(tag_name(row.get('open')))
    return {s for s in opened if s.startswith(SETTINGS) and s in widgets}


# (the iPhone has no keyboard screen and the Mac no GRAPHICS screen: together they open every settings screen)
PLATFORM_SETS = ('iphone', 'ipad_keyboard', 'mac')


def probe_results(tmp_path) -> dict:
    """{platform set: {screen: asked}} from the probe, built once"""
    binary = loads.build(tmp_path)
    results = {}
    for platform_set in PLATFORM_SETS:
        result = loads.run(binary, tmp_path, loads.PLATFORM_SETS[platform_set])
        assert result.returncode == 0, (platform_set, result.stdout[-1500:] + result.stderr[-1500:])
        asked = {}
        for line in result.stdout.splitlines():
            if line.startswith('PROMPT '):
                name, flag = line[len('PROMPT '):].rsplit(' ', 1)
                asked[name] = flag == '1'
        results[platform_set] = asked
    return results


def test_every_settings_screen_that_edits_the_profile_asks_for_a_name(tmp_path):
    source.assert_reaches(TAGS, 'pc_menu_screen_open', 'menu_settings_screen_opened')
    source.assert_reaches(TAGS, 'menu_settings_screen_opened', 'pc_menu_profile_prompt_begin')
    widgets, children = menus()
    # (a widget that loads the bindings is the one that declares it: a rename of the function cannot drop the prompt)
    undeclared = [n for n, w in widgets.items()
                  if any(on.get('run') == BINDINGS for on in w.iterfind('on')) and w.get('edits_profile') != 'true']
    assert not undeclared, f'widgets that load the profile\'s bindings without edits_profile="true": {undeclared}'
    expected = {s: edits_profile(s, widgets, children) for s in screens(widgets)}
    # (a floor, so an empty or unreadable menu set cannot pass: the controller's, keyboard's and mouse's screens edit
    # the profile; audio, video or graphics, and network do not)
    assert sum(expected.values()) >= 3 and sum(not v for v in expected.values()) >= 3, expected
    results = probe_results(tmp_path)
    missing = sorted(set(expected) - set().union(*results.values()))
    assert not missing, f'settings screens the probe opened on no platform set: {missing}'
    wrong = {(platform_set, s): (expected[s], asked[s])
             for platform_set, asked in results.items() for s in expected if s in asked and expected[s] != asked[s]}
    assert not wrong, f'screens whose prompt disagrees with what their widgets do (edits, asked): {wrong}'


def test_a_walk_that_misses_the_declared_property_fails(tmp_path):
    with source.mutating(TAGS, 'if (pc_menu_meta(definition_index)->edits_profile)', 'if (0)'):
        with pytest.raises(AssertionError):
            test_every_settings_screen_that_edits_the_profile_asks_for_a_name(tmp_path)


def test_a_walk_that_stops_at_the_screen_fails(tmp_path):
    with source.mutating(TAGS, 'if (menu_definition_edits_profile(children[index].widget_tag.index, depth + 1))',
                         'if (0)'):
        with pytest.raises(AssertionError):
            test_every_settings_screen_that_edits_the_profile_asks_for_a_name(tmp_path)


MENU_FUNCTIONS = ROOT / 'port/linux/game/menu_functions.c'


def prompt_probe(tmp_path):
    """The production prompt functions (menu_functions.c) run against fakes; the probe's own asserts are the test."""
    text = source.read(MENU_FUNCTIONS)
    state = text[text.index('static struct\n{\n\tchar screen[256];'):text.index('} profile_prompt;') + len('} profile_prompt;')]
    production = state + '\n' + '\n'.join(source.function(MENU_FUNCTIONS, name) for name in (
        'pc_menu_profile_prompt_begin', 'pc_menu_profile_prompt_end', 'pc_menu_profile_prompt_answer'))
    program = tmp_path / 'profile-prompt.c'
    program.write_text((ROOT / 'port/ios/tests/profile_prompt_probe.c').read_text().replace('/* PRODUCTION */', production))
    binary = tmp_path / 'profile-prompt'
    cc.build([program], output=binary, std='c11', port_stubs=True)
    return subprocess.run([str(binary)], capture_output=True, text=True)


def test_canceling_the_prompt_leaves_the_hub_up(tmp_path):
    """Canceled, the hub stays (pc_menu_screen_open answers NONE for the screen that asked, the walk above) and the
    question is forgotten: no profile is made and no screen opens, even for a late answer."""
    result = prompt_probe(tmp_path)
    assert result.returncode == 0, result.stdout[-1500:] + result.stderr[-1500:]
    test_every_settings_screen_that_edits_the_profile_asks_for_a_name(tmp_path)


def test_a_cancel_that_opens_the_screen_anyway_fails(tmp_path):
    with source.mutating(TAGS, 'platform_log("menus: %s edits the profile and the name of a new one could not be asked", name);\n\t\treturn FALSE;',
                         'platform_log("menus: %s edits the profile and the name of a new one could not be asked", name);\n\t\treturn TRUE;'):
        with pytest.raises(AssertionError):
            test_canceling_the_prompt_leaves_the_hub_up(tmp_path)


def test_a_prompt_answered_from_another_keyboard_is_ignored(tmp_path):
    """The probe offers the same text in a buffer of its own: it must answer nothing (the identity check)."""
    assert prompt_probe(tmp_path).returncode == 0


def test_a_prompt_that_takes_any_keyboards_name_fails(tmp_path):
    with source.mutating(MENU_FUNCTIONS, '|| name != profile_prompt.name)', ')'):
        assert prompt_probe(tmp_path).returncode != 0


def test_a_cancel_that_keeps_the_question_fails(tmp_path):
    with source.mutating(MENU_FUNCTIONS, "\tprofile_prompt.screen[0] = '\\0';\n}", '}'):
        assert prompt_probe(tmp_path).returncode != 0
