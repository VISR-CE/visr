"""Asset-free framing schema and converter regressions (collected by ci_test.py)."""
import copy
import json
import math
from pathlib import Path
import subprocess
from probekit import cc, source
import sys

import pytest
import map_framing as framing

CAMERA = '1 2 3\n1 0 0\n0 0 1\n1.12\n'


def good():
    return framing.import_camera('stock:example', CAMERA)


def test_rolled_up_validates():
    data = good()
    shot = data['maps']['stock:example']['shots'][0]
    shot['forward'] = [1, 0, 0]
    shot['up'] = [0, -math.sin(0.5), math.cos(0.5)]
    assert framing.validate(data) == []


def test_source():
    assert framing.validate(json.loads((Path(__file__).resolve().parents[1] / 'port/assets/map-framings.json').read_text())) == []


@pytest.mark.parametrize('field,value', [
    ('position', [1, 2]), ('position', [float('nan'), 0, 0]),
    ('forward', [2, 0, 0]), ('up', [1, 0, 0]), ('up', [0, 0, float('inf')]),
    ('fov', 0.19), ('fov', 2.61), ('fov', True), ('fov', float('inf')),
    ('bsp', -1), ('bsp', 0.5), ('bsp', True),
    ('focus', [-0.1, 0.5]), ('focus', [0, 1.1]), ('focus', [0]),
    ('safe', [0.8, 0, 0.2, 1]), ('safe', [0, 1, 1, 0]),
    ('safe', [0, 0, 1.1, 1]), ('safe', [0, 0, 1]),
    ('settle_ticks', -1), ('settle_ticks', 601), ('settle_ticks', True),
    ('scene', {'ai': 'hide', 'variant': 'slayer'}),
    ('scene', {'ai': 'keep', 'variant': 2}), ('scene', None),
])
def test_bad_shot(field, value):
    data = good()
    data['maps']['stock:example']['shots'][0][field] = value
    errors = framing.validate(data)
    assert errors and any(f'.{field}' in e for e in errors)


@pytest.mark.parametrize('key', ['example', 'stock:Example', 'stock:../bad', 'blake2b:' + 'a'*63, 'blake2b:' + 'g'*64])
def test_bad_key(key):
    data = good()
    data['maps'][key] = data['maps'].pop('stock:example')
    assert framing.validate(data)


@pytest.mark.parametrize('revision', [0, -1, True, 1.5, None])
def test_bad_revision(revision):
    data = good()
    data['maps']['stock:example']['revision'] = revision
    assert '.revision' in framing.validate(data)[0]


@pytest.mark.parametrize('count', [0, 9])
def test_shot_count(count):
    data = good()
    entry = data['maps']['stock:example']
    entry['shots'] *= count
    assert framing.validate(data)


@pytest.mark.parametrize('value', [None, [], {}, {'schema': True, 'maps': {}}, {'schema': 3, 'maps': {}}])
def test_shape(value):
    assert framing.validate(value)


def test_missing_fields_and_multiple_errors():
    data = good()
    data['maps']['stock:example']['shots'] = [{}]
    errors = framing.validate(data)
    assert len(errors) == 9
    assert all(e.startswith('$.maps["stock:example"].shots[0].') for e in errors)


def test_boundaries():
    for fov in [0.2, 2.6]:
        data = good()
        shot = data['maps']['stock:example']['shots'][0]
        shot.update(fov=fov, bsp=1, settle_ticks=600, focus=[0, 1], safe=[0, 0, 1, 1], scene={'ai': 'keep', 'variant': ''})
        shot['forward'] = [1.0005, 0, 0]
        assert not framing.validate(data)
    assert not framing.validate(framing.import_camera('blake2b:' + 'a'*64, CAMERA))
    assert not framing.validate(framing.import_camera('blake2b:' + 'A'*64, CAMERA))


