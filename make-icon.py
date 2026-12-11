#!/usr/bin/env python3
"""Draw the Sleeper League icon: a dark macOS squircle tile with a football and a falling
trend line (a Max PF tank). Tile inset, corner radius and gradient match process-hub and
jenkins-hub so the apps sit together in the Dock. Output feeds `npx tauri icon app-icon.png`."""
import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter

S = 1024
SS = 4  # supersample for smooth edges
N = S * SS
margin = round(0.08 * N)
lo, hi = margin, N - margin
tile = hi - lo
radius = round(0.2237 * tile)


def P(x, y):
    """Tile-relative (0..1) to pixels."""
    return (lo + tile * x, lo + tile * y)


img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
grad = Image.new("RGBA", (N, N))
gd = ImageDraw.Draw(grad)
top, bot = (28, 35, 46), (11, 15, 21)
for y in range(N):
    t = y / N
    gd.line([(0, y), (N, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bot)) + (255,))
mask = Image.new("L", (N, N), 0)
ImageDraw.Draw(mask).rounded_rectangle([lo, lo, hi - 1, hi - 1], radius=radius, fill=255)
img.paste(grad, (0, 0), mask)
d = ImageDraw.Draw(img)
d.rounded_rectangle([lo, lo, hi - 1, hi - 1], radius=radius, outline=(48, 54, 61, 255), width=6 * SS)

# Faint chart grid in the lower part of the tile.
for gy in (0.58, 0.70, 0.82):
    d.line([P(0.14, gy), P(0.86, gy)], fill=(48, 54, 61, 255), width=3 * SS)

# Football: the lens where two circles overlap, leather brown with white stripes and laces.
# Its tips meet at about 105 degrees. A tilt that puts one side of a tip near vertical
# (roughly 30-50 degrees here) makes the ends read as cut off, so it is tilted 20.
ball = Image.new("RGBA", (N, N), (0, 0, 0, 0))
cx, cy = N / 2, N / 2
L, Wd = tile * 0.52, tile * 0.26  # length and width of the ball
r = (L * L / 4 + Wd * Wd / 4) / Wd
off = r - Wd / 2
c1 = Image.new("L", (N, N), 0)
ImageDraw.Draw(c1).ellipse([cx - r, cy - off - r, cx + r, cy - off + r], fill=255)
c2 = Image.new("L", (N, N), 0)
ImageDraw.Draw(c2).ellipse([cx - r, cy + off - r, cx + r, cy + off + r], fill=255)
ball.paste(Image.new("RGBA", (N, N), (150, 82, 44, 255)), (0, 0), ImageChops.multiply(c1, c2))
bd = ImageDraw.Draw(ball)
ivory = (240, 236, 228, 255)
for sx in (-0.31, 0.31):
    x = cx + L * sx
    h = ((r * r - (L * sx) ** 2) ** 0.5 - off) * 0.84
    bd.line([(x, cy - h), (x, cy + h)], fill=ivory, width=round(tile * 0.018))
lace_len = L * 0.30
bd.line([(cx - lace_len / 2, cy), (cx + lace_len / 2, cy)], fill=ivory, width=round(tile * 0.016))
for k in range(-2, 3):
    x = cx + k * lace_len / 5
    bd.line([(x, cy - Wd * 0.09), (x, cy + Wd * 0.09)], fill=ivory, width=round(tile * 0.014))
ball = ball.rotate(20, resample=Image.BICUBIC, center=(cx, cy))
# Lift the ball toward the top-left of the tile.
shifted = Image.new("RGBA", (N, N), (0, 0, 0, 0))
shifted.paste(ball, (round(-tile * 0.10), round(-tile * 0.14)), ball)
shadow = shifted.split()[3].filter(ImageFilter.GaussianBlur(tile * 0.02))
shade = Image.new("RGBA", (N, N), (0, 0, 0, 0))
shade.putalpha(shadow.point(lambda a: int(a * 0.45)))
img = Image.alpha_composite(img, shade)
img = Image.alpha_composite(img, shifted)

# Falling trend line with glow and an arrowhead, across the lower half.
pts_rel = [(0.16, 0.50), (0.32, 0.60), (0.45, 0.56), (0.60, 0.70), (0.72, 0.66), (0.84, 0.80)]
pts = [P(x, y) for x, y in pts_rel]
glow = Image.new("RGBA", (N, N), (0, 0, 0, 0))
ImageDraw.Draw(glow).line(pts, fill=(57, 135, 229, 190), width=round(tile * 0.06), joint="curve")
glow = glow.filter(ImageFilter.GaussianBlur(tile * 0.02))
img = Image.alpha_composite(img, glow)
d = ImageDraw.Draw(img)
d.line(pts, fill=(120, 178, 255, 255), width=round(tile * 0.03), joint="curve")
# Arrowhead pointing along the last segment.
(x1, y1), (x2, y2) = pts[-2], pts[-1]
ang = math.atan2(y2 - y1, x2 - x1)
size = tile * 0.075
tip = (x2 + math.cos(ang) * size * 0.35, y2 + math.sin(ang) * size * 0.35)
left = (tip[0] - math.cos(ang - 0.5) * size, tip[1] - math.sin(ang - 0.5) * size)
right = (tip[0] - math.cos(ang + 0.5) * size, tip[1] - math.sin(ang + 0.5) * size)
d.polygon([tip, left, right], fill=(120, 178, 255, 255))

img.resize((S, S), Image.LANCZOS).save("app-icon.png")
print("wrote app-icon.png")
