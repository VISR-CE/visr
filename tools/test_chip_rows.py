"""Chip rows (LAYOUTS.md "chip row"; spec 2026-12-05 chip tabs): one component for the server browser and the map pickers.

Bug class: a component built privately for one screen (the browser's chips: art named for each chip, positions written
by hand, a caption special-cased by name) that the next screen copies instead of sharing. Everything here is read from
tools/menu_geometry.py, the art on disk and the shipped menu files:

- a chip's width is its widest caption, with its widest count, plus the padding, so no caption is clipped;
- the members of a row lie left to right without overlapping, the groups' gap wider than the chips' gap;
- art is drawn for every width the rows use, five frames each, and is named for its width, never for a screen;
- every chip bitmap the menus declare has the five frames at its width, and every chip the menus place uses one;
- every chip row of every screen draws the one chip: the shared art by width and place, one height, one pair of
  captions, one frame rule and one focus rule, with no look for a screen to choose (the last five tests)."""
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import menu_geometry as g
import menu_png
import menu_text_metrics
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parent.parent
MENUS = ROOT / 'port/assets/menus'
ART = MENUS / 'xbox/art/chips'


def test_chip_width_fits_its_widest_caption():
    for _, caption, max_count in g.CHIP_MEMBERS:
        width = g.chip_width(caption, max_count)
        text = caption if max_count is None else f'{caption} {max_count}'
        assert width % 2 == 0
        assert width >= menu_text_metrics.text_width(g.CHIP_FONT, text) + 2 * g.CHIP_PADDING, caption
        need = menu_text_metrics.text_width(g.CHIP_FONT, text)
        if max_count is not None:
            # (a counted chip also holds its caption alone and its count's box side by side)
            caption_x, caption_width, count_x, count_width = g.chip_parts(caption, max_count, width)
            # (they fit inside the width the caption and its largest count measure, so the box never widens the chip)
            assert g.CHIP_COUNT_PAD <= caption_x and caption_x + caption_width <= count_x, caption
            assert count_x + count_width <= width - g.CHIP_COUNT_PAD, caption
        assert width < need + 2 * g.CHIP_PADDING + 2, caption


def test_a_group_is_one_segmented_control_and_groups_stand_apart():
    """Bug class: two groups that read as four buttons of one set. A group's chips touch, its first and
    last draw the group's outer ends (solo, left, mid, right), groups stand CHIP_GROUP_GAP apart at least, and the
    last group ends at the row's right end (before the actions)."""
    for groups, actions, x, right in g.CHIP_ROWS:
        places = g.chip_places(x, groups, actions, right)
        tabs = [p for p in places if p[5] is not None]
        for left, after in zip(places, places[1:]):
            gap = after[3] - (left[3] + left[4])
            if left[5] is not None and left[5] == after[5]:
                assert gap == 0, ('a group touches', left, after)
            else:
                assert gap >= g.CHIP_GROUP_GAP, ('groups stand apart', left, after)
        for group in {p[5] for p in tabs}:
            members = [p for p in tabs if p[5] == group]
            expected = [g.chip_position(i, len(members)) for i in range(len(members))]
            assert [p[6] for p in members] == expected
        assert all(p[6] == 'solo' for p in places if p[5] is None)
        if actions:
            assert places[-1][3] + places[-1][4] == right
        if len(groups) > 1:
            end = (places[-len(actions)][3] - g.CHIP_GROUP_GAP) if actions else right
            assert tabs[-1][3] + tabs[-1][4] == end, 'the last group at the right end'
        assert all(p[3] >= x for p in places) and all(p[3] + p[4] <= right for p in places)


def test_art_for_every_width_and_place_with_five_frames():
    arts = g.chip_arts()
    for width, position in arts:
        for index in range(g.CHIP_FRAMES):
            path = ART / f'chip_{width}_{position}__{index}.png'
            assert path.is_file(), path
            assert menu_png.size(str(path)) == (width * 4, g.CHIP_HEIGHT * 4), path
    made = {tuple(path.stem.split('__')[0].split('_')[1:]) for path in ART.glob('chip_*__*.png')}
    assert made == {(str(w), p) for w, p in arts}, 'art for a chip no row uses'
    assert not list(ART.glob('chip_divider*')), 'no art for the dividers of the retired "divided" style'