def test_merge_and_stability():
    first = good()
    newer = copy.deepcopy(first)
    newer['maps']['stock:example']['revision'] = 2
    for fragment in [first, {**newer, 'maps': {'stock:example': {**newer['maps']['stock:example'], 'revision': 1}}}]:
        with pytest.raises(ValueError, match='revision'):
            framing.merge(first, [fragment])
    assert framing.merge(first, [newer]) == newer
    assert framing.merge(newer, [first], force=True) == first
    assert first['maps']['stock:example']['revision'] == 1
    two = framing.import_camera('stock:another', CAMERA)
    a = framing.merge(first, [two])
    b = framing.merge(two, [first])
    assert framing.stable(a) == framing.stable(b)
    assert framing.stable(a).endswith('\n')


@pytest.mark.parametrize('kind', ['visr', 'halopc', 'h1aek'])
def test_camera_round_trip(kind):
    data = framing.import_camera('stock:example', CAMERA, kind)
    shot = data['maps']['stock:example']['shots'][0]
    text = '\n'.join(' '.join(str(v) for v in shot[k]) for k in ['position', 'forward', 'up']) + '\n' + str(shot['fov'])
    assert framing.import_camera('stock:example', text, kind) == data
    assert framing.import_camera('stock:example', text, kind, 0.8)['maps']['stock:example']['shots'][0]['fov'] == 0.8
    with pytest.raises(ValueError):
        framing.import_camera('stock:example', '1 2 3')


def test_cli(tmp_path, capsys):
    source = tmp_path / 'source.json'
    source.write_text(framing.stable(good()))
    fragment = tmp_path / 'fragment.json'
    fragment.write_text(source.read_text())
    assert framing.main(['merge', '--into', str(source), str(fragment)]) == 1
    assert framing.main(['merge', '--force', '--into', str(source), str(fragment)]) == 0
    assert framing.main(['validate', str(source)]) == 0
    source.write_text('{"schema": 0, "maps": null}')
    assert framing.main(['validate', str(source)]) == 1
    assert '$.schema' in capsys.readouterr().err


