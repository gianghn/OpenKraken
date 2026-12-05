"""Background for the cooler's firmware liquid-temperature screen.

The firmware's liquid mode draws only the number, in a black box over the centre,
on top of whatever image was shown last, so an old sensor frame stays visible
around it. Showing this frame first gives the factory look after a cold boot: a
ring, "LIQUID" above and "°C" below, all outside the firmware's box.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from openkraken.backend.lcd_render import CANVAS

__all__ = ["render_liquid_backdrop"]

_FONT = "DejaVuSans-Bold.ttf"
_TEXT = (236, 237, 241)
_EDGE = 20  # ring inset from the panel edge, px
_RING_WIDTH = 14
_LABEL_Y = 95  # distance of each label from the top or bottom edge, px


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(_FONT, size)
    except OSError:
        return ImageFont.load_default(size=size)


def render_liquid_backdrop(ring_color: tuple[int, int, int]) -> str:
    """Write the backdrop PNG to the user's runtime directory; return its path."""
    folder = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir())
    path = folder / "openkraken_liquid_bg.png"
    img = Image.new("RGB", (CANVAS, CANVAS), (0, 0, 0))
    draw = ImageDraw.Draw(img)
    box = (_EDGE, _EDGE, CANVAS - _EDGE, CANVAS - _EDGE)
    draw.ellipse(box, outline=ring_color, width=_RING_WIDTH)
    mid = CANVAS / 2
    draw.text((mid, _LABEL_Y), "LIQUID", font=_font(44), fill=_TEXT, anchor="mm")
    draw.text((mid, CANVAS - _LABEL_Y), "°C", font=_font(60), fill=_TEXT, anchor="mm")
    img.save(path, format="PNG")
    return str(path)
