"""Source-derived setting types, build defaults, contexts and artifact freshness."""
import copy
import json
import re
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings_schema as schema
from probekit import source


def test_config_comes_from_every_c_entry():
    settings = schema.config_settings()
    assert len(settings) > 150
    config = schema.config_schema(settings)
    assert sum(len(section['properties']) for section in config['properties'].values()) == len(settings)
    display = config['properties']['display']['properties']
    assert display['render_scale']['type'] == 'number'
    assert display['renderer']['default'] == 'metal'
    # the Xbox draws a name only for the player under the reticle (the game's own target name)
    assert display['player_names']['default'] == 'none'
    assert 'maximum' not in display['shadow_map_size']
    assert display['shadow_map_size']['type'] == 'integer'
    online = config['properties']['network']['properties']['map_download']
    assert online['default'] is False
    assert online['x-defaults'] == {'apple': False, 'desktop': True}
    assert online['x-environment'] == 'HALO_NET_MAP_DOWNLOAD'
    fireteam = config['properties']['network']['properties']['coop_late_join']
    assert fireteam['type'] == 'boolean'
    assert fireteam['default'] is True
    assert fireteam['x-environment'] == 'HALO_NET_COOP_LATE_JOIN'
    assert 'coop_team_wipe' not in config['properties']['network']['properties']
    assert config['additionalProperties'] is False


def test_build_defaults_follow_conditions_not_declaration_order():
    source = (schema.ROOT / 'port/linux/src/port_config.c').read_text()
    start = source.index('#ifdef HALO_IOS\n#define DEFAULT_INTERNET_PLAY')
    finish = source.index('#endif', start)
    first, second = source[start:finish].split('#else')
    source = source[:start] + '#ifndef HALO_IOS' + second + '#else\n' + first.split('\n', 1)[1] + source[finish:]
    assert schema.config_settings(source)['network.map_download']['x-defaults'] == {'apple': False, 'desktop': True}


def test_profile_contexts_and_values():
    profile = schema.profile_schema(schema.config_settings())
    validator = pytest.importorskip('jsonschema').Draft202012Validator(profile)
    good = {'schema': 1, 'name': 'Example', 'kind': 'model', 'match': {'platform': 'ios', 'models': ['iPhone18,1']}}
    for field, value in [('shadow_map_size', 1024), ('frame_rate', '30'), ('frame_rate', '1000')]:
        table = copy.deepcopy(good)
        table['display'] = {field: value}
        assert not list(validator.iter_errors(table))
    for field, value in [('shadow_map_size', 2048), ('frame_rate', '29'), ('frame_rate', '1001'), ('renderer', 'vulkan'), ('typo', 1)]:
        table = copy.deepcopy(good)
        table['display'] = {field: value}
        assert list(validator.iter_errors(table)), table
    for context in ['scene', 'external.scene']:
        table = copy.deepcopy(good)
        target = table
        for part in context.split('.'):
            target = target.setdefault(part, {})
        target['menu'] = {'display': {'render_scale': 0.5}}
        assert not list(validator.iter_errors(table))
        target['menu']['display']['shadow_map_size'] = 256
        assert list(validator.iter_errors(table))
    table = copy.deepcopy(good)
    table['external'] = {'display': {'output_height': 1080}}
    assert not list(validator.iter_errors(table))
    table['display'] = {'output_height': 1080}
    assert list(validator.iter_errors(table))
    table['match'] = {'platform': 'tvos', 'models': ['AppleTV6,2']}
    assert not list(validator.iter_errors(table))
    table['scene'] = {'menu': {'display': {'output_height': 720}}}
    assert list(validator.iter_errors(table))


def test_markdown_lists_all_source_keys():
    settings = schema.config_settings()
    table = schema.markdown('config', settings)
    # (every setting but the tuning values, which test_settings_tiers.py keeps out)
    for name, item in settings.items():
        assert (f'`{name}`' in table) == (item.get('x-tier') != 'tuning'), name
    for name in schema.profile_check.profile_keys():
        assert f'`{name}`' in schema.markdown('profile', settings)


def test_artifacts_are_current():
    assert schema.main(['--check']) == 0


