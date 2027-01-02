#!/usr/bin/env python3
"""Redraw the Xbox server browser's text-free art at four pixels per menu unit.

Run ``python3 tools/browser_assets.py``. Requires rsvg-convert; the supplied
CC0 icon redraws live beside the generated art so regeneration is self-contained.
Every size and color here is read from tools/menu_geometry.py, as tools/xbox_menus.py reads it for the widgets.
"""

import argparse
import contextlib
import math
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import menu_geometry  # noqa: E402


ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "port/assets/menus/xbox/art/browser"
CHIP_ART = ROOT / "port/assets/menus/xbox/art/chips"  # a chip row's art, one set of frames for each width
LOBBY_ART = ROOT / "port/assets/menus/xbox/art/lobby"  # the game lobby (K12): strip, roster panels, entries
SCALE = 4
ROW_HEIGHT, ROW_TAB_WIDTH, ROW_ART_WIDTH = (menu_geometry.LIST_DETAIL_ROW_HEIGHT, menu_geometry.LIST_DETAIL_TAB_WIDTH,
                                            menu_geometry.LIST_DETAIL_TAB_REACH)
PANEL_FILL = menu_geometry.LIST_DETAIL_PANEL_FILL
GAMETYPES = ("coop", "ctf", "slayer", "oddball", "king", "race")
SVG_NS = "http://www.w3.org/2000/svg"


def svg(width, height, content):
    return (f'<svg xmlns="{SVG_NS}" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}">{content}</svg>')


def rounded(width, height, fill, stroke="none", radius=menu_geometry.LIST_DETAIL_TAB_RADIUS, top=0, stroke_width=1.5, opacity=1):
    # Inset the outline so it is not clipped by the widget or its PNG frame.
    return svg(width, height,
               f'<rect x="{stroke_width / 2}" y="{top + stroke_width / 2}" width="{width - stroke_width}" '
               f'height="{height - top - stroke_width}" rx="{radius}" '
               f'fill="{fill}" fill-opacity="{opacity}" stroke="{stroke}" stroke-width="{stroke_width}"/>')


def render(output, name, width, height, document, scale=SCALE):
    subprocess.run(["rsvg-convert", "--width", str(width * scale),
                    "--height", str(height * scale), "--output",
                    str(output / f"{name}.png")], input=document.encode(), check=True)


@contextlib.contextmanager
def replaced_together(output, pattern):
    """A temporary folder to draw a set of pictures into. Only once the whole set is drawn does it replace the pictures
    in output that match pattern, so a drawing that fails leaves the committed ones as they were."""
    with tempfile.TemporaryDirectory() as folder:
        drawn = Path(folder)
        yield drawn
        output.mkdir(parents=True, exist_ok=True)
        names = {picture.name for picture in drawn.iterdir()}
        for stale in output.glob(pattern):
            if stale.name not in names:
                stale.unlink()
        for name in sorted(names):
            shutil.copyfile(drawn / name, output / name)


def joined_outline_path(chosen):
    """The panel and the chosen game's tab as ONE outline (a path, in menu units from the tab's left and the panel's top).

    chosen is the visible row (0 to LIST_DETAIL_ROWS - 1) or None for the panel alone. The tab reaches from the left edge
    into the panel's left side; the first and last rows share the panel's top and bottom, so there the edge runs
    straight across with no panel corner left behind. Every other row meets the panel's left side at a square inside
    corner. The stroke is inset by half its width so it is not clipped."""
    g, h = menu_geometry, menu_geometry.LIST_DETAIL_BORDER / 2
    right = g.LIST_DETAIL_JOINT_WIDTH - h
    bottom = g.LIST_DETAIL_PANEL_HEIGHT - h
    big, small = g.LIST_DETAIL_PANEL_RADIUS, g.LIST_DETAIL_TAB_RADIUS
    left_x = g.LIST_DETAIL_PANEL_LEFT - g.LIST_DETAIL_LIST_X + h  # the panel's left line
    if chosen is None:
        return (f'M{left_x + big} {h} H{right - big} a{big} {big} 0 0 1 {big} {big} V{bottom - big} '
                f'a{big} {big} 0 0 1 {-big} {big} H{left_x + big} a{big} {big} 0 0 1 {-big} {-big} '
                f'V{h + big} a{big} {big} 0 0 1 {big} {-big} Z')
    top = chosen * g.LIST_DETAIL_ROW_PITCH + h
    low = top - h + g.LIST_DETAIL_ROW_HEIGHT - h
    d = f'M{h} {top + small} a{small} {small} 0 0 1 {small} {-small}'
    if chosen == 0:
        d += f' H{right - big}'
    else:
        d += f' H{left_x} V{h + big} a{big} {big} 0 0 1 {big} {-big} H{right - big}'
    d += f' a{big} {big} 0 0 1 {big} {big} V{bottom - big} a{big} {big} 0 0 1 {-big} {big}'
    if chosen == g.LIST_DETAIL_ROWS - 1:
        d += f' H{h + small}'
    else:
        d += f' H{left_x + big} a{big} {big} 0 0 1 {-big} {-big} V{low} H{h + small}'
    return d + f' a{small} {small} 0 0 1 {-small} {-small} Z'


