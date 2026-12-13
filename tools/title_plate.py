"""A menu title's plate, the soft dark shape behind its lettering: a rounded rectangle with a Gaussian edge, so that
no title shows the disc's DXT3 alpha steps (16 levels) or a blurred rectangle's shoulders. Every header picture the
menus draw gets its plate from `draw_plate`:

- tools/title_assets.py draws the disc titles (port/assets/titles): the plate is fitted to the map's alpha
  (`measure_plate`);
- `header_picture` draws the titles that are set from text (the port's own, and the PC-look screens'): the lettering
  is set in OpenCE on transparent and composited over a plate `plate_for_lettering` makes from the lettering's extent
  with the design the disc's titles share.

    python tools/title_plate.py        # draws every such picture bitmaps.xml names

Needs Pillow, NumPy and SciPy.
"""

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent

# a plate's side is cut off by the picture's edge, not softened, where the
# alpha at that edge is still above this fraction of the plate's opacity
CLIPPED = 0.25
# a picture holds a plate if at least this fraction of its texels, outside the
# text, have an alpha of PLATE_ALPHA or more (an unselected item's picture holds
# only its text's soft fringe)
PLATE_AREA = 0.05
PLATE_ALPHA = 0.25
# a plate's Gaussian tail is cut off below this alpha (of 1), so that it fades out to nothing inside the picture
# (the Xbox look's title test allows 4 of 255 at a picture's edge)
TAIL = 2 / 255


def sdf_rounded_box(shape: tuple, scale: int, box: tuple, radius: float) -> np.ndarray:
    """Signed distance (texels; negative inside) from each texel center of an
    image of shape (rows, columns) texels, drawn scale times larger, to the
    rounded rectangle box = (left, top, right, bottom) with corner radius."""
    ys = (np.arange(shape[0]) + 0.5) / scale
    xs = (np.arange(shape[1]) + 0.5) / scale
    left, top, right, bottom = box
    radius = max(0.0, min(radius, (right - left) / 2, (bottom - top) / 2))
    qx = np.abs(xs - (left + right) / 2)[None, :] - ((right - left) / 2 - radius)
    qy = np.abs(ys - (top + bottom) / 2)[:, None] - ((bottom - top) / 2 - radius)
    outside = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0))
    return outside + np.minimum(np.maximum(qx, qy), 0) - radius


def plate_alpha(shape: tuple, scale: int, parameters: np.ndarray) -> np.ndarray:
    """A plate's alpha (0 to 1): a rounded rectangle with a Gaussian edge
    (parameters: left, top, right, bottom, corner radius, edge sigma in texels,
    opacity), at texel centers of an image of shape drawn scale times larger."""
    from scipy.special import erfc

    left, top, right, bottom, radius, sigma, opacity = parameters
    distance = sdf_rounded_box(shape, scale, (left, top, right, bottom), radius)
    return opacity * 0.5 * erfc(distance / (max(sigma, 0.05) * np.sqrt(2)))


def measure_plate(image: np.ndarray, text: np.ndarray):
    """The plate behind a title as a rounded rectangle with a Gaussian edge,
    measured from the map's alpha outside text (a boolean texel mask): its
    color, and plate_alpha's parameters and clip. None where there is no
    plate. The map's alpha is DXT3's, 16 steps; the plate's drawn from this
    fit, so that its edge is smooth at any size."""
    from scipy import optimize

    alpha = image[..., 3].astype(float) / 255
    known = ~text
    if (known & (alpha >= PLATE_ALPHA)).sum() < PLATE_AREA * alpha.size:
        return None
    opacity = float(np.percentile(alpha[known], 95))
    solid = known & (alpha >= 0.5 * opacity)
    color = np.median(image[solid][:, :3].astype(float), axis=0)
    rows, columns = np.where(alpha > 0.5 * opacity)
    bounds = np.array([columns.min(), rows.min(), columns.max() + 1, rows.max() + 1], float)
    height, width = alpha.shape
    # a side the picture's edge cuts (its last texels still hold plate) is clipped
    covered = np.where(alpha > 0)
    edges = (covered[1].min(), covered[0].min(), covered[1].max() + 1, covered[0].max() + 1)
    clip = (
        alpha[:, edges[0]][known[:, edges[0]]].max(initial=0) > CLIPPED * opacity,
        alpha[edges[1], :][known[edges[1], :]].max(initial=0) > CLIPPED * opacity,
        alpha[:, edges[2] - 1][known[:, edges[2] - 1]].max(initial=0) > CLIPPED * opacity,
        alpha[edges[3] - 1, :][known[edges[3] - 1, :]].max(initial=0) > CLIPPED * opacity,
    )
    # texels the plate may have: not past a clipped side
    inside = np.ones(alpha.shape, bool)
    if clip[3]:
        inside[edges[3]:, :] = False
    if clip[1]:
        inside[:edges[1], :] = False
    if clip[0]:
        inside[:, :edges[0]] = False
    if clip[2]:
        inside[:, edges[2]:] = False
    weights = known & inside

    def residual(parameters):
        model = plate_alpha(alpha.shape, 1, parameters)
        return (model - alpha)[weights]

    low = np.array([-width, -height, 0, 0, 0.0, 0.3, 0.1])
    high = np.array([width, height, 2 * width, 2 * height, 64.0, 32.0, 1.0])
    start = np.clip(np.array([*bounds, 6.0, 4.0, opacity]), low, high)
    # a clipped side's box edge may lie beyond the picture
    fit = optimize.least_squares(residual, start, bounds=(low, high), x_scale=[8, 8, 8, 8, 4, 2, 0.1])
    return color, fit.x, clip, edges, float(np.sqrt(np.mean(fit.fun ** 2)))


