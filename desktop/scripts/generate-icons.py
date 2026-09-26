"""Generate the open Friday application icons from one geometry definition.

There is no SVG rasteriser in this toolchain (no cairosvg, no sharp), so the
mark is described once here and emitted three ways:

    build/icon.svg   vector source, for documentation and future edits
    build/icon.png   512x512, used by the Linux packages
    build/icon.ico   multi-size Windows icon used by NSIS/portable builds

The mark: a rounded tile carrying an "F" whose enclosing ring is deliberately
open at the top-right, with a spark sitting in that gap — "open" made literal.
The in-app vector version lives in
``frontend/src/components/brand/FridayLogo.tsx`` and repeats this geometry in a
single colour so it inherits the current theme.

Invoked by ``npm run build:icons`` through generate-icons.mjs, which runs it
with the verified release environment. It can also be run directly with any
Python that has Pillow:

    python desktop/scripts/generate-icons.py
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw

# Canvas is 512; every coordinate below is expressed against that so the SVG and
# the raster share one set of numbers.
SIZE = 512
# Drawn at 4x and downsampled — Pillow has no antialiased vector rasteriser, so
# supersampling is what keeps the curves clean at 16px.
SCALE = 4

TILE_RADIUS = 112
BRAND = (79, 70, 229)        # indigo-600, matches --friday-accent-600
BRAND_DEEP = (67, 56, 202)   # indigo-700, used for the ring so it reads as depth
GLYPH = (255, 255, 255)
SPARK = (165, 180, 252)      # indigo-300

# Open ring: a rounded square missing its top-right corner.
RING_BOX = (104, 104, 408, 408)
RING_RADIUS = 74
RING_WIDTH = 26
# The gap runs from the top edge at x=300 round to the right edge at y=196.
RING_GAP_TOP_X = 300
RING_GAP_RIGHT_Y = 196

# "F": a stem with two arms, all round-capped.
STROKE = 34
STEM_X = 196
STEM_TOP = 186
STEM_BOTTOM = 330
ARM_TOP_Y = 186
ARM_TOP_END = 300
ARM_MID_Y = 258
ARM_MID_END = 276

SPARK_CENTRE = (392, 120)
SPARK_RADIUS = 34


def _rounded_ring_with_gap(draw: ImageDraw.ImageDraw, s: int) -> None:
    """Stroke the closed ring, then punch the top-right corner out of it.

    Stroking it as separate arcs and lines leaves visible seams where they meet,
    because Pillow's ``arc`` width grows inward while ``line`` width grows
    symmetrically. Drawing one ``rounded_rectangle`` outline and erasing the gap
    with the tile colour keeps the join perfect.
    """

    x0, y0, x1, y1 = (v * s for v in RING_BOX)
    w = RING_WIDTH * s
    half = w // 2
    top_gap = RING_GAP_TOP_X * s
    right_gap = RING_GAP_RIGHT_Y * s

    draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=RING_RADIUS * s,
        outline=BRAND_DEEP,
        width=w,
    )
    # Erase the top-right corner: the box below fully contains that corner arc
    # plus the stub of the top and right edges leading into it.
    draw.rectangle(
        [top_gap, y0 - w, x1 + w, right_gap],
        fill=BRAND,
    )
    # Round off the two cut ends so the gap reads as intentional, not clipped.
    # The outline grows inward from the box, so the stroke centres sit half a
    # width inside each edge.
    for cx, cy in ((top_gap, y0 + half), (x1 - half, right_gap)):
        draw.ellipse([cx - half, cy - half, cx + half, cy + half], fill=BRAND_DEEP)


def _glyph(draw: ImageDraw.ImageDraw, s: int, *, scale: float = 1.0) -> None:
    """Draw the F, optionally enlarged about the tile centre."""

    w = int(STROKE * s * scale)
    half = w // 2
    mid = SIZE / 2

    def at(value: float, axis_mid: float = mid) -> int:
        return int((axis_mid + (value - axis_mid) * scale) * s)

    def bar(a: tuple[int, int], b: tuple[int, int]) -> None:
        ax, ay = at(a[0]), at(a[1])
        bx, by = at(b[0]), at(b[1])
        draw.line([(ax, ay), (bx, by)], fill=GLYPH, width=w)
        # Explicit round caps: Pillow's line ends are square.
        for cx, cy in ((ax, ay), (bx, by)):
            draw.ellipse([cx - half, cy - half, cx + half, cy + half], fill=GLYPH)

    bar((STEM_X, STEM_TOP), (STEM_X, STEM_BOTTOM))
    bar((STEM_X, ARM_TOP_Y), (ARM_TOP_END, ARM_TOP_Y))
    bar((STEM_X, ARM_MID_Y), (ARM_MID_END, ARM_MID_Y))


def render_png(*, simplified: bool = False) -> Image.Image:
    """Render the mark at 512.

    ``simplified`` drops the ring and enlarges the glyph. Below about 32px the
    ring's 26-unit stroke collapses into a smudge and crowds the F, so the small
    entries in the .ico get this variant instead of a downscaled full mark.
    """

    s = SCALE
    canvas = Image.new("RGBA", (SIZE * s, SIZE * s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        [0, 0, SIZE * s - 1, SIZE * s - 1], radius=TILE_RADIUS * s, fill=BRAND
    )
    if not simplified:
        _rounded_ring_with_gap(draw, s)
    _glyph(draw, s, scale=1.45 if simplified else 1.0)

    cx, cy = SPARK_CENTRE[0] * s, SPARK_CENTRE[1] * s
    r = SPARK_RADIUS * s
    if simplified:
        # Keep the spark clear of the enlarged glyph, and make it big enough to
        # survive a 16px downsample as a distinct dot.
        cx, cy, r = int(410 * s), int(112 * s), int(46 * s)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=SPARK)
    return canvas.resize((SIZE, SIZE), Image.LANCZOS)


SVG = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}" role="img" aria-label="open Friday">
  <rect width="{SIZE}" height="{SIZE}" rx="{TILE_RADIUS}" fill="#4f46e5"/>
  <path d="M{RING_GAP_TOP_X} {RING_BOX[1]}H{RING_BOX[0] + RING_RADIUS}A{RING_RADIUS} {RING_RADIUS} 0 0 0 {RING_BOX[0]} {RING_BOX[1] + RING_RADIUS}V{RING_BOX[3] - RING_RADIUS}A{RING_RADIUS} {RING_RADIUS} 0 0 0 {RING_BOX[0] + RING_RADIUS} {RING_BOX[3]}H{RING_BOX[2] - RING_RADIUS}A{RING_RADIUS} {RING_RADIUS} 0 0 0 {RING_BOX[2]} {RING_BOX[3] - RING_RADIUS}V{RING_GAP_RIGHT_Y}"
        fill="none" stroke="#4338ca" stroke-width="{RING_WIDTH}" stroke-linecap="round"/>
  <path d="M{STEM_X} {STEM_BOTTOM}V{STEM_TOP}H{ARM_TOP_END}" fill="none" stroke="#fff"
        stroke-width="{STROKE}" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M{STEM_X} {ARM_MID_Y}H{ARM_MID_END}" fill="none" stroke="#fff"
        stroke-width="{STROKE}" stroke-linecap="round"/>
  <circle cx="{SPARK_CENTRE[0]}" cy="{SPARK_CENTRE[1]}" r="{SPARK_RADIUS}" fill="#a5b4fc"/>
</svg>
"""


