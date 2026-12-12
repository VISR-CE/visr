"""The list-detail component (layout kind K6) in menu_functions.c: a screen of the kind supplies a `struct list_detail_kind`
and the `list_detail_*` functions do the rest. Bug class guarded here: a screen growing its own copy of what the component
does (a second focus path, a row found by its name), and a hook declared on the kind that nothing reads or that a kind
leaves unset."""
from pathlib import Path
import re

import menu_geometry
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]
MENU = "port/linux/game/menu_functions.c"
SOURCE = (ROOT / MENU).read_text()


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
    tables = probe_source.region(MENU, "list_detail_kinds_browser")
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


def test_the_browser_has_no_focus_path_of_its_own():
    # The browser's focus is the component's: no branch for a browser without tabs, and no row found by its name.
    body = probe_source.body_in(SOURCE, "browser_focus", MENU)
    statements = [line.strip() for line in probe_source.mask(body, strings=False).splitlines() if line.strip()]
    assert statements == ["list_detail_focus(&browser_kind, list);"], statements
    # The comment that described the retired table's rows went with its focus path.
    assert "PC version's 15" not in SOURCE


def test_no_list_detail_row_is_found_by_a_name_written_out():
    # A row is one the kind declares (its `row_names`, from the generator): no row's name is spelled in the code.
    declared = {name for kind in menu_geometry.LIST_DETAIL_ROW_STEMS for name in menu_geometry.list_detail_row_names(kind)}
    assert declared, "no list-detail kind declares its rows"
    code = probe_source.mask(SOURCE, strings=False)
    spelled = sorted(name for name in declared if f'"{name}"' in code)
    assert not spelled, f"rows named in the code instead of read from the kind's row_names: {spelled}"


def test_every_member_of_the_kind_is_read_and_every_kind_sets_it():
    members, hooks = _kind_members()
    assert {"row_fill", "detail", "bar", "open", "tab_count_read", "row_unavailable"} <= set(hooks)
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