def draw_plate(shape: tuple, scale: int, measured) -> np.ndarray:
    """The measured plate (measure_plate's result) as straight RGBA, float,
    shape (rows, columns) texels drawn scale times larger, 0 to 255."""
    out = np.zeros(shape + (4,))
    if measured is None:
        return out
    color, parameters, clip, edges, _ = measured
    alpha = plate_alpha(shape, scale, parameters)
    alpha = np.clip(alpha - TAIL, 0, None) * parameters[6] / max(parameters[6] - TAIL, 1e-6)
    ys = (np.arange(shape[0]) + 0.5) / scale
    xs = (np.arange(shape[1]) + 0.5) / scale
    # a clipped side ends where the map's plate does, not where the picture does
    if clip[0]:
        alpha = alpha * (xs >= edges[0])[None, :]
    if clip[1]:
        alpha = alpha * (ys >= edges[1])[:, None]
    if clip[2]:
        alpha = alpha * (xs < edges[2])[None, :]
    if clip[3]:
        # the cut fades out over BOTTOM_FADE pixels ending at the plate's edge (where the title rule sits), so the
        # picture has no luminance step there
        ramp = np.clip((edges[3] - ys) * scale / BOTTOM_FADE, 0, 1)
        alpha = alpha * (ramp * ramp * (3 - 2 * ramp))[:, None]
    out[..., :3] = color
    out[..., 3] = alpha * 255
    return out


# The design the disc's 26 title plates share, measured from their fits (the mean over them, relative to the lettering;
# the spread is a texel or less, apart from the right edge's 1.7): the left edge a texel before the lettering, the
# right 10.4 past it, the top 5.4 above its capitals, cut square 3.4 below them, an edge sigma of 12.1 texels, 84% of
# a dark navy, drawn as a capsule.
PAD_LEFT = -1.0
PAD_RIGHT = 10.4
TOP_ABOVE = 5.4
CUT_BELOW = 3.4
EDGE_SIGMA = 12.1
OPACITY = 0.84
COLOR = (0.0, 25.0, 46.0)
# a title is set smaller, in steps of this fraction, until its plate fades out inside the picture (the most alpha, of
# 255, its first and last columns and its top row may keep)
SHRINK = 0.98
# where the lettering's ink starts, in map texels: the disc titles' (the port's set titles used to start 1.75 later)
INK_LEFT = 29.75
EDGE_ALPHA = 4
# the pixels over which a plate's square-cut bottom fades out: its steepest step over a mid-blue backdrop is then
# about a level of luminance
BOTTOM_FADE = 48
# a header picture is 64 units high (512 wide, 1024 for the longest)
HEADER_UNITS = 64


def plate_for_lettering(extent: tuple, columns: float) -> tuple:
    """The plate behind lettering that spans extent = (left, top, right, bottom) map texels (its capitals), in
    measure_plate's form (color, parameters, clip, edges, fit error), in a picture `columns` texels wide."""
    left, top, right, bottom = extent
    box = (left + PAD_LEFT, top - TOP_ABOVE, right + PAD_RIGHT, bottom + CUT_BELOW + 2 * EDGE_SIGMA)
    parameters = np.array([*box, box[3] - box[1], EDGE_SIGMA, OPACITY])
    cut = bottom + CUT_BELOW
    return np.array(COLOR), parameters, (False, False, False, True), (0, 0, columns, cut), 0.0


def header_scale(image: np.ndarray) -> int:
    """How many pixels a map texel is in a header picture (64 units high)."""
    scale, remainder = divmod(image.shape[0], HEADER_UNITS)
    if remainder or scale < 1:
        raise ValueError(f"not a header picture: {image.shape[1]}x{image.shape[0]}")
    return scale


