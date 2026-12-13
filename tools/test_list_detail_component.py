"""The list-detail component (layout kind K6) in menu_functions.c: a screen of the kind supplies a `struct list_detail_kind`
and the `list_detail_*` functions do the rest. Bug class guarded here: a screen growing its own copy of what the component
does (a second focus path, a row found by its name), and a hook declared on the kind that nothing reads or that a kind
leaves unset."""
from functools import lru_cache
from pathlib import Path
import re

import pytest

import menu_geometry
import xbox_menus
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
MENU = "port/linux/game/menu_functions.c"
SOURCE = (ROOT / MENU).read_text()
TAGS = (ROOT / "port/linux/game/menu_tags.c").read_text()
SCREEN_STEM = "main_menu.multiplayer_type_select."


def _kind_members():
    """Every member of `struct list_detail_kind`, and those that are hooks (function pointers)."""
    declaration = probe_source.mask(probe_source.structure_in(SOURCE, "list_detail_kind", MENU))
    body = declaration.partition("{")[2].rpartition("}")[0]
    hooks = re.findall(r"\(\*(\w+)\)\s*\(", body)
    # (a hook's parameter list is not a member: only what ends a declaration at the struct's own depth is)
    members = hooks + re.findall(r"(\w+);", re.sub(r"\([^;]*;", ";", body))
    return sorted(set(members)), hooks


def _kinds():
    """Each `struct list_detail_kind` table in the file: its name and its initializer. (A new kind marks its tables as a
    region and is read here; test_every_table_of_the_kind_is_in_a_region fails until it is.)"""
    tables = probe_source.region(MENU, "list_detail_kinds")
    found, name, members = [], None, []
    for line in probe_source.mask(tables, strings=False).splitlines():
        if line.endswith(" ="):
            name, members = line.split()[-2], []
        elif name and line.startswith("\t"):
            members.append(line)
        elif name and line.startswith("}"):
            found.append((name, "\n".join(members)))
            name = None
    return found


def test_every_table_of_the_kind_is_in_a_region():
    tables = [name for name, _ in _kinds()]
    defined = [line for line in probe_source.mask(SOURCE).splitlines()
               if line.startswith("static struct list_detail_kind const ") and line.endswith(" =")]
    assert len(tables) == len(set(tables)) == len(defined)


def test_no_list_detail_row_is_found_by_a_name_written_out():
    # A row is one the kind declares (its `row_names`, from the generator): no row's name is spelled in the code.
    declared = {name for kind in menu_geometry.LIST_DETAIL_ROW_STEMS for name in menu_geometry.list_detail_row_names(kind)}
    assert declared, "no list-detail kind declares its rows"
    code = probe_source.mask(SOURCE, strings=False)
    spelled = sorted(name for name in declared if f'"{name}"' in code)
    assert not spelled, f"rows named in the code instead of read from the kind's row_names: {spelled}"


def test_every_member_of_the_kind_is_read_and_every_kind_sets_it():
    members, hooks = _kind_members()
    assert {"row_fill", "detail", "bar", "open", "row_unavailable"} <= set(hooks)
    code = probe_source.mask(SOURCE)
    unread = [name for name in members if not re.search(rf"(?:kind->|_kind\.){name}\b", code)]
    assert not unread, f"members of struct list_detail_kind that nothing reads: {unread}"
    kinds = _kinds()
    assert kinds, "no struct list_detail_kind table found"
    for name, initializer in kinds:
        unset = [member for member in members if not re.search(rf"^\t\.{member} = ", initializer, re.MULTILINE)]
        assert not unset, f"{name} leaves these members of the kind unset: {unset}"


def test_the_hooks_are_called_only_by_the_component():
    # A screen reaches its own hooks through the list_detail_* functions, so every screen of the kind takes the same path.
    _, hooks = _kind_members()
    tables = "|".join(re.escape(name) for name, _ in _kinds())
    for name, _, _, _ in probe_source.definitions(SOURCE, MENU):
        if name.startswith("list_detail_"):
            continue
        body = probe_source.mask(probe_source.function_in(SOURCE, name, MENU))
        # (a kind's table by its name, or a list-detail kind passed in: other components have a `kind` of their own)
        through = rf"(?:{tables})\." + ("|kind->" if "struct list_detail_kind" in body else "")
        called = [hook for hook in hooks if re.search(rf"(?:{through}){hook}\s*\(", body)]
        assert not called, f"{name} calls the kind's {called} itself, not through a list_detail_ function"


def test_every_declared_joint_is_a_widget_of_a_shipped_screen():
    shipped = "".join(path.read_text() for path in sorted((ROOT / "port/assets/menus/xbox").glob("*.xml")))
    declared = {f"MENU_{kind.upper()}_JOINTS": menu_geometry.list_detail_joint_names(kind)
                for kind in menu_geometry.LIST_DETAIL_ROW_STEMS}
    assert declared, declared
    for macro, names in declared.items():
        assert len(names) == menu_geometry.LIST_DETAIL_ROWS + 1, (macro, names)
        missing = [name for name in names if f'/{name}"' not in shipped]
        assert not missing, f"{macro} names widgets no shipped screen has: {missing}"
        assert f"{{ {macro} }}" in SOURCE, f"{macro} is not read by the menus"


@lru_cache(maxsize=None)
def _built():
    return xbox_menus.build()


