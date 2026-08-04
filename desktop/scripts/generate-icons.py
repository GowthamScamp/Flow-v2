"""Generate native desktop icons from Orion's flat vector mark.

The SVG remains the editable source of truth. Pillow draws the same geometry at
high resolution so Windows receives a multi-size ICO and Linux receives a
512-pixel PNG without adding a platform-specific vector rasterizer dependency.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
CANVAS = 1024
SCALE = CANVAS / 512


def p(value: float) -> int:
    return round(value * SCALE)


def render() -> Image.Image:
    image = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (0, 0, CANVAS - 1, CANVAS - 1),
        radius=p(112),
        fill="#5857c8",
    )
    draw.arc(
        (p(90), p(90), p(422), p(422)),
        start=324,
        end=674,
        fill="#f7f7fb",
        width=p(30),
    )
    draw.polygon(
        [(p(312), p(77)), (p(403), p(97)), (p(346), p(169))],
        fill="#f7f7fb",
    )
    draw.line(
        [(p(137), p(294)), (p(233), p(243)), (p(294), p(272)), (p(369), p(222))],
        fill="#c8c9ff",
        width=p(22),
        joint="curve",
    )
    for x, y, radius in ((151, 286, 29), (234, 242, 29), (297, 270, 29), (371, 220, 19)):
        draw.ellipse(
            (p(x - radius), p(y - radius), p(x + radius), p(y + radius)),
            fill="#ffffff",
        )
    return image


def main() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    source = render()
    png = source.resize((512, 512), Image.Resampling.LANCZOS)
    png.save(BUILD / "icon.png", optimize=True)
    source.save(
        BUILD / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Generated {BUILD / 'icon.png'} and {BUILD / 'icon.ico'}")


if __name__ == "__main__":
    main()
