#!/usr/bin/env python3
"""Render the PWA icons (192 and 512) from the same geometry as packaging/linux/littlebit-hermes.svg.

The launcher SVG is a 128-unit box; the console's manifest points at these PNGs
because Chromium will not accept an SVG for the install prompt. This script is
the one source: re-run it to regenerate `packaging/pwa/icon-{192,512}.png`.

    python3 scripts/make_pwa_icons.py            # needs Pillow
    python3 scripts/make_pwa_icons.py --out packaging/pwa

Pillow is a build-time dependency only — the console serves the finished PNGs
with the standard library.
"""
from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIZES = (192, 512)
UNIT = 128.0            # the SVG viewBox
BG_TOP = (0x1B, 0x2A, 0x3A)
BG_BOTTOM = (0x0A, 0x11, 0x18)
GOLD = (0xF2, 0xC1, 0x4E)
PALE = (0x8F, 0xA3, 0xB8)


def draw(size: int) -> "object":
    from PIL import Image, ImageDraw

    k = size / UNIT
    ss = 4                       # supersample, then downscale for clean edges
    w = h = size * ss
    s = k * ss

    # Diagonal gradient background, top-left to bottom-right.
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(0, w, 8):
            t = min(1.0, max(0.0, (x + y) / (w + h - 2)))
            c = tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3))
            for dx in range(8):
                if x + dx < w:
                    px[x + dx, y] = c
    img = img.convert("RGBA")

    over = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    stroke = max(1, round(10 * s))
    half = stroke / 2

    def seg(x1, y1, x2, y2):
        d.line([(x1 * s, y1 * s), (x2 * s, y2 * s)], fill=GOLD + (255,), width=stroke)
        for cx, cy in ((x1, y1), (x2, y2)):
            d.ellipse([(cx * s - half, cy * s - half), (cx * s + half, cy * s + half)],
                      fill=GOLD + (255,))

    # Path: M34 96 V52 Q34 34 52 34 H76 Q94 34 94 52 V96
    seg(34, 96, 34, 52)
    d.arc([(34 * s, 34 * s), (70 * s, 70 * s)], 180, 270, fill=GOLD + (255,), width=stroke)
    seg(52, 34, 76, 34)
    d.arc([(58 * s, 34 * s), (94 * s, 70 * s)], 270, 360, fill=GOLD + (255,), width=stroke)
    seg(94, 52, 94, 96)
    # circle cx=64 cy=70 r=10
    d.ellipse([(54 * s, 60 * s), (74 * s, 80 * s)], fill=GOLD + (255,))
    # rect x=34 y=100 w=60 h=6 rx=3, #8fa3b8 at 0.7
    d.rounded_rectangle([(34 * s, 100 * s), (94 * s, 106 * s)], radius=3 * s,
                        fill=PALE + (int(255 * 0.7),))

    img = Image.alpha_composite(img, over)
    # Rounded-square mask (rx=27 of 128).
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=27 * s, fill=255)
    img.putalpha(mask)
    return img.resize((size, size), Image.LANCZOS)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(ROOT / "packaging" / "pwa"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for size in SIZES:
        p = out / f"icon-{size}.png"
        draw(size).save(p, "PNG", optimize=True)
        print(f"{p}  {p.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