def joint_svg(chosen):
    g = menu_geometry
    return svg(g.LIST_DETAIL_JOINT_WIDTH, g.LIST_DETAIL_PANEL_HEIGHT,
               f'<path d="{joined_outline_path(chosen)}" fill="{PANEL_FILL}" '
               f'fill-opacity="{g.LIST_DETAIL_PANEL_FILL_OPACITY}" stroke="{g.LIST_DETAIL_PANEL_BORDER}" '
               f'stroke-width="{g.LIST_DETAIL_BORDER}" stroke-linejoin="round"/>')


def chip_segment(width, position, top, inset):
    """The path of a chip's part of its group's shape, `inset` units in from its edges: rounded on the group's outer
    ends only (a solo chip on both, a left one on its left, a right one on its right; a mid one on neither)."""
    g = menu_geometry
    r = g.LIST_DETAIL_TAB_RADIUS
    left_round, right_round = position in ('solo', 'left'), position in ('solo', 'right')
    x0, x1, y0, y1 = inset, width - inset, top + inset, g.CHIP_HEIGHT - inset
    parts = [f'M {x0 + (r if left_round else 0)} {y0}', f'L {x1 - (r if right_round else 0)} {y0}']
    parts.append(f'A {r} {r} 0 0 1 {x1} {y0 + r} L {x1} {y1 - r} A {r} {r} 0 0 1 {x1 - r} {y1}' if right_round
                 else f'L {x1} {y0} L {x1} {y1}')
    parts.append(f'L {x0 + (r if left_round else 0)} {y1}')
    parts.append(f'A {r} {r} 0 0 1 {x0} {y1 - r} L {x0} {y0 + r} A {r} {r} 0 0 1 {x0 + r} {y0} Z' if left_round
                 else f'L {x0} {y1} L {x0} {y0} Z')
    return ' '.join(parts)


def chip_group_outline(width, position, top):
    """The chip's part of its group's thin outline: the group's outer edges it lies on, and the line between it and the
    chip before it (a chip after the first draws the join on its left edge)."""
    g = menu_geometry
    h = g.CHIP_GROUP_OUTLINE / 2
    if position == 'solo':
        return f'<path d="{chip_segment(width, position, top, h)}" fill="none" stroke="{g.STANDARD_OUTLINE}" ' \
               f'stroke-width="{g.CHIP_GROUP_OUTLINE}"/>'
    r = g.LIST_DETAIL_TAB_RADIUS
    y0, y1 = top + h, g.CHIP_HEIGHT - h
    lines = []
    if position == 'left':
        lines.append(f'M {width} {y0} L {h + r} {y0} A {r} {r} 0 0 0 {h} {y0 + r} L {h} {y1 - r} '
                     f'A {r} {r} 0 0 0 {h + r} {y1} L {width} {y1}')
    if position == 'mid':
        lines.append(f'M 0 {y0} L {width} {y0} M 0 {y1} L {width} {y1}')
    if position == 'right':
        x1 = width - h
        lines.append(f'M 0 {y0} L {x1 - r} {y0} A {r} {r} 0 0 1 {x1} {y0 + r} L {x1} {y1 - r} '
                     f'A {r} {r} 0 0 1 {x1 - r} {y1} L 0 {y1}')
    if position in ('mid', 'right'):
        lines.append(f'M {h} {y0} L {h} {y1}')
    return f'<path d="{" ".join(lines)}" fill="none" stroke="{g.STANDARD_OUTLINE}" stroke-width="{g.CHIP_GROUP_OUTLINE}"/>'