def test_all_shipped_profiles_and_catalog_validate():
    import profile_check
    jsonschema = pytest.importorskip('jsonschema')
    validator = jsonschema.Draft202012Validator(schema.profile_schema(schema.config_settings()))
    for path in sorted((schema.ROOT / 'profiles').glob('*.toml')):
        assert not list(validator.iter_errors(profile_check.load_toml(path))), path
    catalog = profile_check.load_toml(schema.ROOT / 'profiles/hardware/catalog.toml')
    jsonschema.validate(catalog, schema.catalog_schema())


def test_parser_refuses_unparsed_entries_and_unknown_defaults():
    source = (schema.ROOT / 'port/linux/src/port_config.c').read_text()
    with pytest.raises(ValueError):
        schema.config_settings(source.replace('DEFAULT_MAP_DOWNLOAD,', 'UNKNOWN_DEFAULT,'))
    with pytest.raises(ValueError):
        schema.config_settings(source.replace('_config_real, "1.0", "HALO_RENDER_SCALE"', '_config_missing, "1.0", "HALO_RENDER_SCALE"'))


def test_check_detects_stale_schema_and_markdown(tmp_path, monkeypatch):
    root = tmp_path
    for relative, text in schema.artifacts().items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    monkeypatch.setattr(schema, 'ROOT', root)
    # artifacts are computed before replacing the root; pass the expected snapshot explicitly.
    expected = {str(path.relative_to(root)): path.read_text() for path in root.rglob('*') if path.is_file()}
    assert schema.write_artifacts(expected, check=True) == 0
    for relative in ['port/settings/config.schema.json', 'profiles/README.md']:
        (root / relative).write_text('stale\n')
        assert schema.write_artifacts(expected, check=True) == 1
        (root / relative).write_text(expected[relative])


def test_schemas_are_well_formed_and_config_uses_config_limits():
    jsonschema = pytest.importorskip('jsonschema')
    settings = schema.config_settings()
    for document in [schema.config_schema(settings), schema.profile_schema(settings), schema.catalog_schema()]:
        jsonschema.Draft202012Validator.check_schema(document)
    jsonschema.validate({'display': {'shadow_map_size': 2048}}, schema.config_schema(settings))


@pytest.mark.parametrize('relative,before,after', [
    ('port/linux/src/port_config.c', '128 (as on the Xbox) to 512', '128 (as on the Xbox) to 4096'),
    ('port/linux/src/port_profile_keys.h', 'shadow_map_size", 128, 1024', 'shadow_map_size", 128, 2048'),
])
def test_source_edits_require_schema_and_document_regeneration(tmp_path, monkeypatch, relative, before, after):
    expected = schema.artifacts()
    for name, content in expected.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    for name in ['port/linux/src/port_config.c', 'port/linux/src/port_profile_keys.h']:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((schema.ROOT / name).read_bytes())
    monkeypatch.setattr(schema, 'ROOT', tmp_path)
    monkeypatch.setattr(schema.profile_check, 'KEYS', tmp_path / 'port/linux/src/port_profile_keys.h')
    assert schema.main(['--check']) == 0
    source = tmp_path / relative
    assert before in source.read_text()
    source.write_text(source.read_text().replace(before, after))
    assert schema.main(['--check']) == 1
    assert schema.main([]) == 0
    assert schema.main(['--check']) == 0


def test_choices_without_a_tier_are_refused(tmp_path, monkeypatch):
    """the C table's field before the choices is the tier, so choices in its place are a mistake the generator names"""
    path = tmp_path / 'port/linux/src/port_config.c'
    path.parent.mkdir(parents=True)
    text = (schema.ROOT / 'port/linux/src/port_config.c').read_text()
    before = '_tier_player, "|en|ja|de|fr|es|it" }'
    assert text.count(before) == 1
    path.write_text(text.replace(before, '"|en|ja|de|fr|es|it" }'))
    monkeypatch.setattr(schema, 'ROOT', tmp_path)
    with pytest.raises(ValueError, match='game.language: .* name a tier'):
        schema.config_settings()