def main() -> None:
    build = Path(__file__).resolve().parent.parent / "build"
    build.mkdir(parents=True, exist_ok=True)

    full = render_png()
    small = render_png(simplified=True)
    full.save(build / "icon.png")

    # Windows chooses the entry closest to the size it needs, so each entry is
    # drawn rather than downscaled from one bitmap: the small ones use the
    # ring-less variant, the large ones the full mark.
    frames = [(size, small) for size in (16, 24, 32)]
    frames += [(size, full) for size in (48, 64, 128, 256)]
    write_ico(build / "icon.ico", frames)

    # Path.write_text() otherwise uses the platform newline on Windows and
    # silently reintroduces CRLF into this tracked text asset after every build.
    (build / "icon.svg").write_text(SVG, encoding="utf-8", newline="\n")
    print(f"wrote {build / 'icon.png'}, {build / 'icon.ico'}, {build / 'icon.svg'}")


def write_ico(path: Path, frames: list[tuple[int, Image.Image]]) -> None:
    """Write a multi-size .ico with distinct artwork per entry.

    Pillow's own ICO writer derives every entry from one bitmap (``sizes=``) and
    ignores ``append_images``, which would force the small entries to be
    downscales of the full mark. The container is simple enough to emit
    directly: a 6-byte ICONDIR, one 16-byte ICONDIRENTRY per image, then the
    payloads. Entries are PNG-encoded, which Windows has accepted since Vista.
    """

    import struct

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
            0,   # palette size: 0 for truecolour
            0,   # reserved
            1,   # colour planes
            32,  # bits per pixel
            len(data),
            offset,
        )
        offset += len(data)
    path.write_bytes(header + directory + b"".join(data for _size, data in payloads))


if __name__ == "__main__":
    main()