def test_focus_is_the_outline_and_selection_the_fill():
    """The outline means focus, as on a menu row; the fill (and the white caption) means selected. So the
    focused frames differ from the unfocused ones, and the selected frames from the unselected ones, at every place."""
    for width, position in g.chip_arts():
        frames = [(ART / f'chip_{width}_{position}__{i}.png').read_bytes() for i in range(g.CHIP_FRAMES)]
        assert len(set(frames[:4])) == 4, (width, position, 'rest, selected, focused and both all differ')
        assert position != 'solo' or frames[g.CHIP_FRAME_DISABLED] != frames[0], (width, 'a lone disabled chip is grayed')


def roots():
    for path in sorted((MENUS / 'xbox').glob('*.xml')):
        yield ET.parse(path).getroot()


def test_chip_bitmaps_and_chips_agree():
    bitmaps = {b.get('name'): b for root in roots() for b in root.iter('bitmap')
               if b.get('name', '').startswith('xbox/chips/')}
    assert set(bitmaps) == {f'xbox/chips/chip_{w}_{p}' for w, p in g.chip_arts()}
    for name, bitmap in bitmaps.items():
        width = int(name.split('_')[1])
        frames = bitmap.findall('frame')
        assert len(frames) == g.CHIP_FRAMES, name
        assert all((f.get('width'), f.get('height')) == (str(width), str(g.CHIP_HEIGHT)) for f in frames), name
    for root in roots():
        for element in root.iter('widget'):
            if element.get('chip'):
                assert element.get('bitmap', '').startswith(f"xbox/chips/chip_{element.get('width')}_"), element.get('name')


def test_the_chip_rows_rules(tmp_path=None):
    """port/ios/tests/menu_chip_row_probe.c: stepping over disabled members and dead groups at the start, the middle
    and the end, entering, choosing, settling and the invariants, over the browser's and the map pickers' rows"""
    import subprocess
    import tempfile

    from probekit import cc

    with tempfile.TemporaryDirectory() as scratch:
        binary = Path(tmp_path or scratch) / 'menu-chip-row-probe'
        cc.build([ROOT / 'port/ios/tests/menu_chip_row_probe.c'], output=binary,
                 includes=[ROOT / 'port/runtime/include'], extra_warnings=True, sanitize=True, options=['-O2'])
        subprocess.run([str(binary)], check=True)



def test_the_map_screens_tabs_follow_each_entry(tmp_path=None):
    """port/ios/tests/menu_map_tabs_probe.c: the Map screen's tabs from every entry, with 0, 1 and 9 custom maps"""
    import subprocess
    import tempfile

    from probekit import cc

    with tempfile.TemporaryDirectory() as scratch:
        binary = Path(tmp_path or scratch) / 'menu-map-tabs-probe'
        cc.build([ROOT / 'port/ios/tests/menu_map_tabs_probe.c'], output=binary,
                 includes=[ROOT / 'port/runtime/include'], extra_warnings=True, sanitize=True, options=['-O2'])
        subprocess.run([str(binary)], check=True)


def test_the_menus_apply_the_chip_rules():
    """The menus' code answers the engine and the row's events through halo_ui_chip_row.h, not rules of its own."""
    from probekit import source

    functions = ROOT / 'port/linux/game/menu_functions.c'
    for function, rule in (('ui_widget_port_focus_passes_over', 'halo_ui_chip_passes_over('),
                           ('chip_select', 'halo_ui_chip_select('), ('chip_row_enter', 'halo_ui_chip_enter_group('),
                           ('chip_row_update', 'halo_ui_chip_frame('), ('chip_row_update', 'halo_ui_chip_row_valid(')):
        source.assert_reaches(functions, function, rule, depth=0)



def chip_rows():
    """Every chip row the menu files declare: (file, row, members with their places), members left to right."""
    rows = []
    for path in sorted((MENUS / 'xbox').glob('*.xml')):
        root = ET.parse(path).getroot()
        widgets = {w.get('name'): w for w in root.iter('widget')}
        for row in widgets.values():
            if row.get('chip_row') is None:
                continue
            members = [(widgets[c.get('widget')], int(c.get('x')), int(c.get('y'))) for c in row.findall('child')]
            rows.append((path.name, row, members))
    return rows