def test_every_setting_is_read_by_the_game():
    """a setting whose name appears only in the table does nothing for a player who sets it"""
    names = set(schema.config_settings())
    text = []
    for folder in ('source', 'port'):
        for path in sorted((schema.ROOT / folder).rglob('*')):
            if (path.suffix not in ('.c', '.h', '.m', '.mm', '.swift', '.cpp', '.inc') or not path.is_file()
                    or path.name == 'setting_environment.h' or 'tests' in path.parts):
                continue
            content = path.read_text(errors='replace')
            if path.name == 'port_config.c':
                content = re.sub(r'\{\s*"[\w.]+"\s*,\s*_config_', '', content)
            text.append(content)
    used = set(re.findall(r'"([a-z_]+\.[a-z0-9_]+)"', '\n'.join(text)))
    assert sorted(names - used) == [], 'nothing reads these settings: remove them from the table'


def test_full_rate_players_range():
    validator = pytest.importorskip('jsonschema').Draft202012Validator(
        schema.profile_value('network.full_rate_players', schema.profile_check.profile_keys()['network.full_rate_players'],
                             schema.config_settings()))
    for value in (0, 2, 32, 128):
        assert validator.is_valid(value)
    for value in (-1, 1, 129, True, '32'):
        assert not validator.is_valid(value)


# A setting read by name: the host's `host_config_string`, `host_config_real` and the rest, and the game's
# `config_boolean`, `config_string`, `config_scene_integer` and the rest, with the name as a literal or as a macro
# that some scanned file defines as a string (`#define HOST_GAME_THREAD_SETTING "debug.game_thread"`).
SETTING_READ = re.compile(r'\b(?:host_config_[a-z_0-9]+|config_(?:integer|string|boolean|real|text|scene_[a-z]+))'
                          r'\s*\(\s*(?:"([^"]+)"|([A-Z][A-Z0-9_]*)\s*[,)])')
STRING_MACRO = re.compile(r'^[ \t]*#[ \t]*define[ \t]+([A-Z][A-Z0-9_]*)[ \t]+"([^"]+)"', re.M)
READ_TREES = ('port/ios', 'port/macos', 'port/runtime', 'port/linux', 'source')
READ_SUFFIXES = {'.c', '.h', '.m', '.mm', '.cpp'}


def read_files():
    """the host's and the game's own source files, where settings are read"""
    return [name for name in source.tracked(*READ_TREES) if Path(name).suffix in READ_SUFFIXES and '/tests/' not in name
            and '/third_party/' not in name]


def string_macros(files):
    """{macro: every string some file defines it as}. A macro with two definitions (one per platform, say) reads
    either setting, so both count."""
    macros = {}
    for name in files:
        for macro, value in STRING_MACRO.findall(source.mask(source.read(name), strings=False)):
            macros.setdefault(macro, set()).add(value)
    return macros


def undeclared_reads(path, names, macros):
    """(file, name) for each setting a file reads, by a literal name or through a string macro, that `config_settings`
    does not declare. A read of the variable workload's table (`variable.display.encode_thread`) is a read of the key
    it holds. An upper-case argument that is not a string macro (a scene constant) is not a setting name."""
    text = source.mask(source.read(path), strings=False)
    read = set()
    for literal, macro in SETTING_READ.findall(text):
        read |= {literal} if literal else macros.get(macro, set())
    return {(path, name) for name in read if name.removeprefix('variable.') not in names}


def test_every_setting_read_by_name_is_declared():
    """Class: a setting read in code that `config_settings` (port_config.c) never declared, so it is in no schema, no
    document and no `set_check`, and config.toml logs "unknown setting" for it. Every name the host or the game
    reads, as a literal or through a string macro, is declared."""
    names = set(schema.config_settings())
    files = read_files()
    # (the scan does reach the host's Objective-C and C files and the game's)
    assert {'port/ios/host/host_touch.m', 'port/ios/host/host_game_thread.c', 'port/linux/src/d3d8_device.c'} <= set(files)
    macros = string_macros(files)
    found = set().union(*(undeclared_reads(name, names, macros) for name in files))
    assert not found, f'read but not declared in config_settings (port/linux/src/port_config.c): {sorted(found)}'


