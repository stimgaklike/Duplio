"""«Фотографии» для сайта: рисуем сами, чужих снимков и лиц здесь нет. Запуск: python site/scenes.py → site/img."""

import os
import sys

import numpy as np
from PIL import Image, ImageFilter

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "img")
W, H = 1800, 1200


def rgb(x):
    return np.array([int(x[i:i + 2], 16) for i in (1, 3, 5)], float)


def noise(rng, n, octaves, rough=.5):
    """Мягкая случайная линия 0…1: сумма всё более мелких волн."""
    x, y, a = np.linspace(0, 1, n), np.zeros(n), 1.0
    for o in range(octaves):
        k = 2 ** (o + 1) + 1
        pts = rng.random(k + 1)
        t = x * k
        i = np.minimum(t.astype(int), k - 1)
        f = (t - i) ** 2 * (3 - 2 * (t - i))
        y += a * (pts[i] * (1 - f) + pts[i + 1] * f)
        a *= rough
    return (y - y.min()) / (y.max() - y.min())


def cloud(rng, w, h, scale=6):
    """Облака: несколько размытых случайных полей."""
    out = np.zeros((h, w))
    for o in range(5):
        k = scale * 2 ** o
        small = Image.fromarray((rng.random((max(2, k * h // w), k)) * 255).astype("uint8"))
        out += np.asarray(small.resize((w, h), Image.BICUBIC), float) / 255 / 2 ** o
    return (out - out.min()) / (out.max() - out.min())


def sky(stops):
    y = np.linspace(0, 1, H)
    at = [s[0] for s in stops]
    cols = np.stack([rgb(s[1]) for s in stops])
    return np.repeat(np.stack([np.interp(y, at, cols[:, c]) for c in range(3)], 1)[:, None], W, 1)


def glow(img, x, y, r, color, power=1.0):
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.exp(-((xx - x * W) ** 2 + (yy - y * H) ** 2) / (2 * (r * W) ** 2))[..., None] * power
    return img + (rgb(color) - img) * np.clip(d, 0, 1)


def disc(img, x, y, r, color):
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.hypot(xx - x * W, yy - y * H)
    a = np.clip((r * W - d) / 2 + .5, 0, 1)[..., None]
    return img * (1 - a) + rgb(color) * a


def ridge(img, line, top, bottom, haze=None, edge=1.5):
    """Гряда ниже line (доли высоты): цвет от top к bottom, у подножия — дымка haze."""
    yy = np.arange(H)[:, None]
    ly = (line * H)[None]
    a = np.clip((yy - ly) / edge + .5, 0, 1)[..., None]
    t = np.clip((yy - ly) / (H * .42), 0, 1)[..., None]
    col = rgb(top) * (1 - t) + rgb(bottom) * t
    if haze:
        k = np.clip(t * 1.5, 0, 1) ** 1.4 * .85
        col = col * (1 - k) + rgb(haze) * k
    return img * (1 - a) + col * a


def water(img, level, tint, k=.45, rng=None):
    """Отражение всего, что выше level, с рябью."""
    n = int(level * H)
    h = H - n
    src = img[max(0, n - h):n][::-1]
    src = np.pad(src, ((0, h - len(src)), (0, 0), (0, 0)), "edge")
    rows = np.arange(h)
    shift = (np.sin(rows * .33) * 5 + np.sin(rows * .11 + 1) * 9) * (rows / h + .15)
    out = np.stack([np.roll(src[r], int(shift[r]), 0) for r in rows])
    fade = np.linspace(k * .5, k + .25, h)[:, None, None]
    img[n:] = out * (1 - fade) + rgb(tint) * fade
    img[n:n + 2] = img[n:n + 2] * .6 + 255 * .25
    return img


def trees(img, rng, line, color, n, size, edge=1.2):
    """Ели по гряде line."""
    yy, xx = np.mgrid[0:H, 0:W]
    mask = np.zeros((H, W))
    for x in np.sort(rng.random(n)):
        cx, h = x * W, size * H * rng.uniform(.55, 1.15)
        base = line[min(W - 1, int(cx))] * H + 8
        half = h * .21
        x0, x1, y0 = max(0, int(cx - half - 3)), min(W, int(cx + half + 4)), max(0, int(base - h))
        y1 = min(H, int(base) + 4)
        if x1 <= x0 or y1 <= y0:
            continue
        v = (yy[y0:y1, x0:x1] - (base - h)) / h
        teeth = .72 + .28 * ((v * 8.5) % 1)
        d = half * v * teeth - np.abs(xx[y0:y1, x0:x1] - cx)
        mask[y0:y1, x0:x1] = np.maximum(mask[y0:y1, x0:x1], np.clip(d / edge + .5, 0, 1))
    return img * (1 - mask[..., None]) + rgb(color) * mask[..., None]


def finish(img, rng, grain=3.2, sharp=True):
    yy, xx = np.mgrid[0:H, 0:W]
    v = 1 - .20 * (((xx / W - .5) * 1.5) ** 2 + ((yy / H - .5) * 1.5) ** 2)
    img = img * v[..., None] + rng.normal(0, grain, (H, W, 1))
    return Image.fromarray(np.clip(img, 0, 255).astype("uint8"))


def lake(rng):
    i = sky([(0, "#2b4a86"), (.28, "#7c7fae"), (.45, "#f2a679"), (.6, "#ffd9a0")])
    i += (cloud(rng, W, H, 4) ** 3 * 70)[..., None] * np.array([1, .72, .6])
    i = glow(i, .66, .47, .17, "#fff0c4")
    for base, amp, top, bot, hz, o in ((.43, .17, "#8783a5", "#a08ea5", "#f3b694", 7), (.50, .13, "#56618a", "#6b6a8c", "#d79e92", 7), (.57, .07, "#2c4257", "#31475a", None, 6)):
        line = base + amp * (.5 - noise(rng, W, o, .52))
        i = ridge(i, line, top, bot, hz)
    i = trees(i, rng, line, "#172c36", 150, .085)
    return water(i, .64, "#1d3a55", .35)


def sea(rng):
    i = sky([(0, "#1a2c5b"), (.25, "#6a4c86"), (.42, "#e2685f"), (.55, "#ffc36a")])
    i += (cloud(rng, W, H, 3) ** 4 * 110)[..., None] * np.array([1, .5, .35])
    i = glow(i, .5, .53, .2, "#ffe7a3")
    i = disc(i, .5, .52, .034, "#fffbe6")
    i = water(i, .57, "#16284e", .34)
    yy, xx = np.mgrid[0:H, 0:W]
    d = (yy / H - .57) / .43
    path = np.exp(-((xx / W - .5) / (.03 + .13 * np.clip(d, 0, 1))) ** 2) * (d > 0)
    spark = (np.sin(yy * .55 + np.sin(xx * .03) * 3) > .1) * path
    return i + (rgb("#ffdf9a") - i) * (spark * .7)[..., None]


def aurora(rng):
    i = sky([(0, "#04091a"), (.5, "#0a2440"), (.75, "#12385a")])
    stars = rng.random((H, W)) > .9993
    i[stars] = 235
    yy, xx = np.mgrid[0:H, 0:W]
    for k, (c, y0, p) in enumerate((("#37f2a0", .40, .95), ("#25c7d9", .30, .6), ("#8f6bff", .20, .42))):
        line = y0 + .16 * (noise(rng, W, 3, .5) - .5)
        d = (line[None] - yy / H)
        rays = .6 + .4 * noise(rng, W, 8, .75)[None]
        a = np.where(d > 0, np.exp(-d * (6 + 2 * k)), np.exp(d * 45)) * rays * p
        i = i + (rgb(c) - i) * np.clip(a, 0, 1)[..., None]
    line = .70 - .15 * noise(rng, W, 7, .5)
    i = ridge(i, line, "#0d2136", "#0a1a2b")
    i = trees(i, rng, np.full(W, .76), "#050e18", 130, .13)
    return water(i, .78, "#03101f", .25)


def dunes(rng):
    i = sky([(0, "#3f8fc9"), (.5, "#f3d9b2")])
    i = glow(i, .2, .2, .12, "#fff3d0")
    for n, (base, amp, top, bot) in enumerate(((.5, .10, "#e8a866", "#d98b4b"), (.58, .15, "#df8a45", "#b9602c"), (.72, .2, "#c96a2f", "#8c3f1c"), (.9, .16, "#8f431f", "#5b2714"))):
        i = ridge(i, base + amp * (.5 - noise(rng, W, 2, .35)), top, bot)
    yy, xx = np.mgrid[0:H, 0:W]
    return i * (1 + .03 * np.sin(yy * .35 + xx * .05 + 4 * np.sin(xx * .008)) * (yy / H > .6))[..., None]


def forest(rng):
    i = sky([(0, "#dfeae6"), (.4, "#b7d0c6"), (1, "#7fa595")])
    i = glow(i, .7, .1, .28, "#fffbe3")
    for n, c in enumerate(("#a5c3b7", "#7fa797", "#527f70", "#2c594d", "#10332c")):
        base = .36 + n * .15
        line = base + .09 * (.5 - noise(rng, W, 4, .5))
        i = trees(i, rng, line, c, 46 - n * 5, .24 + n * .085)
        i = ridge(i, line, c, c, "#c9ddd4" if n < 4 else None)
    return i


def city(rng):
    i = sky([(0, "#0a1030"), (.4, "#3a2a66"), (.62, "#d0567a"), (.74, "#ffb27a")])
    i = glow(i, .4, .72, .25, "#ffc98b", .8)
    for c, lo, hi, n, lit in (("#4b3568", .30, .52, 34, 0), ("#2a2350", .36, .62, 26, .25), ("#12132e", .22, .48, 17, .42)):
        x = 0
        while x < W:
            w = int(W / n * rng.uniform(.6, 1.35))
            top = int(H * (.84 - rng.uniform(lo, hi)))
            i[top:int(H * .84), x:x + w] = rgb(c)
            if lit:
                for yy in range(top + 14, int(H * .83), 19):
                    for xx in range(x + 9, min(W, x + w) - 11, 16):
                        if rng.random() < lit:
                            i[yy:yy + 9, xx:xx + 7] = rgb("#ffd58a") * rng.uniform(.55, 1)
            x += w + int(rng.uniform(0, 5))
    return water(i, .84, "#0c1030", .25)


def peak(rng):
    i = sky([(0, "#1663b5"), (.6, "#bfe2f6")])
    i += (cloud(rng, W, H, 3) ** 2.2 * 120)[..., None]
    yy, xx = np.mgrid[0:H, 0:W]
    x = np.linspace(0, 1, W)
    for cx, top, steep, dark in ((.18, .42, 1.1, 20), (.84, .36, 1.2, 12), (.5, .15, 1.45, 0)):
        rough = noise(rng, W, 9, .6)
        line = top + np.abs(x - cx) * steep + .05 * (rough - .5)
        side = (xx / W > cx + .05 * (noise(rng, H, 7, .6)[:, None] - .5) + (yy / H - top) * .12)
        tex = cloud(rng, W, H, 22)
        snow = np.clip((.62 + .25 * tex - yy / H) * 7, 0, 1)
        rock = rgb("#5f6f80") * (.7 + .5 * tex[..., None])
        col = rock * (1 - snow[..., None]) + np.array([248, 251, 255.]) * snow[..., None]
        col = np.where(side[..., None], col * np.array([.62, .72, .9]), col) - dark
        a = np.clip((yy - line[None] * H) / 1.5 + .5, 0, 1)[..., None]
        i = i * (1 - a) + col * a
    line = .84 - .06 * noise(rng, W, 4, .5)
    i = ridge(i, line, "#2d6a4a", "#1c4a35")
    return trees(i, rng, line + .03, "#133a2a", 90, .12)


def night(rng):
    i = sky([(0, "#060a20"), (.6, "#1c2f66"), (.85, "#50548f")])
    yy, xx = np.mgrid[0:H, 0:W]
    band = np.exp(-(((xx / W - .15) * .55 + (yy / H) - .62) / .15) ** 2)
    i += (cloud(rng, W, H, 7) ** 2 * band * 150)[..., None] * np.array([.8, .72, 1])
    for p, s in ((.9985, 150), (.9996, 255)):
        st = (rng.random((H, W)) + band * .0006) > p
        i[st] = s
    line = .84 - .09 * noise(rng, W, 6, .5)
    i = ridge(i, line, "#0b1024", "#060815")
    return trees(i, rng, line, "#04060f", 60, .17)


def field(rng):
    i = sky([(0, "#4f8fd1"), (.5, "#f6d7b4")])
    i += (cloud(rng, W, H, 4) ** 2.5 * 90)[..., None]
    i = ridge(i, .47 + .05 * (.5 - noise(rng, W, 4, .5)), "#6f86a8", "#7d8fb0", "#d6c8c8")
    yy, xx = np.mgrid[0:H, 0:W]
    y = yy / H
    d = np.clip((y - .5) / .5, 1e-3, 1)
    rows = np.abs((((xx / W - .5) / (d * .9 + .03)) * 2.3) % 1 - .5) * 2
    tex = cloud(rng, W, H, 60)
    col = rgb("#4a2f86") * (1 - rows[..., None]) + rgb("#a884e6") * rows[..., None]
    col = col * (.72 + .55 * tex[..., None]) * (1.08 - .3 * (1 - d))[..., None]
    return np.where((y > .5)[..., None], col, i)


SCENES = dict(lake=(lake, 5), sea=(sea, 3), aurora=(aurora, 8), dunes=(dunes, 4), forest=(forest, 11), city=(city, 2), peak=(peak, 6), night=(night, 9), field=(field, 7))


def draw(name):
    f, seed = SCENES[name]
    rng = np.random.default_rng(seed)
    return finish(f(rng), rng)


def main():
    os.makedirs(OUT, exist_ok=True)
    for n in sys.argv[1:] or SCENES:
        im = draw(n)
        im.resize((720, 480), Image.LANCZOS).save(os.path.join(OUT, n + ".webp"), quality=82)
        print(n, os.path.getsize(os.path.join(OUT, n + ".webp")) // 1024, "КБ")


if __name__ == "__main__":
    main()