def chip_art(width, position):
    """A chip's frames (menu_geometry.CHIP_FRAMES) at one width and place in its group, from the menus' own colors:
    rest (the disc's translucent bar), selected (the focus fill), focused (the bar with the focus outline, as a focused
    menu row's), selected and focused (the fill with the outline), disabled (the rest; a lone chip's outline in the
    disabled rows' gray). Each frame draws the chip's part of its group's thin outline under the focus outline."""
    g = menu_geometry
    top = g.CHIP_ART_TOP
    bar = f'fill="{g.STANDARD_BAR_FILL}" fill-opacity="{g.STANDARD_BAR_OPACITY}"'
    fill = f'fill="{g.STANDARD_FOCUS_FILL}"'
    shape = chip_segment(width, position, top, 0)
    focus = (f'<path d="{chip_segment(width, position, top, g.CHIP_FOCUS_OUTLINE / 2)}" fill="none" '
             f'stroke="{g.STANDARD_FOCUS_OUTLINE}" stroke-width="{g.CHIP_FOCUS_OUTLINE}"/>')
    group = chip_group_outline(width, position, top)
    disabled = group if position != 'solo' else group.replace(g.STANDARD_OUTLINE, g.DISABLED_OUTLINE)
    frames = (f'<path d="{shape}" {bar}/>{group}', f'<path d="{shape}" {fill}/>{group}',
              f'<path d="{shape}" {bar}/>{group}{focus}', f'<path d="{shape}" {fill}/>{group}{focus}',
              f'<path d="{shape}" {bar}/>{disabled}')
    assert len(frames) == g.CHIP_FRAMES
    return [svg(width, g.CHIP_HEIGHT, frame) for frame in frames]


def generate_chips(output=CHIP_ART):
    with replaced_together(output, "chip_*.png") as drawn:
        draw_chips(drawn)


def draw_chips(output):
    for width, position in menu_geometry.chip_arts():
        for index, document in enumerate(chip_art(width, position)):
            render(output, f"chip_{width}_{position}__{index}", width, menu_geometry.CHIP_HEIGHT, document)


def lobby_panel(width, height, header):
    # A roster panel (or, with no header, the game strip): the browser's panel, with a rule under its header.
    g = menu_geometry
    stroke, half = g.LIST_DETAIL_BORDER, g.LIST_DETAIL_BORDER / 2
    rule = ''
    if header:
        rule = (f'<line x1="{g.K12_RULE_INSET}" y1="{header}" x2="{width - g.K12_RULE_INSET}" y2="{header}" '
                f'stroke="{g.STANDARD_OUTLINE}" stroke-width="1"/>')
    return svg(width, height,
               f'<rect x="{half}" y="{half}" width="{width - stroke}" height="{height - stroke}" '
               f'rx="{g.LIST_DETAIL_PANEL_RADIUS}" fill="{g.LIST_DETAIL_PANEL_FILL}" stroke="{g.STANDARD_OUTLINE}" '
               f'stroke-width="{stroke}"/>{rule}')


def lobby_entry(width, kind):
    # One roster entry: 0 a player (nothing drawn: the name alone; this device's players differ only by white text,
    # since an outline reads as a focus that moves between players), 1 the ghost entry ("Another player can join here", the
    # disabled outline).
    g = menu_geometry
    height = g.K12_ENTRY_HEIGHT
    if kind == 0:
        return svg(width, height, '')
    return rounded(width, height, "none", g.DISABLED_OUTLINE)


def lobby_pointer(direction):
    # An own entry's team-switch arrow, pointing at the other team's panel.
    g = menu_geometry
    w, h = g.K12_POINTER_WIDTH, g.K12_POINTER_HEIGHT
    points = f"0,0 {w},{h / 2} 0,{h}" if direction == "right" else f"{w},0 0,{h / 2} {w},{h}"
    return svg(w, h, f'<polygon points="{points}" fill="{g.TEXT_WHITE}"/>')