def test_every_chip_row_is_whole():
    """chip_row= implies the tabs flag; every member says what it is, is as wide as its widest caption (with its widest
    count) measures, uses the art of its width, and has its caption in the catalog; groups come before actions."""
    catalog = (ROOT / 'port/assets/strings/en.toml').read_text()
    rows = chip_rows()
    assert rows, 'no chip row in the menus'
    declared = {leaf: max_count for leaf, (_, max_count) in declared_members().items()}
    for name, row, members in rows:
        assert 'left_right_tabs_items' in row.get('flags', '').split(), (name, row.get('name'))
        assert row.get('type') == 'column_list', row.get('name')
        kinds = [member.get('chip') for member, _, _ in members]
        assert all(kinds), (row.get('name'), kinds)
        assert kinds == sorted(kinds, key=lambda kind: (kind == 'action', kind)), ('tabs by group, then actions', kinds)
        for member, _, _ in members:
            caption = member.get('text')
            assert caption and member.get('text_id') and f'"{caption}"' in catalog, member.get('name')
            leaf = member.get('name').rsplit('/', 1)[-1]
            assert leaf in declared, leaf
            assert int(member.get('width')) == g.chip_width(caption, declared[leaf]), member.get('name')
            assert member.get('bitmap', '').startswith(f"xbox/chips/chip_{member.get('width')}_"), member.get('name')


def chip_row_gaps(root, row):
    """The gap between the title's rule and a chip row's art, and between its chips and its content (the widget
    chip_row= names), in screen units. Each widget's place counts: its own top, where its parent places it, and its
    children's y."""
    widgets = {w.get('name'): w for w in root.iter('widget')}
    placed = {c.get('widget'): int(c.get('y', 0)) for w in widgets.values() for c in w.findall('child')}

    def top(name):
        return int(widgets[name].get('top', 0)) + placed.get(name, 0)

    content = widgets[row.get('chip_row')]
    members = [(widgets[c.get('widget')], int(c.get('y', 0))) for c in row.findall('child')]
    tops = {top(row.get('name')) + y for _, y in members}
    bottoms = {top(row.get('name')) + y + int(member.get('height')) for member, y in members}
    assert len(tops) == 1 and len(bottoms) == 1, (row.get('name'), 'the chips are one row', tops, bottoms)
    above = tops.pop() + g.CHIP_ART_TOP - g.TITLE_RULE_Y
    below = top(content.get('name')) + min(int(c.get('y', 0)) + int(widgets[c.get('widget')].get('top', 0))
                                          for c in content.findall('child')) - bottoms.pop()
    return above, below


def test_every_chip_row_has_the_same_gap_above_it_as_below_it():
    """Bug class: each screen placing its chip row and its content by its own numbers, so the gap under the tabs differs
    from the gap over them and from the next screen's. On every screen with a chip row the chips' art starts
    CHIP_ROW_MARGIN under the title's rule and the row's content (the widget chip_row= names) starts CHIP_ROW_MARGIN under
    the chips, whose tap areas end where their art does."""
    rows = chip_rows()
    assert rows, 'no chip row in the menus'
    assert g.CHIP_ROW_MARGIN > 0
    for name, row, _ in rows:
        root = ET.parse(MENUS / 'xbox' / name).getroot()
        assert chip_row_gaps(root, row) == (g.CHIP_ROW_MARGIN, g.CHIP_ROW_MARGIN), name


def test_chip_row_gap_check_catches_a_moved_row_or_content():
    """Negative control: the gap check above fails when a screen moves its chip row or its content by its own top."""
    name, row, _ = chip_rows()[0]
    for moved in ('row', 'content'):
        root = ET.parse(MENUS / 'xbox' / name).getroot()
        target = row.get('name') if moved == 'row' else row.get('chip_row')
        widget = next(w for w in root.iter('widget') if w.get('name') == target)
        widget.set('top', str(int(widget.get('top', 0)) + 4))
        copy = next(w for w in root.iter('widget') if w.get('name') == row.get('name'))
        assert chip_row_gaps(root, copy) != (g.CHIP_ROW_MARGIN, g.CHIP_ROW_MARGIN), moved


def test_chip_tap_areas_are_apart_and_large_enough():
    """Neighbors' tap areas do not overlap, and each is at least DROPDOWN_PITCH units each way (menu_geometry: 44 pt
    on the smallest iPhone in landscape at the minimum menu scale)."""
    for name, row, members in chip_rows():
        boxes = sorted((x, x + int(member.get('width')), y, y + int(member.get('height'))) for member, x, y in members)
        for box in boxes:
            assert box[1] - box[0] >= g.DROPDOWN_PITCH and box[3] - box[2] >= g.DROPDOWN_PITCH, (row.get('name'), box)
        for left, right in zip(boxes, boxes[1:]):
            assert left[1] <= right[0] or left[3] <= right[2] or right[3] <= left[2], (row.get('name'), left, right)


