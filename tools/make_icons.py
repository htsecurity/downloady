"""Render the Downloady logo to PNG icons (PWA + extension) with Pillow.

Usage: uv run --with pillow python tools/make_icons.py
Geometry mirrors brand/logo.svg (128-unit grid).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
PINK = (0xEC, 0x48, 0x99)
VIOLET = (0x8B, 0x5C, 0xF6)
SS = 8  # supersampling factor


def _gradient(size: int) -> Image.Image:
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * (size - 1))
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(PINK, VIOLET, strict=True))
    return img


def render(size: int, *, maskable: bool = False) -> Image.Image:
    big = size * SS
    unit = big / 128
    grad = _gradient(256).resize((big, big), Image.BICUBIC)
    mask = Image.new("L", (big, big), 0)
    radius = 0 if maskable else round(30 * unit)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), radius=radius, fill=255)
    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    canvas.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(canvas)
    scale = 0.72 if maskable else 1.0  # keep the glyph inside the maskable safe zone
    off = (1 - scale) * 64

    def p(x: float, y: float) -> tuple[float, float]:
        return ((off + x * scale) * unit, (off + y * scale) * unit)

    width = round(12 * scale * unit)
    r = width / 2

    def line(points: list[tuple[float, float]]) -> None:
        pts = [p(x, y) for x, y in points]
        draw.line(pts, fill="white", width=width, joint="curve")
        for cx, cy in pts:
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill="white")

    line([(64, 26), (64, 74)])
    line([(42, 53), (64, 75), (86, 53)])
    # quadratic curve M34 92 q30 20 60 0  -> control (64,112)
    curve = []
    for i in range(41):
        t = i / 40
        x = (1 - t) ** 2 * 34 + 2 * (1 - t) * t * 64 + t**2 * 94
        y = (1 - t) ** 2 * 92 + 2 * (1 - t) * t * 112 + t**2 * 92
        curve.append((x, y))
    line(curve)
    return canvas.resize((size, size), Image.LANCZOS)


def main() -> None:
    web = ROOT / "web" / "public" / "icons"
    ext = ROOT / "extension" / "icons"
    web.mkdir(parents=True, exist_ok=True)
    ext.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 128):
        render(size).save(ext / f"icon-{size}.png")
    for size in (32, 180, 192, 512):
        render(size).save(web / f"icon-{size}.png")
    render(512, maskable=True).save(web / "icon-maskable-512.png")
    (ROOT / "web" / "public" / "favicon.svg").write_text(
        (ROOT / "brand" / "logo.svg").read_text(encoding="utf-8"), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