def generate_lobby(output=LOBBY_ART):
    with replaced_together(output, "*.png") as drawn:
        draw_lobby(drawn)


def draw_lobby(output):
    g = menu_geometry
    render(output, "strip", g.K12_WIDTH, g.K12_STRIP_HEIGHT, lobby_panel(g.K12_WIDTH, g.K12_STRIP_HEIGHT, 0))
    height = g.K12_PANEL_HEIGHT
    render(output, "team_panel", g.K12_TEAM_WIDTH, height, lobby_panel(g.K12_TEAM_WIDTH, height, g.K12_HEADER_HEIGHT))
    render(output, "ffa_panel", g.K12_WIDTH, height, lobby_panel(g.K12_WIDTH, height, g.K12_HEADER_HEIGHT))
    square = g.K12_SQUARE
    for name, color in (("red", g.TEAM_RED), ("blue", g.TEAM_BLUE)):
        render(output, f"square_{name}", square, square, svg(square, square, f'<rect width="{square}" height="{square}" '
                                                                     f'rx="2" fill="{color}"/>'))
    for width in g.k12_entry_widths():
        for kind in range(2):
            render(output, f"entry_{width}__{kind}", width, g.K12_ENTRY_HEIGHT, lobby_entry(width, kind),
                   scale=1 if kind == 0 else SCALE)
    render(output, "tag", g.K12_TAG_WIDTH, g.K12_TAG_HEIGHT,
           rounded(g.K12_TAG_WIDTH, g.K12_TAG_HEIGHT, "none", g.STANDARD_OUTLINE, radius=g.K12_TAG_HEIGHT / 2,
                   stroke_width=1))
    for direction in ("left", "right"):
        render(output, f"pointer_{direction}", g.K12_POINTER_WIDTH, g.K12_POINTER_HEIGHT, lobby_pointer(direction))


def generate(output, icons):
    with replaced_together(output, "*.png") as drawn:
        draw_browser(drawn, icons)


