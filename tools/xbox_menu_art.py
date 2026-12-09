#!/usr/bin/env python3
"""Draw the Xbox look's fallback art: button glyphs, row outline, the redrawn pictures and the titles the game has no
picture for (needs rsvg-convert).

    python3 tools/xbox_menu_art.py

The files are written to port/assets/menus/xbox/art.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess

import menu_geometry

ROOT = Path(__file__).resolve().parents[1]
MENUS = ROOT / 'port/assets/menus'


def browser_art(output):
    """Fallback redraws for map button art and a row outline with inset caps."""
    letters = {
        'a': 'M7 18 L11 8 L15 18 M8.5 15 H13.5',
        'b': 'M8 8 V18 H12 Q17 18 15 14 Q14 12 11 13 H8 M8 8 H12 Q17 8 15 11 Q14 13 11 13',
        'x': 'M7 8 L15 18 M15 8 L7 18',
        'y': 'M7 8 L11 13 L15 8 M11 13 V18',
    }
    colors = {'a': '#24852f', 'b': '#ba222d', 'x': '#247dc0', 'y': '#d4a124'}
    for button, path in letters.items():
        svg = output / f'{button}_butn.svg'
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">'
                       '<defs><linearGradient id="shine" x2="0.8" y2="1">'
                       '<stop stop-color="#ffffff" stop-opacity=".65"/><stop offset="1" stop-opacity=".3"/>'
                       '</linearGradient></defs>'
                       f'<ellipse cx="10.5" cy="13" rx="8.5" ry="11" fill="{colors[button]}" stroke="#ddd"/>'
                       '<ellipse cx="10.5" cy="13" rx="7.5" ry="10" fill="url(#shine)"/>'
                       f'<path d="{path}" fill="none" stroke="white" stroke-width="1.6" stroke-linecap="round" '
                       'stroke-linejoin="round"/></svg>\n')
        subprocess.run(['rsvg-convert', '--zoom', '4', '--output', str(output / f'{button}_butn.png'),
                        str(svg)], check=True)


# the pictures of the profile editor and multiplayer rows that ship as our own art (xbox/art/<name>.svg, 512 by 256):
# AUDIO, VIDEO, INTERNET (also NETWORK and DIRECT LINK), and the PC look's ABOUT emblem and MOUSE drawing
REDRAWS = ('audio', 'video', 'internet', 'internet_off', 'about', 'mouse')


def redraw_art(output):
    """The redraws' PNGs, at 4 times their drawing's size as the other pictures are."""
    for name in REDRAWS:
        subprocess.run(['rsvg-convert', '--zoom', '4', '--output', str(output / f'{name}.png'),
                        str(output / f'{name}.svg')], check=True)


# the VISR helmet beside every screen's title, drawn in the menus' outline style (xbox/art/visr_title_icon.svg, 64 by 64
# with the helmet in the middle 52 by 39 and room for its glow). The helmet is as tall as the titles' capitals
# (22 menu units), so the picture is 22 * 64 / 39 = 36 units square, drawn at 4 times that.
ICON_SOURCE = MENUS / 'xbox/art/visr_title_icon.svg'
TITLE_ICON, TITLE_ICON_SIZE = 'visr_title_icon', 36


def title_icon(output, source=ICON_SOURCE):
    """The helmet drawing rendered to its picture."""
    size = TITLE_ICON_SIZE * 4
    subprocess.run(['rsvg-convert', '--width', str(size), '--height', str(size), '--output',
                    str(output / f'{TITLE_ICON}.png'), str(source)], check=True)


def toggle_art(output):
    """A pill of menu_geometry's switch size, rasterized at 4x for larger displays."""
    width, height = menu_geometry.SWITCH_WIDTH, menu_geometry.SWITCH_HEIGHT
    for on in (0, 1):
        svg = output / f'toggle_switch__{on}.svg'
        color = '#4ea0ff' if on else '#424b57'
        radius = height / 2
        center = width - radius if on else radius
        svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
                       f'viewBox="0 0 {width} {height}">'
                       f'<rect width="{width}" height="{height}" rx="{radius}" fill="{color}"/>'
                       f'<circle cx="{center}" cy="{radius}" r="{radius - 2}" fill="#fff"/></svg>\n')
        subprocess.run(['rsvg-convert', '--zoom', '4', '--output',
                        str(output / f'toggle_switch__{on}.png'), str(svg)], check=True)


# Option row pitch in menu units; matches HALO_DROPDOWN_PITCH in halo_menu_dropdown.h.
DROPDOWN_PITCH = 52


def dropdown_art(output):
    """Menu-blue pointer controls; panel frames keep the 1.5-unit border at every height."""
    from PIL import Image

    shapes = [
        ('dropdown_chevron', 12, 8,
         '<path d="M2 2 L6 6 L10 2" fill="none" stroke="#4ea0ff" stroke-width="2"/>'),
        ('dropdown_check', 12, 12,
         '<path d="M2 6 L5 9 L10 3" fill="none" stroke="#fff" stroke-width="2"/>'),
    ]
    for rows in range(1, 8):
        height = rows * DROPDOWN_PITCH + 3
        shapes.append((f'dropdown_panel__{rows - 1}', 165, height,
                       f'<rect x=".75" y=".75" width="163.5" height="{height - 1.5}" '
                       'fill="#001125" stroke="#4ea0ff" stroke-width="1.5"/>'))
    for name, width, height, shape in shapes:
        svg = output / f'{name}.svg'
        svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
                       f'viewBox="0 0 {width} {height}">{shape}</svg>\n')
        png = output / f'{name}.png'
        subprocess.run(['rsvg-convert', '--zoom', '4', '--output', str(png), str(svg)], check=True)
        # rsvg-convert drops the alpha channel from fully opaque art; embed_assets.py needs RGBA.
        Image.open(png).convert('RGBA').save(png)