@pytest.mark.parametrize("kind", sorted(menu_geometry.LIST_DETAIL_LISTS))
def test_every_kind_is_wired_through_the_generic_events(kind):
    # Each kind's screen sends the component's own events, so no kind needs an event (or a C branch) of its own.
    folder, list_leaf, _ = menu_geometry.LIST_DETAIL_LISTS[kind]
    root = _built()[f"{SCREEN_STEM}{folder}.xml"]
    widgets = {w.get("name"): w for w in root.iter("widget")}
    base = f"xbox/{xbox_menus.MP}/{folder}"
    runs = {on.get("event"): on.get("run") for on in widgets[f"{base}/{list_leaf}"].findall("on")}
    for direction in ("up", "down", "left", "right"):
        for event in (direction, "stick_" + direction):
            assert runs.get(event) == f"{xbox_menus.LIST_DETAIL_EVENT}rows {direction}", (kind, event, runs)
    detail = [w for w in widgets.values() if w.get("panel") == "detail"]
    assert len(detail) == 1, (kind, [w.get("name") for w in detail])
    assert {on.get("event"): on.get("run") for on in detail[0].findall("on")} == {
        event: f"{xbox_menus.LIST_DETAIL_EVENT}detail left" for event in ("left", "stick_left")}
    for leaf in menu_geometry.list_detail_row_names(kind):
        # A or START on a row is the generic row-select event too: the engine finds the kind by the screen's list
        row_runs = {on.get("event"): on.get("run") for on in widgets[f"{base}/{leaf}"].findall("on")}
        for event in ("a", "start"):
            assert row_runs.get(event) == f"{xbox_menus.LIST_DETAIL_EVENT}rows select", (kind, leaf, event, row_runs)
    if kind in menu_geometry.LIST_DETAIL_SHIPPED:
        # (the engine finds the kind by its list: a shipped kind has a table in list_detail_kinds[])
        tables = probe_source.region(MENU, "list_detail_kinds")
        assert list_leaf in re.findall(r'\.list_name\s*=\s*"([^"]*)"', tables), kind


def test_the_generic_events_are_the_only_list_detail_events():
    # The engine registers and dispatches the generator's event names, and no kind keeps per-kind row or detail events.
    assert f'#define LIST_DETAIL_EVENT "{xbox_menus.LIST_DETAIL_EVENT}"' in SOURCE
    for suffix in ("rows up", "rows down", "rows left", "rows right", "rows select", "detail left"):
        assert f'"{xbox_menus.LIST_DETAIL_EVENT}{suffix}"' in TAGS, suffix
    for text in (SOURCE, TAGS):
        assert not re.search(r'"port (?!list detail )\w+ (?:rows|detail) ', text), "a kind's own row or detail event"
    # A on a row opens through the kind the screen resolves to, so no kind's table is named by the dispatcher for it
    assert "list_detail_open" in probe_source.called_names(probe_source.function_in(SOURCE, "list_detail_event", MENU))
    kinds_region = probe_source.region(MENU, "list_detail_kinds")
    assert "list_detail_kind_of" in probe_source.called_names(probe_source.function_in(kinds_region, "list_detail_event", MENU))


def test_the_two_step_tap_is_answered_by_the_kinds_table():
    # Bug class: the shared component's first-tap-selects rule decided by one kind's row-name prefix in the renderer, so a
    # second kind's rows would open on the first tap. The renderer asks the kinds table; no kind's row stem is spelled there.
    renderer = (ROOT / "source/interface/ui_widget.c").read_text()
    asked = probe_source.called_names(probe_source.function_in(renderer, "ui_mouse_selection_row", "source/interface/ui_widget.c"))
    assert "ui_widget_port_selection_row" in asked, asked
    kinds_region = probe_source.region(MENU, "list_detail_kinds")
    assert "list_detail_kind_row" in probe_source.called_names(
        probe_source.function_in(SOURCE, "ui_widget_port_selection_row", MENU))
    assert "list_detail_kinds" in probe_source.function_in(kinds_region, "list_detail_kind_row", MENU)
    code = probe_source.mask(renderer, strings=False)
    spelled = sorted(stem for stem in menu_geometry.LIST_DETAIL_ROW_STEMS.values() if f'"{stem}' in code)
    assert not spelled, f"row stems spelled in the renderer instead of read from the kinds table: {spelled}"


def test_a_kind_is_opened_and_driven_by_the_component():
    # Bug class: a screen of the kind growing its own copy of the component's open and per-frame work (which children take
    # focus, when the first entry takes it, when the panels redraw), so a second kind starts without it. A kind's screen
    # hands both to `list_detail_initialize` and `list_detail_update`; the kind adds only its own tick and status line.
    for kind_name, _ in _kinds():
        uses = [name for name, _, _, _ in probe_source.definitions(SOURCE, MENU)
                if not name.startswith("list_detail_")
                and f"&{kind_name}" in probe_source.mask(probe_source.function_in(SOURCE, name, MENU), strings=False)]
        called = {call for name in uses for call in probe_source.called_names(probe_source.function_in(SOURCE, name, MENU))}
        assert {"list_detail_initialize", "list_detail_update"} <= called, (kind_name, sorted(called))
    update = probe_source.function_in(SOURCE, "list_detail_update", MENU)
    assert probe_source.calls_in_order(update, "list_detail_window_update(", "list_detail_first_focus(", "kind->tick(",
                                       "kind->status(", "list_detail_panels_update(")
    assert "list_detail_item_usable" in probe_source.called_names(probe_source.function_in(SOURCE, "list_detail_initialize", MENU))
