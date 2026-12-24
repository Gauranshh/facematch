"""Render the PNG app icons (PWA install, iOS home screen)."""
from pathlib import Path
from PIL import Image, ImageDraw

BG, FG = (14, 17, 23), (245, 196, 81)
out = Path(__file__).resolve().parent.parent / "web" / "icons"
out.mkdir(exist_ok=True)


def icon(size, pad_ratio, rounded=True):
    S = 1024
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, S, S], radius=int(S * 0.22) if rounded else 0, fill=BG)
    p = S * pad_ratio
    a, b = p, S - p
    L, w = (b - a) * 0.28, int(S * 0.045)
    for (x, y, sx, sy) in ((a, a, 1, 1), (b, a, -1, 1), (b, b, -1, -1), (a, b, 1, -1)):
        d.line([(x, y + sy * L), (x, y), (x + sx * L, y)], fill=FG, width=w, joint="curve")
    cx, cy, r = S / 2, S * 0.45, S * 0.085
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=FG)
    d.arc([cx - S * 0.17, S * 0.55, cx + S * 0.17, S * 0.55 + S * 0.30], 195, 345, fill=FG, width=w)
    return im.resize((size, size), Image.LANCZOS)


icon(192, 0.22).save(out / "icon-192.png")
icon(512, 0.22).save(out / "icon-512.png")
icon(180, 0.22, rounded=False).convert("RGB").save(out / "apple-touch-icon.png")
icon(512, 0.30, rounded=False).save(out / "maskable-512.png")
print("icons written")