def slider_art(output):
    """Slider track pieces and a white 15-unit thumb with a soft blue halo."""
    from PIL import Image
    shapes = [
        ('slider_track', 1, 5, '<rect width="1" height="5" fill="#17304d"/>'),
        ('slider_fill', 1, 5, '<rect width="1" height="5" fill="#4ea0ff"/>'),
        ('slider_thumb', 25, 25,
         '<defs><radialGradient id="halo"><stop offset="0.5" stop-color="#4ea0ff" stop-opacity=".6"/>'
         '<stop offset="1" stop-color="#4ea0ff" stop-opacity="0"/></radialGradient></defs>'
         '<circle cx="12.5" cy="12.5" r="12.5" fill="url(#halo)"/>'
         '<circle cx="12.5" cy="12.5" r="7.5" fill="#fff"/>'),
    ]
    for name, width, height, shape in shapes:
        svg = output / f'{name}.svg'
        svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
                       f'viewBox="0 0 {width} {height}">{shape}</svg>\n')
        png = svg.with_suffix('.png')
        subprocess.run(['rsvg-convert', '--zoom', '4', '--output', str(png), str(svg)], check=True)
        Image.open(png).convert('RGBA').save(png)


# the map tile's own darks: an unpictured tile's fill, and the shade a pictured tile's name is drawn over
MAP_GRID_SHADE, MAP_GRID_SHADE_OPACITY = '#000000', 0.85
MAP_GRID_GLOW = 8  # how far the focus outline's glow reaches outside the tile


def map_grid_tile_shapes():
    """The tile shapes the map strip draws, prefix -> tile width: the narrow tiles and the wide ones a short list
    shows (tools/menu_geometry.py MAP_GRID_WIDE_*); both are MAP_GRID_TILE_HEIGHT high."""
    g = menu_geometry
    return {'map_grid': g.MAP_GRID_TILE_WIDTH, 'map_grid_wide': g.MAP_GRID_WIDE_TILE_WIDTH}


def map_grid_shapes():
    """The map tile strip's art (tools/menu_geometry.py MAP_GRID_*), for each tile shape: name -> (width, height,
    svg shapes). The focus is the disc panel's outline color around the tile with a glow outside it; a tile without
    a picture is the disc panel's fill and outline; the shade is a tile's darkened foot."""
    shapes = {}
    for prefix, width in map_grid_tile_shapes().items():
        for leaf, art in map_grid_shape(width).items():
            shapes[prefix + leaf] = art
    return shapes


def map_grid_shape(width):
    g = menu_geometry
    height, glow = g.MAP_GRID_TILE_HEIGHT, MAP_GRID_GLOW
    outline = (f'<rect x="{glow}" y="{glow}" width="{width}" height="{height}" rx="2" fill="none" '
               f'stroke="{g.STANDARD_FOCUS_OUTLINE}"')
    return {
        '_focus': (width + 2 * glow, height + 2 * glow,
                           '<defs><filter id="glow" x="-30%" y="-30%" width="160%" height="160%">'
                           '<feGaussianBlur stdDeviation="3"/></filter></defs>'
                           f'{outline} stroke-width="5" opacity=".8" filter="url(#glow)"/>'
                           f'{outline} stroke-width="2.5"/>'),
        '_no_art': (width, height,
                            f'<rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="2" '
                            f'fill="{g.STANDARD_PANEL_FILL}" stroke="{g.STANDARD_OUTLINE}" '
                            f'stroke-width="{g.LIST_DETAIL_BORDER}"/>'),
        '_shade': (width, g.MAP_GRID_LABEL_HEIGHT,
                           '<defs><linearGradient id="shade" x1="0" y1="0" x2="0" y2="1">'
                           f'<stop stop-color="{MAP_GRID_SHADE}" stop-opacity="0"/>'
                           f'<stop offset="1" stop-color="{MAP_GRID_SHADE}" stop-opacity="{MAP_GRID_SHADE_OPACITY}"/>'
                           f'</linearGradient></defs><rect width="{width}" height="{g.MAP_GRID_LABEL_HEIGHT}" '
                           'fill="url(#shade)"/>'),
    }


def map_grid_art(output):
    from PIL import Image
    for name, (width, height, shape) in map_grid_shapes().items():
        svg = output / f'{name}.svg'
        svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
                       f'viewBox="0 0 {width} {height}">{shape}</svg>\n')
        png = svg.with_suffix('.png')
        subprocess.run(['rsvg-convert', '--zoom', '4', '--output', str(png), str(svg)], check=True)
        # rsvg-convert drops the alpha channel from fully opaque art; embed_assets.py needs RGBA.
        Image.open(png).convert('RGBA').save(png)
def generate(menus=MENUS):
    menus = Path(menus)
    output = menus / 'xbox/art'
    output.mkdir(parents=True, exist_ok=True)
    toggle_art(output)
    dropdown_art(output)
    slider_art(output)
    browser_art(output)
    map_grid_art(output)
    redraw_art(output)
    title_icon(output)
    # the titles the game has no picture for at the standard size (xbox/art/header_*.png) are drawn with the others
    import sys
    sys.path.insert(0, str(ROOT / 'tools'))
    import title_plate
    title_plate.draw_headers(menus)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--menus', type=Path, default=MENUS, help='menu assets folder')
    generate(parser.parse_args().menus)


if __name__ == '__main__':
    main()