def test_no_chip_or_panel_is_found_by_name():
    """Bug class: the browser found its chips, its detail panel and the map pickers their chooser by name. The menus'
    code finds them by the menus' data (chip_row=, chip=, panel=): no chip row's, member's or panel's name appears in
    it as a string."""
    from probekit import source

    text = source.mask(source.read(ROOT / 'port/linux/game/menu_functions.c'), strings=False)
    names = {'browser_detail'}
    for _, row, members in chip_rows():
        names.add(row.get('name').rsplit('/', 1)[-1])
        names.update(member.get('name').rsplit('/', 1)[-1] for member, _, _ in members)
    names.update(leaf for leaf, _, _ in g.CHIP_MEMBERS)
    for name in sorted(names):
        assert f'"{name}"' not in text, name


def test_plain_chip_widths_are_unchanged():
    """The browser's chips keep their widths: a counted chip measures its caption and its largest count, and the
    count's box fits inside that width, never widening it."""
    widths = {}
    for _, row, members in chip_rows():
        widths.update((member.get('name').rsplit('/', 1)[-1], int(member.get('width'))) for member, _, _ in members)
    assert {leaf: widths[leaf] for leaf in ('browser_chip_all', 'browser_chip_multiplayer', 'browser_chip_coop')} == \
        {'browser_chip_all': 78, 'browser_chip_multiplayer': 150, 'browser_chip_coop': 96}


def test_chip_parts_are_found_by_role():
    """Bug class: code that finds a chip's parts by their order among its children, so adding or reordering a part
    shows the wrong one. Every chip part carries its chip_part role, and the engine looks parts up by role
    (chip_part_of), never by walking sibling links."""
    import re
    from probekit import source

    for _, row, members in chip_rows():
        widgets = {}
        for root in roots():
            widgets.update((w.get('name'), w) for w in root.iter('widget'))
        for member, _, _ in members:
            for link in member.iter('child'):
                part = widgets[link.get('widget')]
                assert part.get('chip_part'), part.get('name')
                for inner in part.findall('child'):
                    assert widgets[inner.get('widget')].get('chip_part'), inner.get('widget')
    path = ROOT / 'port/linux/game/menu_functions.c'
    source.assert_reaches(path, 'chip_row_update', 'chip_part_of(', depth=0)
    body = source.reach(path, 'chip_row_update', depth=0)['chip_row_update']
    # the row's members are walked in order (their order is the tabs' order); a member's parts are looked up by role
    walked = set(re.findall(r'(\w+)\s*->\s*(?:next|child)\b', body))
    assert walked <= {'row', 'member'}, ('chip parts found by position', walked)


# ---------- one chip style: no screen draws a chip its own way

def chip_look(member, widgets):
    """What a chip looks like apart from its size, caption and place: its attributes' names, its height, and its
    children (the two captions) with everything but their names and widths."""
    own = {'name', 'width', 'bitmap', 'chip', 'text', 'text_id'}
    children = []
    for link in member.findall('child'):
        part = widgets[link.get('widget')]
        if part.get('chip_part') not in ('caption', 'caption_selected'):
            continue
        suffix = part.get('name')[len(member.get('name')):]
        children.append((suffix, link.get('x'), link.get('y'),
                         tuple(sorted((k, v) for k, v in part.attrib.items() if k not in ('name', 'width', 'text_id')))))
    return (tuple(sorted(set(member.attrib) - own)), member.get('height'), tuple(children),
            tuple(sorted(h.get('event') for h in member.findall('on'))))


def declared_members():
    """Every chip row's members as menu_geometry declares them, by leaf: (caption, max_count)."""
    return {leaf: (caption, max_count) for groups, actions, _, _ in g.CHIP_ROWS
            for leaf, caption, max_count in (*(m for group in groups for m in group), *actions)}


def catalog_text(member):
    """A chip's caption as the catalog holds it (plain: the engine writes a count in a box of its own): the member's own
    caption, so every chip row is covered, not one screen's list."""
    caption = member.get('text')
    assert caption == declared_members()[member.get('name').rsplit('/', 1)[-1]][0], member.get('name')
    return caption