@pytest.fixture(scope='module')
def native_probe(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp('native-framing')
    root = Path(__file__).resolve().parents[1]
    executable = tmp_path / 'photo-probe'
    cc.build([root / 'port/ios/tests/photo_framing_probe.c', root / 'port/linux/game/photo_framing.c'],
             output=executable, std='c99', extra_warnings=True, includes=[root / 'port/linux/game'], port_stubs=True)
    return executable


def test_native_probe(tmp_path, native_probe):
    executable = native_probe
    fragment = tmp_path / 'native.json'
    subprocess.run([str(executable), str(fragment)], check=True)
    data = json.loads(fragment.read_text())
    assert not framing.validate(data)
    assert data['maps']['stock:example']['revision'] == 2


@pytest.mark.parametrize('field,value', [
    ('position', [1, 2]), ('position', [float('nan'), 0, 0]),
    ('forward', [2, 0, 0]), ('up', [1, 0, 0]),
    ('fov', 0.19), ('fov', 2.61), ('fov', True),
    ('bsp', -1), ('bsp', 0.5), ('bsp', True),
    ('focus', [-0.1, 0.5]), ('safe', [0.8, 0, 0.2, 1]),
    ('settle_ticks', 601), ('scene', {'ai': 'hide', 'variant': 'slayer'}),
])
def test_native_rejects_bad_shot(tmp_path, native_probe, field, value):
    data = good()
    data['maps']['stock:example']['shots'][0][field] = value
    path = tmp_path / 'invalid.json'
    path.write_text(json.dumps(data))
    assert subprocess.run([str(native_probe), '--read', str(path), 'stock:example']).returncode == 1


@pytest.mark.parametrize('text', ['{}', '{', '[]', '{"schema":1,"maps":{}}',
    '{"schema":1,"schema":1,"maps":{}}', '{"schema":NaN}', '{} trailing'])
def test_native_rejects_malformed(tmp_path, native_probe, text):
    path = tmp_path / 'invalid.json'
    path.write_text(text)
    assert subprocess.run([str(native_probe), '--read', str(path), 'stock:example']).returncode == 1


def test_extra_nonfinite_number():
    data = good()
    data['extra'] = [float('inf')]
    assert '$["extra"][0]' in framing.validate(data)[0]


def test_finite_integer_overflow():
    data = good()
    data['maps']['stock:example']['shots'][0]['position'][0] = 10**400
    assert framing.validate(data)


def mp_scene():
    return dict(teams=True, weapon_set=0, vehicle_set=0, starting_equipment='map',
                no_shields=False, always_invisible=False, infinite_grenades=False,
                vehicle_sets=[254, 255], vehicle_counts=[[0]*6, [4]*6], loadout=1,
                primary_weapon=2, secondary_weapon=3, no_map_weapons=False, vehicle_respawn_time=60)


def mp_framing():
    data = good()
    scene = data['maps']['stock:example']['shots'][0]['scene']
    scene['mp'] = mp_scene()
    scene['moved_vehicles'] = [dict(tag='vehicles\\warthog\\warthog', position=[1, 2, 3], forward=[1, 0, 0], up=[0, 0, 1])]
    return data


def native_accepts(tmp_path, native_probe, data):
    path = tmp_path / 'mp.json'
    path.write_text(json.dumps(data))
    return subprocess.run([str(native_probe), '--read', str(path), 'stock:example']).returncode == 0


def test_mp_scene(tmp_path, native_probe):
    data = mp_framing()
    assert not framing.validate(data)
    assert native_accepts(tmp_path, native_probe, data)
    data['maps']['stock:example']['shots'][0]['scene']['moved_vehicles'] *= 16
    assert not framing.validate(data)
    assert native_accepts(tmp_path, native_probe, data)


@pytest.mark.parametrize('key,value', [
    ('vehicle_counts', [[5]*6, [0]*6]), ('vehicle_counts', [[0]*5, [0]*6]),
    ('vehicle_sets', [256, 0]), ('vehicle_sets', [True, 0]), ('vehicle_set', -1),
    ('teams', 1), ('no_map_weapons', 0), ('loadout', 2), ('weapon_set', 14),
    ('primary_weapon', 10), ('secondary_weapon', -1), ('vehicle_respawn_time', 32768),
    ('starting_equipment', 'other'), ('no_shields', None),
])
def test_bad_mp(tmp_path, native_probe, key, value):
    data = mp_framing()
    data['maps']['stock:example']['shots'][0]['scene']['mp'][key] = value
    assert framing.validate(data)
    assert not native_accepts(tmp_path, native_probe, data)


@pytest.mark.parametrize('key,value', [('forward', [2, 0, 0]), ('up', [1, 0, 0]),
    ('position', [float('inf'), 0, 0]), ('tag', ''), ('tag', 'x'*256), ('tag', 'a\n'), ('tag', 'é')])
def test_bad_moved_vehicle(tmp_path, native_probe, key, value):
    data = mp_framing()
    data['maps']['stock:example']['shots'][0]['scene']['moved_vehicles'][0][key] = value
    assert framing.validate(data)
    assert not native_accepts(tmp_path, native_probe, data)


def test_scene_limits_and_required_keys(tmp_path, native_probe):
    for key in mp_scene():
        data = mp_framing()
        del data['maps']['stock:example']['shots'][0]['scene']['mp'][key]
        assert framing.validate(data)
        assert not native_accepts(tmp_path, native_probe, data)
    data = mp_framing()
    data['maps']['stock:example']['shots'][0]['scene']['moved_vehicles'] *= 17
    assert framing.validate(data)
    assert not native_accepts(tmp_path, native_probe, data)


def test_schema_one_still_accepted(tmp_path, native_probe):
    data = good()
    data['schema'] = 1
    assert not framing.validate(data)
    assert native_accepts(tmp_path, native_probe, data)
    assert framing.merge(data, [])['schema'] == 2


def test_full_scene_capacity(tmp_path, native_probe):
    data = mp_framing()
    shot = data['maps']['stock:example']['shots'][0]
    vehicle = shot['scene']['moved_vehicles'][0]
    vehicle['tag'] = 'vehicles\\' + '\\'*246
    shot['scene']['moved_vehicles'] *= 16
    data['maps']['stock:example']['shots'] *= 8
    assert len(json.dumps(data)) > 65536
    assert not framing.validate(data)
    assert native_accepts(tmp_path, native_probe, data)


def test_native_rejects_duplicate_optional_scene(tmp_path, native_probe):
    data = mp_framing()
    path = tmp_path / 'duplicates.json'
    text = json.dumps(data).replace('"mp": {', '"mp": {}, "mp": {')
    path.write_text(text)
    assert subprocess.run([str(native_probe), '--read', str(path), 'stock:example']).returncode == 1


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / 'port/assets/map-framings.json'
STOCK_KEYS = {'stock:' + name for name in (
    'a10 a30 a50 b30 b40 c10 c20 c40 d20 d40 beavercreek bloodgulch boardingaction carousel chillout '
    'damnation hangemhigh longest prisoner putput ratrace sidewinder wizard').split()}
CURATED_KEYS = {'stock:' + name for name in (
    'a10 a30 a50 b30 b40 c20 c40 chillout d40 hangemhigh sidewinder wizard').split()}


def test_bundled_framings():
    data = json.loads(BUNDLE.read_text())
    assert not framing.validate(data)
    assert len(STOCK_KEYS) == 23
    assert set(data['maps']) == STOCK_KEYS
    assert CURATED_KEYS <= set(data['maps'])


def lookup(native_probe, fragment, bundle, key):
    result = subprocess.run([str(native_probe), '--lookup', str(fragment or ''), str(bundle or ''), key],
                            capture_output=True, text=True, check=True)
    return tuple(int(value) for value in result.stdout.split())


def test_lookup_order(tmp_path, native_probe):
    bundle = tmp_path / 'bundle.json'
    data = good()
    data['maps']['stock:example']['revision'] = 3
    bundle.write_text(json.dumps(data))
    fragment = tmp_path / 'fragment.json'
    assert lookup(native_probe, fragment, bundle, 'stock:example') == (2, 3)
    assert lookup(native_probe, fragment, bundle, 'stock:other') == (0, 0)
    assert lookup(native_probe, fragment, bundle, 'blake2b:' + 'a' * 64) == (0, 0)
    subprocess.run([str(native_probe), '--write-from', str(fragment), 'stock:example', '3'], check=True)
    assert json.loads(fragment.read_text())['maps']['stock:example']['revision'] == 4
    assert lookup(native_probe, fragment, bundle, 'stock:example') == (1, 4)
    assert lookup(native_probe, None, BUNDLE, 'stock:a10')[0] == 2
    # Class: a fragment the game refuses (damaged here) never leaves a map without its bundled framing, and the file
    # stays on disk untouched for the author
    fragment.write_text('{"schema": 2, "maps": ')
    assert lookup(native_probe, fragment, bundle, 'stock:example') == (2, 3)
    assert fragment.read_text() == '{"schema": 2, "maps": '


def test_bundled_shots_are_hand_poses():
    """Class: every shot shipped with the app is a hand pose (no source, or source "hand"); a solver pose must not
    ship, because bundled hand poses skip the leaf test."""
    for key, entry in json.loads(BUNDLE.read_text())['maps'].items():
        for shot in entry['shots']:
            assert shot.get('source', 'hand') == 'hand', key


def test_chiron_keeps_the_hand_pose():
    """Regression pin for Chiron TL34 (an instance pin, not a class test): a solver pose shipped in the bundle (bundled
    shots carry no source flag, so the hand-pose test above cannot see it) and was exempt from the leaf test. Revision 2 shipped a solver pose for Chiron TL34 that drew no level
    structure (a black map picture); revision 3 restored the hand pose. Pin it so a later bundle regeneration cannot
    replace it unnoticed. Whether a bundled position sits inside its BSP needs the map files, so the map-pictures seed
    run (renderer blank-picture floor, MAP_PICTURES_BLANK_MEAN) is the check for that."""
    entry = json.loads(BUNDLE.read_text())['maps']['stock:putput']
    assert entry['revision'] >= 3
    shot = entry['shots'][0]
    assert [round(v, 3) for v in shot['position']] == [13.483, -36.164, 1.41]
    assert round(shot['fov'], 4) == 1.4835


def test_bundled_hand_poses_skip_leaf_test(native_probe):
    """Class: no bundled hand pose can be refused by the leaf test (hand-placed cameras sometimes sit where the leaf
    lookup misreads them, for example inside scenery); every bundled key resolves with the leaf test off."""
    for key in json.loads(BUNDLE.read_text())['maps']:
        out = subprocess.run([str(native_probe), '--leaf-test', str(BUNDLE), key],
                             check=True, capture_output=True, text=True).stdout.split()
        assert out == ['2', '0'], key


def view_leaf(native_probe, position, forward, wall):
    args = [str(native_probe), '--view-leaf', *map(str, position), *map(str, forward), str(wall)]
    return int(subprocess.run(args, check=True, capture_output=True, text=True).stdout)


@pytest.mark.parametrize('position,forward,wall,leaf', [
    ((1, 0, 0), (1, 0, 0), 0.5, 7),      # in a leaf already: that leaf
    ((0, 0, 0), (1, 0, 0), 0.5, 7),      # in no leaf, a leaf half a unit ahead: the leaf it looks into
    ((0, 0, 0), (10, 0, 0), 0.9, 7),     # forward need not be normalized
    ((0, 0, 0), (10, 0, 0), 1.5, -1),    # ...and is normalized: the reach stays one unit, not ten
    ((0, 0, 0), (1, 0, 0), 1.2, -1),     # the nearest leaf is past the reach: refused
    ((0, 0, 0), (-1, 0, 0), 0.5, -1),    # a leaf behind the camera does not count
    ((0, 0, 0), (0, 0, 0), 0.5, -1),     # no view direction: refused
])
def test_view_leaf_seeds_open_sky_poses(native_probe, position, forward, wall, leaf):
    """Class: a camera in no leaf renders from the first leaf along its view ray within one unit, or is refused;
    it never falls back to whatever leaf the renderer used last (the Putput black picture)."""
    assert view_leaf(native_probe, position, forward, wall) == leaf


def test_leaf_rule_exempts_only_shipped_hand_poses(tmp_path, native_probe):
    """Class: the leaf test is skipped only for a shipped hand pose; a shipped solver pose and every local fragment
    keep it, and the bounds check applies to all of them."""
    bundle = tmp_path / 'bundle.json'
    bundle.write_text(fragment_at(-5.0, 'hand', 9))
    # the leaf floor at 0 would refuse z=-5, but a bundled hand pose skips the leaf test
    assert checked_lookup(native_probe, None, bundle, 0)[:3] == (2, 9, -5.0)
    # the bounds check still refuses it
    assert checked_lookup(native_probe, None, bundle, 0, bounds=-1)[:2] == (0, 0)
    bundle.write_text(fragment_at(-5.0, None, 9))
    assert checked_lookup(native_probe, None, bundle, 0)[:3] == (2, 9, -5.0)
    # negative control: a shipped solver pose keeps the leaf test
    bundle.write_text(fragment_at(-5.0, 'solver', 9))
    assert checked_lookup(native_probe, None, bundle, 0)[:2] == (0, 0)
    # a source this build does not know reads as solver, so it keeps the leaf test too
    bundle.write_text(fragment_at(-5.0, 'future', 9))
    assert checked_lookup(native_probe, None, bundle, 0)[:2] == (0, 0)
    bundle.write_text(fragment_at(10.0, 'future', 9))
    assert checked_lookup(native_probe, None, bundle, 0)[:3] == (2, 9, 10.0)
    # a local hand fragment keeps the leaf test too
    bundle.write_text(fragment_at(10.0, 'hand', 9))
    fragment = tmp_path / 'stock:example.json'
    fragment.write_text(fragment_at(-5.0, 'hand', 3))
    assert checked_lookup(native_probe, fragment, bundle, 0)[:3] == (2, 9, 10.0)


def test_candidate_never_resolves_until_chosen(tmp_path, native_probe):
    """Class: what the game resolves for a map is only ever the active fragment, and a solved candidate beside it
    changes that only when the author makes it active (load it, then save)."""
    key = 'stock:example'
    bundle = tmp_path / 'bundle.json'
    data = good()
    data['maps'][key]['revision'] = 9
    bundle.write_text(json.dumps(data))
    active = tmp_path / 'stock:example.json'
    candidate = tmp_path / 'stock:example.solved.json'
    hand = good()
    hand['maps'][key]['revision'] = 2
    active.write_text(json.dumps(hand))
    solved = good()
    solved['maps'][key]['revision'] = 7
    candidate.write_text(json.dumps(solved))
    assert lookup(native_probe, active, bundle, key) == (1, 2)
    # no active fragment: the candidate is still not a source
    active.unlink()
    assert lookup(native_probe, active, bundle, key) == (2, 9)
    # choosing it is making it the active fragment
    active.write_text(candidate.read_text())
    assert lookup(native_probe, active, bundle, key) == (1, 7)
    # a photo-mode save records provenance and continues the revision
    subprocess.run([str(native_probe), '--write-from', str(active), key, '7'], check=True)
    assert json.loads(active.read_text())['maps'][key]['shots'][0]['source'] == 'hand'
    assert lookup(native_probe, active, bundle, key) == (1, 8)


def test_bundled_framings_resolve_through_game_lookup(native_probe):
    """Every built-in map resolves to its bundled framing (not the automatic camera) via the game's resolver."""
    root = Path(__file__).resolve().parents[1]
    bundle = root / 'port/assets/map-framings.json'
    maps = json.loads(bundle.read_text())['maps']
    for key in ('stock:c10', 'stock:d20', 'stock:beavercreek', 'stock:bloodgulch',
                'stock:boardingaction', 'stock:carousel'):
        assert key in maps
    for key, entry in maps.items():
        out = subprocess.run([str(native_probe), '--lookup', '', str(bundle), key],
                             check=True, capture_output=True, text=True).stdout.split()
        assert int(out[0]) == 2, key  # PHOTO_FRAMING_BUNDLED
        assert int(out[1]) == entry['revision'], key


def test_bundled_bloodgulch_keeps_moved_warthog():
    bundle = Path(__file__).resolve().parent.parent / 'port' / 'assets' / 'map-framings.json'
    data = json.loads(bundle.read_text())
    scene = data['maps']['stock:bloodgulch']['shots'][0]['scene']
    assert scene['variant'] == 'slayer'
    moved = scene['moved_vehicles']
    assert any(v['tag'].endswith('warthog') for v in moved)


def fragment_at(z, source=None, revision=1):
    data = good()
    entry = data['maps']['stock:example']
    entry['revision'] = revision
    entry['shots'][0]['position'][2] = z
    if source is None:
        entry['shots'][0].pop('source', None)
    else:
        entry['shots'][0]['source'] = source
    return json.dumps(data)


def run_saves(native_probe, folder, steps, backup=True):
    """Each step is (text, stamp): the photo-mode save of text over the active fragment, after its backup."""
    active = folder / 'stock:example.json'
    for text, stamp in steps:
        if backup and active.exists():
            subprocess.run([str(native_probe), '--backup', str(active), 'stock:example', stamp], check=True)
        active.write_text(text)


def hand_poses_kept(folder, steps):
    kept = {path.read_text() for path in folder.iterdir()}
    return all(text in kept for text, _ in steps if json.loads(text)['maps']['stock:example']['shots'][0].get('source', 'hand') == 'hand')


def test_save_never_loses_a_hand_pose(tmp_path, native_probe):
    """Class: a photo-mode save over the active fragment never loses a hand pose, whatever mix of hand and solver
    poses came before it (a missing source counts as hand)."""
    steps = [(fragment_at(1.0, None, 1), '20261208-000001'), (fragment_at(2.0, 'solver', 2), '20261208-000002'),
             (fragment_at(3.0, 'hand', 3), '20261208-000003'), (fragment_at(4.0, 'solver', 4), '20261208-000004'),
             (fragment_at(5.0, 'hand', 5), '20261208-000005'), (fragment_at(6.0, 'hand', 6), '20261208-000006')]
    saved = tmp_path / 'saved'
    saved.mkdir()
    run_saves(native_probe, saved, steps)
    assert hand_poses_kept(saved, steps)
    hand = json.loads((saved / 'stock:example.hand.json').read_text())
    assert hand['maps']['stock:example']['shots'][0]['position'][2] == 5.0
    # solver poses are kept too, under their stamp
    assert (saved / 'stock:example.20261208-000003.json').exists()
    # negative control: without the backup the same saves lose hand poses, and the check sees it
    unsaved = tmp_path / 'unsaved'
    unsaved.mkdir()
    run_saves(native_probe, unsaved, steps, backup=False)
    assert not hand_poses_kept(unsaved, steps)


def test_backup_refuses_damaged_or_bad_stamp(tmp_path, native_probe):
    active = tmp_path / 'stock:example.json'
    assert subprocess.run([str(native_probe), '--backup', str(active), 'stock:example', 'x']).returncode == 0
    active.write_text('{"schema": 2')
    assert subprocess.run([str(native_probe), '--backup', str(active), 'stock:example', 'x']).returncode == 1
    active.write_text(fragment_at(1.0, 'hand'))
    assert subprocess.run([str(native_probe), '--backup', str(active), 'stock:example', 'a/b']).returncode == 1
    assert not (tmp_path / 'stock:example.hand.json').exists()


def test_backup_never_overwrites_an_aside_file(tmp_path, native_probe):
    """Class: two backups in the same second keep both poses; a backup never overwrites a file set aside earlier."""
    active = tmp_path / 'stock:example.json'
    first, second = fragment_at(1.0, 'solver', 1), fragment_at(2.0, 'solver', 2)
    for text in (first, second):
        active.write_text(text)
        subprocess.run([str(native_probe), '--backup', str(active), 'stock:example', '20261209-000001'], check=True)
    kept = {path.read_text() for path in tmp_path.iterdir() if path != active}
    assert first in kept and second in kept


def checked_lookup(native_probe, fragment, bundle, floor, bounds=None):
    extra = [] if bounds is None else [str(bounds)]
    result = subprocess.run([str(native_probe), '--lookup-refuse-below', str(fragment or ''), str(bundle or ''),
                             'stock:example', str(floor)] + extra, capture_output=True, text=True, check=True)
    source, revision, z = result.stdout.split()
    return int(source), int(revision), float(z), result.stderr


def test_refused_local_fragment_falls_back_to_bundle(tmp_path, native_probe):
    """Class: a local fragment that is damaged or puts the camera outside the map never reaches the camera; the map
    gets its bundled framing instead of the automatic camera, and the refusal is reported."""
    bundle = tmp_path / 'bundle.json'
    bundle.write_text(fragment_at(10.0, 'hand', 9))
    fragment = tmp_path / 'stock:example.json'
    fragment.write_text(fragment_at(-5.0, 'solver', 3))
    # negative control: a fragment inside the map wins over the bundle, with nothing reported
    assert checked_lookup(native_probe, fragment, bundle, -100)[:3] == (1, 3, -5.0)
    assert checked_lookup(native_probe, fragment, bundle, -100)[3] == ''
    source, revision, z, report = checked_lookup(native_probe, fragment, bundle, 0)
    assert (source, revision, z) == (2, 9, 10.0)
    assert 'outside the map' in report
    fragment.write_text('{"schema": 2, "maps": ')
    source, revision, z, report = checked_lookup(native_probe, fragment, bundle, 0)
    assert (source, revision, z) == (2, 9, 10.0)
    assert 'damaged' in report
    # a refused bundled framing gives the automatic camera, never a pose outside the map
    assert checked_lookup(native_probe, None, bundle, 20, bounds=20)[:2] == (0, 0)
    # the author's file is left as it was
    assert fragment.read_text() == '{"schema": 2, "maps": '


def test_player_rendering_keeps_the_stale_leaf():
    """Class: render.leaf_index carries the last leaf the camera was in, and a camera in no leaf reuses it. Play depends
    on that (a10's opening camera sits in no leaf), so map load and bsp switches must not reset it."""
    for path, name in (('source/render/render.c', 'render_initialize_for_new_map'),
                       ('source/scenario/scenario.c', 'scenario_switch_structure_bsp')):
        assert not source.reach_contains(path, name, 'leaf_index', depth=1), (path, name)


def test_capture_path_seeds_the_camera_leaf():
    """Class: a map-picture or photo-mode capture seeds the renderer's leaf from the camera's view, after placing the
    camera and after switching back to the capture bsp, so an open-sky pose never reuses a stale leaf."""
    path = 'port/linux/game/photo_mode.c'
    source.assert_reaches(path, 'seed_capture_leaf', 'photo_framing_view_leaf', depth=0)
    source.assert_reaches(path, 'seed_capture_leaf', 'leaf_index', depth=0)
    for caller in ('photo_mode_update', 'clear_level_start_effects'):
        assert 'seed_capture_leaf' in source.called_names(source.body(path, caller)), caller


def test_refused_framings_record_the_attempt_once():
    """Class: a refused render records its attempt so the next launch does not retry it; the record is written only by
    the refuse paths, and a blank automatic render is refused (skipped) like a blank curated one."""
    path = 'port/linux/src/map_pictures_render.c'
    text = (ROOT / path).read_text()
    callers = [line for line in text.splitlines() if 'attempt_write(' in line and 'static' not in line]
    assert len(callers) == 2, callers
    assert source.reach_contains(path, 'refuse_saved_framing', 'attempt_write(', depth=1)
    assert source.reach_contains(path, 'skip_map', 'attempt_write(', depth=1)
    assert 'the automatic camera drew a blank picture' in text


def test_photo_mode_end_clears_the_notice():
    assert source.reach_contains('port/linux/game/photo_mode.c', 'photo_mode_end', 'notice', depth=1)


# the game's build of photo_framing.c: its fopen puts the data folder before every path (port/linux/include/stdio.h),
# and the host's answer is a path of the host's own
GAME_BUILD_PROBE = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
static const char *feed_file, *data_folder;
static FILE *halo_linux_fopen(const char *path, const char *mode)
{
    char host_path[2048];
    snprintf(host_path, sizeof(host_path), "%s/%s", data_folder, path);
    return fopen(host_path, mode);
}
FILE *halo_host_fopen(const char *path, const char *mode) { return fopen(path, mode); }
int host_map_framings_feed_path(const char *key, char *path, unsigned int size) /* fake: answers with the probe's own feed file */
{
    (void)key;
    return snprintf(path, size, "%s", feed_file) < (int)size;
}
#define HALO_ILP32
#define fopen halo_linux_fopen
#include "photo_framing.c"
#undef fopen
void photo_framing_report(const char *message) { (void)message; }
int main(int argc, char **argv)
{
    struct photo_shot shot;
    int revision = 0;
    assert(argc == 4);
    data_folder = argv[1]; feed_file = argv[2];
    printf("%d %d\n", photo_framing_feed_lookup(argv[3], &shot, &revision), revision);
    return 0;
}
'''


def test_the_game_reads_a_downloaded_framing_at_the_path_the_host_gives(tmp_path):
    root = Path(__file__).resolve().parents[1]
    key = 'blake2b:' + 'a' * 64
    data = good()
    data['maps'] = {key: data['maps']['stock:example']}
    feed = tmp_path / 'packs' / 'map-framings.json'
    feed.parent.mkdir()
    feed.write_text(framing.stable(data))
    (tmp_path / 'data').mkdir()
    probe = tmp_path / 'game_build.c'
    probe.write_text(GAME_BUILD_PROBE)
    executable = cc.build([probe], output=tmp_path / 'game-build', includes=[root / 'port/linux/game'])
    result = subprocess.run([str(executable), str(tmp_path / 'data'), str(feed), key], capture_output=True, text=True, check=True)
    assert result.stdout.split()[0] == '1' and int(result.stdout.split()[1]) >= 1