def test_an_undeclared_read_is_caught():
    """both forms of a read: the name as a literal, and the name behind a macro defined in the same file or a header"""
    names = set(schema.config_settings())
    files = read_files()
    literal, macro = 'port/linux/src/d3d8_device.c', 'port/ios/host/host_game_thread.c'
    macros = string_macros(files)
    assert not undeclared_reads(literal, names, macros) and not undeclared_reads(macro, names, macros)
    with source.mutating(literal, '"display.frame_pacing"', '"display.frame_pacing_undeclared"'):
        assert undeclared_reads(literal, names, string_macros(files))
    with source.mutating(macro, '"debug.game_thread"', '"debug.game_thread_undeclared"'):
        assert undeclared_reads(macro, names, string_macros(files)) == {(macro, 'debug.game_thread_undeclared')}
    header, reader = 'port/linux/include/menu_filters.h', 'port/linux/game/menu_functions.c'
    with source.mutating(header, '"network.browser_sort"', '"network.browser_sort_undeclared"'):
        assert undeclared_reads(reader, names, string_macros(files)) == {(reader, 'network.browser_sort_undeclared')}


# How a setting's help says a change waits: until the app starts again, or until a level loads. One pattern for every
# test of that wording.
DEFERRED_LAUNCH = r'read at start|relaunch|restart to change|read (once )?at launch|read when the game starts'
DEFERRED_LEVEL = r'next (level|map) load|at the next map'
DEFERRED = f'{DEFERRED_LAUNCH}|{DEFERRED_LEVEL}'


def deferred_wording(item, pattern=DEFERRED):
    """the deferred wording a setting's description uses, or None"""
    found = re.search(pattern, ' '.join(item['description'].split()), re.I)
    return found.group(0) if found else None


def test_the_launch_wording_and_config_launch_only_name_the_same_settings():
    """The class: a setting whose help says it is read at launch while visr_set reports a change the game never reads,
    or one visr_set refuses with nothing in its help to say why. The help's wording and config_launch_only (x-live
    false) name the same settings, both ways: a setting settled as launch-only is put in the list and says so, and one
    the game reads while it runs is in neither."""
    settings = schema.config_settings()
    worded = {name for name, item in settings.items() if deferred_wording(item, DEFERRED_LAUNCH)}
    launch_only = {name for name, item in settings.items() if item.get('x-live') is False}
    assert worded and launch_only
    assert worded == launch_only, {'says so, not in the list': sorted(worded - launch_only),
                                   'in the list, does not say so': sorted(launch_only - worded)}


def profile_policy(policy):
    """the settings port_profile_apply.h gives this policy"""
    names = set(re.findall(r'"([a-z_]+\.[a-z_0-9]+)", ' + policy + r'\b',
                           source.body('port/linux/src/port_profile_apply.h', 'port_profile_apply_class')))
    assert names, policy
    return names


def test_a_setting_a_profile_changes_while_the_game_runs_is_not_launch_only():
    """a device profile that arrives while the game runs changes these at once or at the next level: the game reads
    them again, so visr_set does not refuse them"""
    settings = schema.config_settings()
    applied = profile_policy('PORT_PROFILE_HOT') | profile_policy('PORT_PROFILE_LEVEL')
    refused = sorted(name for name in applied if settings[name].get('x-live') is False)
    assert not refused, refused


def test_live_settings_do_not_claim_a_deferred_effect():
    """The class: a help text that says a setting waits for a relaunch or a level load when the game applies it while
    it runs (display.render_height said "apply on relaunch" while debug.knob_cycle changed it live, and
    display.upscaled_textures said "next level load" after graphics changes became live). Every setting the source
    says is applied while the game runs is live in the schema and its description does not say otherwise: the ones
    the knob chord cycles (knob_cycle.h's table), the ones a profile may apply at any point (PORT_PROFILE_HOT in
    port_profile_apply.h), and the ones the textures read at every settings change (xbox_textures.c)."""
    settings = schema.config_settings()
    table = source.region('port/linux/src/knob_cycle.h', 'knob-table')
    cycled = set(re.findall(r'"([a-z_]+\.[a-z_0-9]+)", KNOB_', table))
    assert len(cycled) == len(re.findall(r', KNOB_[A-Z]+,', table)) > 0, 'a knob row this test does not read'
    hot = profile_policy('PORT_PROFILE_HOT')
    assert 'display.render_scale' in hot
    textures = set(re.findall(r'config_boolean\("([a-z_]+\.[a-z_0-9]+)"\)',
                              source.region('port/linux/src/xbox_textures.c', 'texture-live-settings')))
    assert textures == {'display.upscaled_textures'}
    for name in sorted(cycled | hot | textures):
        assert name in settings, name
        assert settings[name].get('x-live') is not False, name
        assert not deferred_wording(settings[name]), (name, deferred_wording(settings[name]))
