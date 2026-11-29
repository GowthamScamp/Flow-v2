"""Screenshots made ready for a vision model.

A full desktop capture is several megabytes of PNG at 1920 pixels or more
across. A model reads it no better than a 1280-pixel JPEG, which is a tenth of
the size: fewer tokens per image, smaller requests and attachments. Every
screenshot a tool hands the model goes through :func:`prepare_screenshot`.
"""

from __future__ import annotations

import io

from PIL import Image, UnidentifiedImageError

#: The longest side a screenshot is sent at, in pixels.
DEFAULT_MAX_PX = 1280
#: JPEG quality: text on screen stays legible, and the file stays small.
DEFAULT_QUALITY = 80
#: What a transparent area becomes, since JPEG has no transparency.
_BACKGROUND = (255, 255, 255)


def prepare_screenshot(
    image_bytes: bytes,
    max_px: int = DEFAULT_MAX_PX,
    quality: int = DEFAULT_QUALITY,
) -> tuple[bytes, int, int]:
    """A screenshot as a JPEG whose longest side is at most ``max_px``.

    The aspect ratio is kept, and a smaller image is never enlarged: scaling up
    would add bytes and no detail. Returns the JPEG bytes and the width and
    height they hold, which a tool needs to map the model's coordinates back
    to the screen.

    Raises ValueError for bytes that are not an image Pillow can read (or one
    too large to decode safely), or for a size or quality out of range.
    """

    if max_px < 1:
        raise ValueError("max_px must be at least 1")
    if not 1 <= quality <= 95:
        # Pillow's own advice: above 95 the file grows with no visible gain.
        raise ValueError("quality must be between 1 and 95")
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            source.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
            image = _as_rgb(source)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        # A capture too large to decode safely is refused like a broken one.
        raise ValueError("The screenshot is not an image that can be read.") from exc
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue(), image.width, image.height


def _as_rgb(image: Image.Image) -> Image.Image:
    """The image in RGB, with any transparency laid on white."""

    if image.mode == "RGB":
        return image.copy()
    if image.mode == "P":
        # A palette image may keep its transparency as a palette entry.
        image = image.convert("RGBA")
    if image.mode in ("RGBA", "LA", "PA"):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, _BACKGROUND)
        flat.paste(rgba, mask=rgba.getchannel("A"))
        return flat
    return image.convert("RGB")


__all__ = ["DEFAULT_MAX_PX", "DEFAULT_QUALITY", "prepare_screenshot"]
