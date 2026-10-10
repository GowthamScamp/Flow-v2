"""Generate the Flow application icons from one geometry definition.

There is no SVG rasteriser in this toolchain (no cairosvg, no sharp), so the
mark is described once here and emitted three ways:

    build/icon.svg   vector source, for documentation and future edits
    build/icon.png   512x512, used by the Linux packages and the window icon
    build/icon.ico   multi-size Windows icon used by NSIS/portable builds

It also writes ``frontend/public/favicon.svg``, the browser tab icon.

The mark: three waves running left to right across a rounded indigo tile, the
middle one bright and the outer two softer, so it reads as moving water --
work that flows. The in-app vector version lives in
``frontend/src/components/brand/FlowLogo.tsx`` and repeats this geometry in a
single colour so it inherits the current theme.

Invoked by ``npm run build:icons`` through generate-icons.mjs, which runs it
with the verified release environment. It can also be run directly with any
Python that has Pillow:

    python desktop/scripts/generate-icons.py
"""

from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

# Canvas is 512; every coordinate below is expressed against that so the SVG and
# the raster share one set of numbers.
SIZE = 512
# Drawn at 4x and downsampled -- Pillow has no antialiased vector rasteriser, so
# supersampling is what keeps the curves clean at 16px.
SCALE = 4

TILE_RADIUS = 112
TILE_TOP = (99, 102, 241)  # indigo-500
TILE_BOTTOM = (67, 56, 202)  # indigo-700

# Each wave is two cubic Bezier segments (one full period), from x=120 to x=392
# about a centre line y: up over the first half, down over the second.
WAVE_LEFT, WAVE_MID, WAVE_RIGHT = 120, 256, 392
WAVE_AMPLITUDE = 48
STROKE = 34
WAVES = [
    # (centre y, colour)
    (184, (199, 210, 254)),  # indigo-200
    (256, (255, 255, 255)),
    (328, (165, 180, 252)),  # indigo-300
]

# Small sizes: two thicker waves with more amplitude, so they survive 16px.
SMALL_WAVES = [(212, (255, 255, 255)), (316, (199, 210, 254))]
SMALL_STROKE = 58
SMALL_AMPLITUDE = 56
SMALL_LEFT, SMALL_RIGHT = 96, 416


def _segments(
    y: float, amplitude: float, left: float, right: float
) -> list[tuple[tuple[float, float], ...]]:
    mid = (left + right) / 2
    quarter = (right - left) / 4
    control = quarter * 0.74
    return [
        (
            (left, y),
            (left + control, y - amplitude),
            (mid - control, y - amplitude),
            (mid, y),
        ),
        (
            (mid, y),
            (mid + control, y + amplitude),
            (right - control, y + amplitude),
            (right, y),
        ),
    ]


def _bezier(points: tuple[tuple[float, float], ...], t: float) -> tuple[float, float]:
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = points
    u = 1 - t
    return (
        u**3 * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x3,
        u**3 * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y3,
    )


def _stroke_wave(
    draw: ImageDraw.ImageDraw,
    s: int,
    y: float,
    colour: tuple[int, int, int],
    *,
    width: float,
    amplitude: float,
    left: float,
    right: float,
) -> None:
    """Stamp round dots densely along the curve: round caps and joins for free."""

    radius = width * s / 2
    for segment in _segments(y, amplitude, left, right):
        for step in range(0, 401):
            x, py = _bezier(segment, step / 400)
            cx, cy = x * s, py * s
            draw.ellipse(
                [cx - radius, cy - radius, cx + radius, cy + radius], fill=colour
            )


def _tile(s: int) -> Image.Image:
    """A vertical indigo gradient, clipped to the rounded tile."""

    size = SIZE * s
    gradient = Image.new("RGBA", (1, size))
    for row in range(size):
        t = row / (size - 1)
        gradient.putpixel(
            (0, row),
            tuple(round(a + (b - a) * t) for a, b in zip(TILE_TOP, TILE_BOTTOM))
            + (255,),
        )
    gradient = gradient.resize((size, size))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=TILE_RADIUS * s, fill=255
    )
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    tile.paste(gradient, (0, 0), mask)
    return tile