def by_part(links, widgets, roles):
    """The parts under links, found by their chip_part role (as the engine finds them), in the order of roles."""
    parts = {}
    for link in links:
        part = widgets[link.get('widget')]
        assert part.get('chip_part') in roles and part.get('chip_part') not in parts, part.get('name')
        parts[part.get('chip_part')] = (link, part)
    assert sorted(parts) == sorted(roles), (roles, sorted(parts))
    return [parts[role] for role in roles]


def count_parts(member, links, widgets, width):
    """A counted chip's parts, checked against the one measurement (`chip_parts`): the caption alone twice (blue,
    white), then a box that never takes the pointer holding the count twice (white, and blue on the selected tab),
    each wide enough for the largest count.
    Returns what the parts look like apart from their sizes, places and names, which every counted chip shares."""
    caption = catalog_text(member)
    max_count = declared_members()[member.get('name').rsplit('/', 1)[-1]][1]
    caption_x, caption_width, count_x, count_width = g.chip_parts(caption, max_count, width)
    (alone_link, alone), (alone_white_link, alone_white), (box_link, box) = \
        by_part(links, widgets, ('alone', 'alone_selected', 'count_box'))
    for link, part in ((alone_link, alone), (alone_white_link, alone_white)):
        assert (int(link.get('x')), int(part.get('width'))) == (caption_x, caption_width), part.get('name')
        assert part.get('text') == caption and part.get('font') == g.CHIP_FONT
        assert menu_text_metrics.box_fits(g.CHIP_FONT, part.get('text'), caption_width, int(part.get('height')))
    assert 'no_focused_child' in box.get('flags').split() and int(box_link.get('x', 0)) == 0
    counts = by_part(box.findall('child'), widgets, ('value', 'value_selected'))
    for link, part in counts:
        assert (int(link.get('x')), int(part.get('width')), part.get('align')) == (count_x, count_width, 'center'), \
            part.get('name')
        assert menu_text_metrics.box_fits(part.get('font'), str(max_count), count_width, int(part.get('height')))
    value, value_selected = (part for _, part in counts)
    assert value.get('color').lower()[-6:] == g.TEXT_WHITE.lower()[-6:]
    assert value_selected.get('color') == widgets[member.findall('child')[0].get('widget')].get('color')
    skip = ('name', 'width', 'text', 'text_id', 'bitmap')
    return tuple(tuple(sorted((k, v) for k, v in part.attrib.items() if k not in skip))
                 for part in (alone, alone_white, box, value, value_selected))


def test_every_chip_row_draws_the_one_chip():
    """Bug class: a screen that draws its tabs its own way (art of its own, a height, font, color or caption place of
    its own, an outline rule of its own), so two screens' chips look different. Every chip of every chip row in the
    shipped menus has the shared art of its measured width and of its place in its group, the one height, and the one
    pair of captions; a group's chips touch; and apart from size, caption and place all chips are the same widget."""
    looks, count_looks = {}, {}
    for name, row, members in chip_rows():
        widgets = {}
        for root in roots():
            widgets.update((w.get('name'), w) for w in root.iter('widget'))
        groups = {}
        for member, x, y in members:
            groups.setdefault(member.get('chip'), []).append((member, x, y))
        for kind, chips in groups.items():
            for index, (member, x, y) in enumerate(chips):
                position = 'solo' if kind == 'action' else g.chip_position(index, len(chips))
                width = int(member.get('width'))
                assert member.get('bitmap') == f'xbox/chips/chip_{width}_{position}', (name, member.get('name'))
                assert int(member.get('height')) == g.CHIP_HEIGHT, member.get('name')
                assert y == members[0][2], (member.get('name'), 'one row, one height on the screen')
                if kind != 'action' and index:
                    before, before_x, _ = chips[index - 1]
                    assert before_x + int(before.get('width')) == x, (member.get('name'), "a group's chips touch")
                links = member.findall('child')
                counted = declared_members()[member.get('name').rsplit('/', 1)[-1]][1] is not None
                assert len(links) == (5 if counted else 2), (member.get('name'), 'two captions, and a count\'s parts')
                caption_roles = ('caption', 'caption_selected')
                if counted:
                    others = [link for link in links
                              if widgets[link.get('widget')].get('chip_part') not in caption_roles]
                    counted_look = count_parts(member, others, widgets, width)
                    assert count_looks.setdefault('look', counted_look) == counted_look, member.get('name')
                links = [link for link, _ in by_part([link for link in links if widgets[link.get('widget')]
                                                      .get('chip_part') in caption_roles], widgets, caption_roles)]
                captions = [widgets[link.get('widget')] for link in links]
                assert [(c.get('type'), c.get('font'), c.get('height'), c.get('align')) for c in captions] == \
                    [('text', g.CHIP_FONT, str(g.CHIP_LABEL_HEIGHT), 'center')] * 2, member.get('name')
                assert [link.get('y') for link in links] == [str(g.CHIP_LABEL_Y)] * 2
                assert all(int(c.get('width')) == width for c in captions), member.get('name')
                looks.setdefault(chip_look(member, widgets), []).append(f"{name}: {member.get('name')}")
    assert len(looks) == 1, 'chips that differ by more than size, caption and place: ' + \
        '; '.join(found[0] for found in looks.values())