def lettering_extent(coverage: np.ndarray, scale: int) -> tuple:
    """(left, top, right, bottom) in map texels of the texels with a coverage over half."""
    rows, columns = np.where(coverage > 0.5)
    return (columns.min() / scale, rows.min() / scale, (columns.max() + 1) / scale, (rows.max() + 1) / scale)


def set_lettering(text: str, font, scale: int, shape: tuple) -> np.ndarray:
    """The text on transparent (RGBA float) with its drawn ink starting at INK_LEFT: placed from the ink mask, not
    the font's bearing, which moves the first letter by up to two units."""
    from PIL import Image, ImageDraw

    import port_settings

    top = port_settings.TITLE_TOP * scale - font.getbbox("H")[1]
    left = 0.0
    for _ in range(2):
        image = Image.new("RGBA", shape[::-1], (0, 0, 0, 0))
        ImageDraw.Draw(image).text((INK_LEFT * scale + left, top), text, font=font, fill=port_settings.TITLE_COLOR)
        letters = np.asarray(image).astype(float)
        drawn = lettering_extent(letters[..., 3] / 255, scale)[0]
        left += (INK_LEFT - drawn) * scale
    return letters


def header_picture(text: str, scale: int = 4) -> np.ndarray:
    """A title picture (RGBA uint8, 512 by 64 units at scale): the text set in OpenCE on transparent, at the port's
    one title size and place (port_settings.TITLE_*), over `draw_plate`'s plate. A title too long for its plate to
    fade out inside the picture is set smaller until it does."""
    import port_settings
    from PIL import ImageFont

    face = ROOT / "port/assets/fonts/OpenCE-Regular.ttf"
    # BASIC layout, not Raqm: the same letters on every machine, whichever text library Pillow was built with
    probe = ImageFont.truetype(str(face), 1000, layout_engine=ImageFont.Layout.BASIC)
    _, h_top, _, h_bottom = probe.getbbox("H")
    shape = (HEADER_UNITS * scale, 512 * scale)
    cap = port_settings.TITLE_CAP
    while True:
        font = ImageFont.truetype(str(face), round(cap * scale * 1000 / (h_bottom - h_top)),
                                  layout_engine=ImageFont.Layout.BASIC)
        letters = set_lettering(text, font, scale, shape)
        coverage = letters[..., 3] / 255
        plate = draw_plate(shape, scale, plate_for_lettering(lettering_extent(coverage, scale), shape[1] / scale))
        plate_a = plate[..., 3] / 255
        alpha = coverage + plate_a * (1 - coverage)
        rgb = letters[..., :3] * coverage[..., None] + plate[..., :3] * (plate_a * (1 - coverage))[..., None]
        rgb = np.where(alpha[..., None] > 1e-4, rgb / np.maximum(alpha[..., None], 1e-4), 0)
        picture = np.clip(np.round(np.concatenate([rgb, alpha[..., None] * 255], axis=-1)), 0, 255).astype(np.uint8)
        edge = max(picture[0, :, 3].max(), picture[:, 0, 3].max(), picture[:, -1, 3].max())
        if edge <= EDGE_ALPHA or cap < port_settings.TITLE_CAP / 2:
            return picture
        cap *= SHRINK


def header_texts(menus: Path = None) -> dict:
    """png path -> text of every header picture bitmaps.xml names (the text is tools/menu_titles.py's: None for one
    that is not a generated screen's title)."""
    from xml.etree import ElementTree as ET

    import menu_titles

    menus = Path(menus) if menus else ROOT / "port/assets/menus"
    texts = {}
    for bitmap in ET.parse(menus / "xbox/bitmaps.xml").getroot().iter("bitmap"):
        name = bitmap.get("name", "")
        leaf = name.rsplit("/", 1)[-1]
        if not leaf.startswith("header_"):
            continue
        text = menu_titles.VISR.get(name)
        for frame in bitmap.iter("frame"):
            texts[menus / frame.get("png")] = text
    return texts


def header_pictures(menus: Path = None) -> list:
    """The PNGs of every header picture bitmaps.xml names for a title set from text."""
    return [path for path, text in header_texts(menus).items() if text is not None]


def draw_headers(menus: Path = None) -> int:
    """Draws every header picture bitmaps.xml names for a generated screen's title (tools/menu_titles.py)."""
    from PIL import Image

    drawn = 0
    for path, text in header_texts(menus).items():
        if text is None:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(header_picture(text), "RGBA").save(path, optimize=True)
        drawn += 1
    return drawn


def main() -> None:
    print(f"{draw_headers()} header pictures drawn")


if __name__ == "__main__":
    main()