def draw_browser(output, icons):
    def draw(name, width, height, document, scale=SCALE):
        render(output, name, width, height, document, scale)

    # The game rows are tabs, as the gametype editor's: outlined all around, and the selected one open on its right
    # edge and filled as the detail panel is, reaching into the panel (drawn over its left border) so tab and panel
    # are one shape. The art is ROW_ART_WIDTH wide, the tab itself ROW_TAB_WIDTH of it.
    g = menu_geometry
    height, radius, stroke = ROW_HEIGHT, menu_geometry.LIST_DETAIL_TAB_RADIUS, menu_geometry.LIST_DETAIL_BORDER
    half = stroke / 2
    draw("row__0", ROW_ART_WIDTH, height, svg(ROW_ART_WIDTH, height,
         f'<rect x="{half}" y="{half}" width="{ROW_TAB_WIDTH - stroke}" height="{height - stroke}" rx="{radius}" '
         f'fill="{g.STANDARD_BAR_FILL}" fill-opacity="{g.STANDARD_BAR_OPACITY}"/>'))
    # (the chosen game's tab is drawn by its joint, with the panel: this frame draws nothing)
    draw("row__1", ROW_ART_WIDTH, ROW_HEIGHT, svg(ROW_ART_WIDTH, ROW_HEIGHT, ""))

    # (transparent, so 1x: thirty preview frames fall back to it, and at 4x they cost the Apple TV HD about 90 MB)
    draw("preview_none", 310, 155, svg(310, 155, ""), scale=1)
    for chosen in (*range(menu_geometry.LIST_DETAIL_ROWS), None):
        draw(f"joint__{'none' if chosen is None else chosen}", menu_geometry.LIST_DETAIL_JOINT_WIDTH,
             menu_geometry.LIST_DETAIL_PANEL_HEIGHT, joint_svg(chosen))
    draw("big", g.LIST_DETAIL_PICTURE_WIDTH, g.BROWSER_BIG_HEIGHT,
         rounded(g.LIST_DETAIL_PICTURE_WIDTH, g.BROWSER_BIG_HEIGHT, g.NOTICE_FILL, radius=3))
    # The detail panel's info pills: normal (HUD blue) and blocked (grayed as the disabled rows are, never red).
    for index, border in enumerate((menu_geometry.STANDARD_OUTLINE, menu_geometry.DISABLED_OUTLINE)):
        draw(f"badge__{index}", menu_geometry.BROWSER_PILL_WIDTH, menu_geometry.BROWSER_PILL_HEIGHT,
             rounded(menu_geometry.BROWSER_PILL_WIDTH, menu_geometry.BROWSER_PILL_HEIGHT, "none", border, radius=3))
    # The lock inside the password pill.
    draw("lock", g.BROWSER_LOCK_WIDTH, g.BROWSER_LOCK_HEIGHT, svg(g.BROWSER_LOCK_WIDTH, g.BROWSER_LOCK_HEIGHT,
         f'<path d="M3 6V4.5a3 3 0 0 1 6 0V6" fill="none" stroke="{g.LOCK_COLOR}" stroke-width="1.4"/>'
         f'<rect x="1" y="6" width="10" height="7.2" rx="1.4" fill="{g.LOCK_COLOR}"/>'))

    for index, name in enumerate(GAMETYPES):
        icon = ET.parse(icons / f"{name}-nobg.svg").getroot()
        icon.set("width", str(g.BROWSER_ICON_SIZE))
        icon.set("height", str(g.BROWSER_ICON_SIZE))
        draw(f"gametype__{index}", g.BROWSER_ICON_SIZE, g.BROWSER_ICON_SIZE, ET.tostring(icon, encoding="unicode"))

    # The detail panel's gametype picture, over the map picture's top right: the same redraws at the badge's size
    # (menu_geometry), then the original "?" frame of game_type_grafix for when no game is chosen.
    badge = (menu_geometry.BROWSER_BADGE_WIDTH, menu_geometry.BROWSER_BADGE_HEIGHT)
    for index, name in enumerate(GAMETYPES + ("unknown",)):
        icon = ET.parse(icons / f"{name}-nobg.svg").getroot()
        icon.set("width", str(badge[0]))
        icon.set("height", str(badge[1]))
        draw(f"gametype_large__{index}", *badge, ET.tostring(icon, encoding="unicode"))

    # The scrim along the map picture's foot, under the server name and the gametype line: a dark band, a little
    # lighter at its top so it reads as shading of the picture, not a box.
    scrim_width, scrim_height = menu_geometry.LIST_DETAIL_PICTURE_WIDTH, menu_geometry.BROWSER_SCRIM_HEIGHT
    draw("scrim", scrim_width, scrim_height, svg(scrim_width, scrim_height,
         '<defs><linearGradient id="s" x1="0" y1="0" x2="0" y2="1">'
         f'<stop offset="0" stop-color="{g.SCRIM_COLOR}" stop-opacity="0.45"/>'
         f'<stop offset="0.35" stop-color="{g.SCRIM_COLOR}" stop-opacity="0.78"/>'
         f'<stop offset="1" stop-color="{g.SCRIM_COLOR}" stop-opacity="0.86"/></linearGradient></defs>'
         f'<rect width="{scrim_width}" height="{scrim_height}" fill="url(#s)"/>'))

    size = g.BROWSER_GAUGE_SIZE
    center, ring_width = size / 2, 3.5
    radius = center - ring_width
    circumference = 2 * math.pi * radius
    for index in range(33):
        track = (f'<circle cx="{center:g}" cy="{center:g}" r="{radius:g}" fill="none" stroke="{g.GAUGE_TRACK}" '
                 f'stroke-width="{ring_width}"/>')
        fill = ""
        if index:
            arc = circumference * index / 32
            # A whole circle avoids a round-cap seam on the fully occupied ring.
            dash = (f' stroke-dasharray="{arc:.6f} {circumference:.6f}"'
                    if index < 32 else "")
            fill = (f'<circle cx="{center:g}" cy="{center:g}" r="{radius:g}" fill="none" '
                    f'stroke="{g.GAUGE_FILL}" stroke-width="{ring_width}" stroke-linecap="round"'
                    f'{dash} transform="rotate(-90 {center:g} {center:g})"/>')
        draw(f"gauge__{index:02d}", size, size, svg(size, size, track + fill))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ART)
    parser.add_argument("--icons", type=Path, default=ART / "icons")
    args = parser.parse_args()
    generate(args.output, args.icons)
    generate_chips()
    generate_lobby()


if __name__ == "__main__":
    main()