def render_png(*, simplified: bool = False) -> Image.Image:
    """Render the mark at 512.

    ``simplified`` draws two heavier waves. Below about 32px three 34-unit
    strokes merge into a single smear, so the small entries in the .ico get this
    variant instead of a downscaled full mark.
    """

    s = SCALE
    canvas = _tile(s)
    draw = ImageDraw.Draw(canvas)
    if simplified:
        for y, colour in SMALL_WAVES:
            _stroke_wave(
                draw,
                s,
                y,
                colour,
                width=SMALL_STROKE,
                amplitude=SMALL_AMPLITUDE,
                left=SMALL_LEFT,
                right=SMALL_RIGHT,
            )
    else:
        for y, colour in WAVES:
            _stroke_wave(
                draw,
                s,
                y,
                colour,
                width=STROKE,
                amplitude=WAVE_AMPLITUDE,
                left=WAVE_LEFT,
                right=WAVE_RIGHT,
            )
    return canvas.resize((SIZE, SIZE), Image.LANCZOS)


def _wave_path(y: float, amplitude: float, left: float, right: float) -> str:
    first, second = _segments(y, amplitude, left, right)

    def point(p: tuple[float, float]) -> str:
        return f"{p[0]:g} {p[1]:g}"

    return (
        f"M{point(first[0])}C{point(first[1])} {point(first[2])} {point(first[3])}"
        f"S{point(second[2])} {point(second[3])}"
    )


def _hex(colour: tuple[int, int, int]) -> str:
    return "#" + "".join(f"{c:02x}" for c in colour)


def svg() -> str:
    waves = "\n".join(
        f'  <path d="{_wave_path(y, WAVE_AMPLITUDE, WAVE_LEFT, WAVE_RIGHT)}" fill="none" '
        f'stroke="{_hex(colour)}" stroke-width="{STROKE}" stroke-linecap="round"/>'
        for y, colour in WAVES
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}" role="img" aria-label="Flow">
  <defs>
    <linearGradient id="tile" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{_hex(TILE_TOP)}"/>
      <stop offset="1" stop-color="{_hex(TILE_BOTTOM)}"/>
    </linearGradient>
  </defs>
  <rect width="{SIZE}" height="{SIZE}" rx="{TILE_RADIUS}" fill="url(#tile)"/>
{waves}
</svg>
"""


def write_ico(path: Path, frames: list[tuple[int, Image.Image]]) -> None:
    """Write a multi-size .ico with distinct artwork per entry.

    Pillow's own ICO writer derives every entry from one bitmap (``sizes=``) and
    ignores ``append_images``, which would force the small entries to be
    downscales of the full mark. The container is simple enough to emit
    directly: a 6-byte ICONDIR, one 16-byte ICONDIRENTRY per image, then the
    payloads. Entries are PNG-encoded, which Windows has accepted since Vista.
    """

    payloads = []
    for size, source in frames:
        buffer = io.BytesIO()
        source.resize((size, size), Image.LANCZOS).save(buffer, format="PNG")
        payloads.append((size, buffer.getvalue()))

    header = struct.pack("<HHH", 0, 1, len(payloads))
    offset = len(header) + 16 * len(payloads)
    directory = b""
    for size, data in payloads:
        directory += struct.pack(
            "<BBBBHHII",
            0 if size >= 256 else size,  # 0 means 256 in the ICO header
            0 if size >= 256 else size,
            0,  # palette size: 0 for truecolour
            0,  # reserved
            1,  # colour planes
            32,  # bits per pixel
            len(data),
            offset,
        )
        offset += len(data)
    path.write_bytes(header + directory + b"".join(data for _size, data in payloads))


def main() -> None:
    here = Path(__file__).resolve().parent
    build = here.parent / "build"
    build.mkdir(parents=True, exist_ok=True)

    full = render_png()
    small = render_png(simplified=True)
    full.save(build / "icon.png")

    # Windows chooses the entry closest to the size it needs, so each entry is
    # drawn rather than downscaled from one bitmap: the small ones use the
    # two-wave variant, the large ones the full mark.
    frames = [(size, small) for size in (16, 24, 32)]
    frames += [(size, full) for size in (48, 64, 128, 256)]
    write_ico(build / "icon.ico", frames)

    # Path.write_text() otherwise uses the platform newline on Windows and
    # silently reintroduces CRLF into these tracked text assets on every build.
    (build / "icon.svg").write_text(svg(), encoding="utf-8", newline="\n")
    public = here.parent.parent / "frontend" / "public"
    public.mkdir(parents=True, exist_ok=True)
    (public / "favicon.svg").write_text(svg(), encoding="utf-8", newline="\n")
    print(
        f"wrote {build / 'icon.png'}, {build / 'icon.ico'}, {build / 'icon.svg'}, "
        f"{public / 'favicon.svg'}"
    )


if __name__ == "__main__":
    main()