def test_chip_art_is_only_the_chip_rows():
    """The shared chip art is drawn by chip rows' members and nothing else, and there is no other chip art: no
    widget outside a chip row uses it, no member uses other art, every chip= widget is a chip row's child, and no
    picture or bitmap named for a chip lives outside xbox/chips (a screen's private set)."""
    members = {member.get('name') for _, _, row_members in chip_rows() for member, _, _ in row_members}
    for root in roots():
        for element in root.iter('widget'):
            art = element.get('bitmap', '').startswith('xbox/chips/chip_')
            assert art == (element.get('name') in members), (element.get('name'), element.get('bitmap'))
            assert (element.get('chip') is not None) == (element.get('name') in members), element.get('name')
        for bitmap in root.iter('bitmap'):
            named = bitmap.get('name', '')
            assert 'chip' not in named.lower() or named.startswith('xbox/chips/'), named
            for frame in bitmap.iter('frame'):
                png = frame.get('png', '')
                assert ('chip' in png.rsplit('/', 1)[-1].lower()) == named.startswith('xbox/chips/chip_'), (named, png)
    strays = [str(path.relative_to(MENUS)) for path in MENUS.rglob('*') if path.is_file()
              and 'chip' in path.name.lower() and path.parent != ART]
    assert not strays, strays
    assert {path.suffix for path in ART.iterdir()} == {'.png'}, 'only the generated frames'


MENU_GENERATORS = ('xbox_menus.py', 'menu_geometry.py', 'browser_assets.py', 'port_settings.py', 'ce_menus.py')


def test_the_generator_has_one_chip_builder_with_no_style_to_choose():
    """Chips are written by `chip_row` in tools/xbox_menus.py and by nothing else in tools/, and neither it nor the
    geometry's chip functions take a look to choose (a style, a height, a font, a color, art): a screen gives its
    members and where the row is, nothing about how a chip is drawn."""
    import ast

    look_words = ('style', 'look', 'height', 'font', 'color', 'colour', 'art', 'bitmap', 'outline', 'frame', 'padding')
    seen = set()
    for path in sorted((ROOT / 'tools').glob('*.py')):
        if path.name.startswith('test_'):
            continue
        tree = ast.parse(path.read_text())
        for function in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            if function.name.startswith('chip') and path.name in MENU_GENERATORS:
                names = [a.arg for a in (*function.args.args, *function.args.kwonlyargs)]
                seen.add(function.name)
                assert not [n for n in names if any(word in n.lower() for word in look_words)], \
                    (path.name, function.name, names)
            for node in ast.walk(function):
                # (a menu widget's chip= attribute: the widget builders' keyword; other tools have chips of silicon)
                if isinstance(node, ast.Call) and any(k.arg == 'chip' for k in node.keywords) and \
                        getattr(node.func, 'id', getattr(node.func, 'attr', '')) in ('widget', 'copy', 'SubElement'):
                    assert (path.name, function.name) == ('xbox_menus.py', 'chip_row'), \
                        (path.name, function.name, 'writes a chip of its own')
    assert {'chip_row', 'chip_places', 'chip_width', 'chip_position', 'chip_arts'} <= seen, seen
    styles = [name for name in vars(g) if 'CHIP' in name and ('STYLE' in name or 'LOOK' in name)]
    assert not styles, styles


def test_the_engine_sets_a_chip_frame_in_one_place():
    """A chip's frame (rest, selected, focused, disabled) is set by `chip_row_update` from the one frame rule
    (`halo_ui_chip_frame`) and the one focus rule asked as a chip (`HALO_MENU_FOCUS_CHIP`); no screen's code asks
    either, so no screen can light its chips by a rule of its own."""
    from probekit import source

    for path in (ROOT / 'port/linux/game/menu_functions.c', ROOT / 'source/interface/ui_widget.c'):
        text = source.read(path)
        masked = source.mask(text)
        for needle in ('halo_ui_chip_frame', 'HALO_MENU_FOCUS_CHIP'):
            users = {name for name, start, _, end in source.definitions(text) if needle in masked[start:end]}
            assert users <= {'chip_row_update'}, (path.name, needle, users)
    source.assert_reaches(ROOT / 'port/linux/game/menu_functions.c', 'chip_row_update', 'HALO_MENU_FOCUS_CHIP', depth=0)


def test_a_chip_draws_its_focus_outline_on_every_input_but_touch(tmp_path=None):
    """The real focus rule (ui_widget.c's ui_widget_port_draws_focus), asked as a chip: a focused chip draws its
    outline with a controller, a keyboard or a mouse and none on touch, where its white caption shows its selection;
    a row still draws its focus on touch."""
    import subprocess
    import tempfile

    from probekit import cc, source

    program = '\n'.join([
        '#include <assert.h>',
        source.enumeration(ROOT / 'port/linux/include/halo_menu_meta.h', 'HALO_MENU_FOCUS_CHIP'),
        'static int pointer_controls; /* the input in use: 0 controller or keyboard, 1 mouse, 2 touch */',
        'static int halo_menu_pointer_controls(void) { return pointer_controls; } /* fake: the probe\'s input */',
        source.function(ROOT / 'source/interface/ui_widget.c', 'ui_widget_port_draws_focus'),
        'int main(void) {',
        '    for (pointer_controls = 0; pointer_controls < 3; pointer_controls++) {',
        '        assert(ui_widget_port_draws_focus(HALO_MENU_FOCUS_CHIP, 1) == (pointer_controls != 2));',
        '        assert(!ui_widget_port_draws_focus(HALO_MENU_FOCUS_CHIP, 0));',
        '        assert(ui_widget_port_draws_focus(HALO_MENU_FOCUS_ROW, 1));',
        '    }',
        '    return 0;',
        '}', ''])
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(tmp_path or scratch)
        probe = directory / 'chip_focus_probe.c'
        probe.write_text(program)
        cc.build([probe], output=directory / 'chip-focus-probe', extra_warnings=True, options=['-O1'])
        subprocess.run([str(directory / 'chip-focus-probe')], check=True)

if __name__ == '__main__':
    for name, test in sorted(globals().items()):
        if name.startswith('test_'):
            test()


MENU_FUNCTIONS = ROOT / 'port/linux/game/menu_functions.c'


def caption_pairs():
    """Every chip's two captions as (chip name, [its two caption elements]) in child order."""
    for name, row, members in chip_rows():
        widgets = {}
        for root in roots():
            widgets.update({w.get('name'): w for w in root.iter('widget')})
        for member, _, _ in members:
            if member.get('chip') == 'action' and not member.findall('child'):
                continue
            # (the first two: a counted chip's other parts follow them, checked by count_parts)
            yield member.get('name'), [widgets[c.get('widget')] for c in member.findall('child')[:2]]


def test_chip_captions_use_the_named_color_tokens():
    """Bug class: a caption color written as a literal in one screen's file. Every chip caption is the HUD blue (shown
    when the chip is not chosen) or white (when it is), the two tokens tools/menu_geometry.py names."""
    seen = 0
    for name, pair in caption_pairs():
        assert [part.get('color').lower() for part in pair] == [g.TEXT_BLUE, g.TEXT_WHITE], name
        seen += 1
    assert seen


def test_chip_caption_pair_is_blue_first_white_second():
    """chip_row_update puts the blue caption on the chip's first child and the white one on the child after it, so the
    files must list them in that order: blue (_label) first, white (_white) second."""
    for name, pair in caption_pairs():
        assert [part.get('name')[len(name):] for part in pair] == ['_label', '_white'], name
    update = probe_source.function(MENU_FUNCTIONS, 'chip_row_update')
    assert 'child' in update and 'next' in update and update.index('child') < update.index('next')


def test_chip_row_bindings_are_per_row_not_per_screen():
    """Bug class: state for 'the' chip row of a screen, so a second row on the screen evicts or drives the first. Each
    row binds a slot of its own, found by the row itself; the engine's delete hook frees only that row's slot; and
    running out of slots is logged, not silently shared."""
    def reaches(function, needle):
        return probe_source.reach_contains(MENU_FUNCTIONS, function, needle, depth=0)

    update = probe_source.function(MENU_FUNCTIONS, 'chip_row_update')
    assert 'chip_binding_of' in probe_source.called_names(update)
    assert reaches('chip_row_update', 'chip_bindings[slot].row')
    assert reaches('chip_row_update', 'more live chip rows than bindings')
    assert not reaches('chip_row_update', 'chip_bindings[0]')
    assert reaches('ui_widget_port_widget_deleted', 'chip_bindings[index].row == widget')
    hook = probe_source.function(MENU_FUNCTIONS, 'ui_widget_port_widget_deleted')
    assert 'memset' in probe_source.called_names(hook) and 'break' not in hook.split('memset')[0]


def test_first_chip_row_lookup_is_not_screen_identity():
    """Bug class: asking for a screen's first chip row to learn which screen this is (a screen with two rows, or a map
    picker with a chip row, then looks like the browser). No code looks up a screen's first chip row: a list-and-detail
    screen is known by its kind's list name (`list_detail_kind_of`)."""
    text = MENU_FUNCTIONS.read_text()
    assert 'chip_row_of' not in probe_source.called_names(text)
    kind_of = probe_source.function(MENU_FUNCTIONS, 'list_detail_kind_of')
    assert 'chip_row' not in kind_of and 'list_name' in kind_of


RETIRED_CHIP_WORDS = (
    'HALO_UI_CHIP_PART_BADGE', 'HALO_MENU_CHIP_PART_BADGE', 'HALO_UI_CHIP_COUNT_LOOK', 'HALO_UI_CHIP_COUNT_PLAIN',
    'HALO_UI_CHIP_COUNT_BADGE', 'HALO_UI_CHIP_COUNT_BOX', 'halo_ui_chip_count_look', 'chip_part="badge"',
    "chip_part='badge'", 'count_badge', 'menu_chip_count', 'chip_count_look', 'chip_caption_alone', 'chip_caption(',
)
# (a caption with the count filled in by code, like 'ALL {count}'; f-strings elsewhere keep their {count})
RETIRED_COUNT_CAPTION = re.compile(r'[A-Z] \{count\}')


def test_the_count_beside_the_caption_is_the_only_count_look():
    """Bug class: a retired count look surviving somewhere. Which parts of a counted chip show is the header's rule
    (halo_ui_chip_count_parts, proven by the chip row probe), not arithmetic in the menu code; captions are plain
    and the engine never fills a count into one. Nothing under port/ or tools/ (code, headers, menu XML, settings,
    docs) names the plain or badge looks, their setting, their part, their art or the "{count}" caption."""
    assert 'halo_ui_chip_count_parts' in probe_source.called_names(probe_source.function(MENU_FUNCTIONS, 'chip_row_update'))
    found = []
    for top in ('port', 'tools'):
        for path in (ROOT / top).rglob('*'):
            if path.suffix not in {'.c', '.h', '.m', '.cpp', '.xml', '.py', '.json', '.md', '.toml', '.tsv'} \
                    or not path.is_file() or path == Path(__file__).resolve():
                continue
            text = path.read_text(errors='replace')
            found += [(str(path.relative_to(ROOT)), word) for word in RETIRED_CHIP_WORDS if word in text]
            found += [(str(path.relative_to(ROOT)), match) for match in RETIRED_COUNT_CAPTION.findall(text)]
    assert not found, found
    assert not list(ROOT.glob('port/assets/menus/xbox/art/chips/count_badge_*')), 'the badge art is retired'


def test_chip_part_names_follow_the_enum():
    """The menu compiler's chip_part= names are the enum halo_menu_chip_part in order, lowercased, and every
    chip_part= in the menus names one of them."""
    declared = probe_source.enumeration('port/linux/include/halo_menu_meta.h', 'HALO_MENU_CHIP_PART_NONE')
    enum = [name.lower() for name in re.findall(r'HALO_MENU_CHIP_PART_(\w+)', declared)]
    table = probe_source.block('port/linux/game/menu_tags.c', 'static char const *const parts[] =')
    names = [name.strip('"') for name in re.findall(r'NULL|"\w+"', table)]
    assert enum[0] == 'none' and names[0] == 'NULL', (enum, names)
    assert names[1:] == enum[1:], (names, enum)
    used = {part for path in (ROOT / 'port/assets/menus').rglob('*.xml')
            for part in re.findall(r'chip_part="([^"]*)"', path.read_text())}
    assert used and used <= set(enum[1:]), used
