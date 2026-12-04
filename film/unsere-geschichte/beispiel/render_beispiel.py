#!/usr/bin/env python3
"""Rendert ein kurzes Beispielvideo (Animatic) fuer "Zehn Minuten".

Ohne echtes Archivmaterial: Bilder sind abstrakte, klar beschriftete Platzhalter.
Zeigt Typografie, Timing, Schnittrhythmus, Musik- und Sounddesign der ersten
Minute plus Schlusskarte. Gesprochener Text erscheint als Untertitel.

Aufruf:  python3 render_beispiel.py <ausgabe.mp4> [arbeitsordner]
Benoetigt: numpy, Pillow, ffmpeg, Schriften EB Garamond, Inter, JetBrains Mono.
"""

import os
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS, DUR = 1920, 1080, 25, 56.0
PW, PH = int(W * 1.2), int(H * 1.2)
SR = 48000
RNG = np.random.default_rng(2009)

OUT = sys.argv[1] if len(sys.argv) > 1 else "zehn_minuten_beispiel.mp4"
WORK = sys.argv[2] if len(sys.argv) > 2 else "."

GAR = "/usr/share/fonts/opentype/ebgaramond/EBGaramond12-Regular.otf"
GAR_I = "/usr/share/fonts/opentype/ebgaramond/EBGaramond12-Italic.otf"
INT_L = "/usr/share/fonts/opentype/inter/Inter-Light.otf"
INT_M = "/usr/share/fonts/opentype/inter/Inter-Medium.otf"
INT_SB = "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf"
MONO = "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Light.ttf"
if not os.path.exists(MONO):
    MONO = "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-ExtraLight.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


# ----------------------------------------------------------------- helpers


def smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def env(t, t0, t1, fin=0.0, fout=0.0):
    """Deckkraft 0..1 eines Elements, das von t0 bis t1 sichtbar ist."""
    if t < t0 or t >= t1:
        return 0.0
    a = 1.0
    if fin > 0:
        a = min(a, smooth((t - t0) / fin))
    if fout > 0:
        a = min(a, smooth((t1 - t) / fout))
    return a


def text_width(text, f, tracking=0):
    return sum(f.getlength(c) + tracking for c in text) - tracking


def draw_tracked(d, x, y, text, f, tracking=0, fill=(255, 255, 255, 255)):
    for c in text:
        d.text((x, y), c, font=f, fill=fill)
        x += f.getlength(c) + tracking
    return x


class Layer:
    """Vorgerenderter Text als Ausschnitt (rgb + alpha) fuer schnelles Compositing."""

    def __init__(self, img):
        box = img.getbbox() or (0, 0, 1, 1)
        crop = img.crop(box)
        a = np.asarray(crop, dtype=np.float32) / 255.0
        self.x0, self.y0 = box[0], box[1]
        self.rgb = a[..., :3] * 255.0
        self.alpha = a[..., 3:4]

    def over(self, frame, opacity):
        if opacity <= 0.003:
            return
        h, w = self.alpha.shape[:2]
        region = frame[self.y0 : self.y0 + h, self.x0 : self.x0 + w]
        a = self.alpha * opacity
        region *= 1 - a
        region += self.rgb * a


def canvas():
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


# ----------------------------------------------------------------- plates


def gradient(top, bottom):
    t = np.linspace(0, 1, PH, dtype=np.float32)[:, None, None]
    g = np.array(top, np.float32) * (1 - t) + np.array(bottom, np.float32) * t
    return np.repeat(g, PW, axis=1)


def vignette(arr, strength=0.65):
    y, x = np.ogrid[:PH, :PW]
    r = np.sqrt(((x - PW / 2) / (PW / 2)) ** 2 + ((y - PH / 2) / (PH / 2)) ** 2)
    v = 1 - strength * np.clip(r - 0.35, 0, 1) ** 1.6
    return arr * v[..., None]


def bokeh(arr, n, colors, rmin, rmax, alpha, blur, area=(0, 0, 1, 1)):
    layer = Image.new("RGB", (PW, PH), (0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(n):
        x = RNG.uniform(area[0], area[2]) * PW
        y = RNG.uniform(area[1], area[3]) * PH
        r = RNG.uniform(rmin, rmax)
        c = colors[RNG.integers(len(colors))]
        k = RNG.uniform(0.4, 1.0) * alpha
        d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(int(v * k) for v in c))
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    return arr + np.asarray(layer, np.float32)


def glow(arr, cx, cy, radius, color, power=1.0):
    y, x = np.ogrid[:PH, :PW]
    r = np.sqrt((x - cx * PW) ** 2 + (y - cy * PH) ** 2) / (radius * PW)
    g = np.exp(-(r**2)) * power
    return arr + g[..., None] * np.array(color, np.float32)


def rain(arr, n, alpha):
    layer = Image.new("RGB", (PW, PH), (0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(n):
        x, y = RNG.uniform(0, PW), RNG.uniform(0, PH)
        ln = RNG.uniform(20, 70)
        k = int(RNG.uniform(0.3, 1.0) * alpha)
        d.line((x, y, x - ln * 0.08, y + ln), fill=(k, k, k + 8), width=2)
    layer = layer.filter(ImageFilter.GaussianBlur(1.2))
    return arr + np.asarray(layer, np.float32)


def finish(arr):
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def make_plates():
    p = {}
    a = gradient((48, 26, 12), (16, 9, 6))
    a = glow(a, 0.35, 0.45, 0.45, (90, 45, 12))
    a = bokeh(a, 70, [(255, 170, 70), (255, 200, 120), (240, 120, 50)], 30, 110, 0.55, 26)
    a = bokeh(a, 40, [(255, 220, 160)], 8, 22, 0.7, 5)
    p["amber"] = finish(vignette(a))

    a = gradient((28, 36, 46), (11, 15, 20))
    a = bokeh(a, 60, [(170, 200, 230), (230, 230, 220), (255, 190, 120)], 20, 80, 0.35, 30)
    a = rain(a, 900, 70)
    p["rain"] = finish(vignette(a))

    a = gradient((14, 50, 70), (4, 18, 28))
    a = glow(a, 0.5, 0.62, 0.5, (16, 42, 48), 0.8)
    a = glow(a, 0.62, 0.3, 0.2, (60, 60, 45), 0.5)
    a = bokeh(a, 120, [(200, 240, 245), (255, 255, 230)], 4, 14, 0.9, 3, area=(0, 0.4, 1, 0.9))
    p["sea"] = finish(vignette(a))

    a = gradient((44, 36, 66), (10, 8, 18))
    a = glow(a, 0.75, 0.25, 0.25, (120, 70, 20), 0.6)
    a = bokeh(a, 12, [(255, 160, 60)], 25, 60, 0.6, 22, area=(0.55, 0.05, 0.95, 0.5))
    # Silhouette einer Muelltonne (bewusst grob, nur als Platzhalter)
    img = finish(vignette(a, 0.75))
    d = ImageDraw.Draw(img)
    cx, base = PW * 0.46, PH * 0.86
    d.rounded_rectangle((cx - 120, base - 330, cx + 120, base), 18, fill=(14, 12, 20))
    d.rounded_rectangle((cx - 135, base - 360, cx + 135, base - 320), 10, fill=(20, 17, 28))
    p["dusk"] = img.filter(ImageFilter.GaussianBlur(1.5))

    a = gradient((34, 36, 40), (14, 15, 17))
    a = bokeh(a, 35, [(255, 190, 110), (255, 220, 150)], 15, 45, 0.5, 18, area=(0, 0.1, 1, 0.55))
    a = rain(a, 1100, 60)
    p["school"] = finish(vignette(a))

    # Interview-Set: warme Wand, Praktikerlampe rechts, Licht von links, Stuhl, Stativ
    a = gradient((38, 28, 22), (18, 13, 10))
    a = glow(a, 0.25, 0.45, 0.45, (70, 48, 30))
    a = glow(a, 0.78, 0.36, 0.06, (255, 170, 80), 0.9)
    a = glow(a, 0.78, 0.36, 0.2, (90, 55, 25), 0.6)
    img = finish(vignette(a, 0.7))
    d = ImageDraw.Draw(img)
    cx = PW * 0.5
    d.rounded_rectangle((cx - 170, PH * 0.42, cx + 170, PH * 0.80), 40, fill=(26, 18, 14))
    d.rounded_rectangle((cx - 210, PH * 0.76, cx + 210, PH * 0.84), 14, fill=(30, 21, 16))
    d.rectangle((cx - 190, PH * 0.84, cx - 175, PH * 1.0), fill=(22, 16, 12))
    d.rectangle((cx + 175, PH * 0.84, cx + 190, PH * 1.0), fill=(22, 16, 12))
    sx = PW * 0.06
    d.rectangle((sx - 4, PH * 0.22, sx + 4, PH), fill=(30, 30, 32))
    d.polygon(
        [(sx - 90, PH * 0.10), (sx + 120, PH * 0.06), (sx + 120, PH * 0.30), (sx - 90, PH * 0.26)],
        fill=(52, 50, 48),
    )
    p["interview"] = img.filter(ImageFilter.GaussianBlur(2.5))
    return p


def plate_frame(img, zoom, cx=0.5, cy=0.5):
    cw, ch = PW / zoom, PH / zoom
    x0 = (PW - cw) * cx
    y0 = (PH - ch) * cy
    return np.asarray(
        img.resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch)), np.float32
    )


# ----------------------------------------------------------------- text layers


def subtitle(text, tag):
    img = canvas()
    d = ImageDraw.Draw(img)
    f = font(INT_L, 38)
    ft = font(INT_M, 15)
    w = text_width(text, f)
    d.text(((W - w) / 2, 975), text, font=f, fill=(255, 255, 255, 235))
    tw = text_width(tag, ft, 4)
    draw_tracked(d, (W - tw) / 2, 945, tag, ft, 4, (255, 255, 255, 120))
    return Layer(img)


def placeholder_label(text):
    img = canvas()
    d = ImageDraw.Draw(img)
    f = font(INT_M, 15)
    s = "PLATZHALTER  ·  " + text.upper()
    w = text_width(s, f, 2)
    draw_tracked(d, W - 60 - w, 1035, s, f, 2, (255, 255, 255, 110))
    return Layer(img)


def year_card(year, place=None):
    img = canvas()
    d = ImageDraw.Draw(img)
    x = draw_tracked(d, 140, 880, year, font(INT_SB, 30), 3)
    if place:
        d.text((x + 16, 880), "·  " + place, font=font(INT_L, 30), fill=(255, 255, 255, 210))
    return Layer(img)


def lower_third(name, role):
    img = canvas()
    d = ImageDraw.Draw(img)
    d.rectangle((140, 812, 142, 892), fill=(255, 255, 255, 200))
    draw_tracked(d, 166, 808, name, font(INT_M, 38), 1)
    d.text((166, 856), role, font=font(INT_L, 30), fill=(255, 255, 255, 190))
    return Layer(img)


def centered(text, path, size, y, tracking=0, alpha=255):
    img = canvas()
    d = ImageDraw.Draw(img)
    f = font(path, size)
    w = text_width(text, f, tracking)
    draw_tracked(d, (W - w) / 2, y, text, f, tracking, (255, 255, 255, alpha))
    return Layer(img)


TYPE_TEXT = "Der Verbleib des Biers ist bis heute ungeklärt."
TYPE_T0, TYPE_DT = 38.0, 0.055


def typewriter_layers():
    f = font(MONO, 44)
    w = text_width(TYPE_TEXT, f)
    x0 = (W - w) / 2
    layers = []
    for n in range(len(TYPE_TEXT) + 1):
        for cursor in (False, True):
            img = canvas()
            d = ImageDraw.Draw(img)
            x = draw_tracked(d, x0, 505, TYPE_TEXT[:n], f) if n else x0
            if cursor:
                d.rectangle((x + 4, 512, x + 26, 558), fill=(255, 255, 255, 170))
            if n == 0 and not cursor:
                d.point((0, 0), fill=(0, 0, 0, 1))
            layers.append(Layer(img))
    return layers


def timer_layers():
    f = font(INT_L, 30)
    out = {}
    for s in range(595, 601):
        txt = f"{s // 60}:{s % 60:02d}"
        img = canvas()
        d = ImageDraw.Draw(img)
        d.text((W - 140 - f.getlength("10:00"), 880), txt, font=f, fill=(255, 255, 255, 220))
        out[s] = Layer(img)
    return out


# ----------------------------------------------------------------- timeline

PLATES = [
    # start, ende, platte, zoom0, zoom1, fade_in, fade_out, label, (cx, cy)
    (2.0, 6.0, "amber", 1.00, 1.05, 1.0, 0.0, "Archiv M01 · Detail 2009", (0.5, 0.5)),
    (5.0, 9.2, "rain", 1.02, 1.07, 1.0, 0.0, "N09 · Zugfenster", (0.5, 0.5)),
    (8.2, 14.2, "sea", 1.00, 1.06, 1.0, 0.9, "Archiv M15 · Kreta", (0.5, 0.5)),
    (20.0, 23.8, "interview", 1.00, 1.01, 0, 0, "Interview · weit, B-Kamera", (0.5, 0.5)),
    (23.8, 29.3, "interview", 1.55, 1.57, 0, 0, "Interview · Medium", (0.5, 0.62)),
    (29.3, 32.5, "dusk", 1.00, 1.09, 0, 0, "N08 · Mülltonne, Dämmerung", (0.5, 0.55)),
    (32.5, 37.5, "interview", 1.62, 1.64, 0, 0, "Interview · Medium", (0.5, 0.6)),
    (42.0, 47.6, "school", 1.00, 1.05, 0.6, 0.6, "Archiv M03/M04 · Schulzeit", (0.5, 0.5)),
]

SUBS = [
    (2.4, 5.2, "Manche Geschichten fangen mit einem grossen Moment an.", "VOICE-OVER"),
    (6.0, 8.0, "Unsere eher nicht.", "VOICE-OVER"),
    (8.8, 11.6, "Und wenn uns damals jemand erzählt hätte, wo wir siebzehn Jahre später stehen …", "VOICE-OVER"),
    (11.8, 13.8, "… ich glaub, wir hätten's nicht geglaubt.", "VOICE-OVER"),
    (20.4, 21.8, "Läuft die schon?", "ON CAMERA"),
    (22.6, 23.6, "Ah. Okay. … Gut.", "ON CAMERA"),
    (24.2, 26.9, "Also. 2009. Dingelsdorf. Eine Geburtstagsparty.", "ON CAMERA"),
    (27.5, 29.2, "Und eine Mülltonne.", "ON CAMERA"),
    (32.7, 34.1, "Ich hatte ein Bier.", "ON CAMERA"),
    (34.6, 36.3, "Und dann hatte Annalina ein Bier.", "ON CAMERA"),
    (36.6, 37.5, "Mein Bier.", "ON CAMERA"),
    (42.6, 44.8, "Annalina hat mich da abgeholt. Bei Wind und Wetter.", "VOICE-OVER"),
    (45.0, 47.4, "Und dann hatten wir manchmal wirklich … zehn Minuten.", "VOICE-OVER"),
]


def build():
    plates = make_plates()
    plate_labels = [placeholder_label(p[7]) for p in PLATES]
    subs = [subtitle(s[2], s[3]) for s in SUBS]
    title = centered("ZEHN MINUTEN", GAR, 112, 455, tracking=24)
    title_sub = centered("Eine Geschichte seit 2009", GAR_I, 42, 600, alpha=200)
    lt = lower_third("DEIN NAME", "Zeitzeuge")
    yc1 = year_card("2009", "Dingelsdorf")
    yc2 = year_card("2009 – 2011")
    tw = typewriter_layers()
    timers = timer_layers()
    end1 = centered("Seit 2009.", GAR, 84, 455)
    end2 = centered("Und das ist erst der Anfang.", GAR_I, 44, 570, alpha=210)

    def render(t):
        frame = np.zeros((H, W, 3), np.float32)
        for i, (t0, t1, key, z0, z1, fin, fout, _, (cx, cy)) in enumerate(PLATES):
            op = env(t, t0, t1, fin, fout)
            if op <= 0:
                continue
            p = (t - t0) / (t1 - t0)
            img = plate_frame(plates[key], z0 + (z1 - z0) * p, cx, cy)
            frame = frame * (1 - op) + img * op
        for i, pl in enumerate(PLATES):
            plate_labels[i].over(frame, env(t, pl[0], pl[1], pl[5], pl[6]))
        for i, (t0, t1, *_rest) in enumerate(SUBS):
            subs[i].over(frame, env(t, t0, t1, 0.15, 0.15))
        title.over(frame, env(t, 14.8, 19.9, 1.5, 0.9))
        title_sub.over(frame, env(t, 16.2, 19.9, 1.2, 0.9))
        lt.over(frame, env(t, 24.1, 28.6, 0.4, 0.4))
        yc1.over(frame, env(t, 29.8, 32.4, 0.5, 0.3))
        yc2.over(frame, env(t, 42.4, 47.2, 0.5, 0.4))
        if TYPE_T0 - 0.4 <= t < 42.0:
            n = int(np.clip((t - TYPE_T0) / TYPE_DT, 0, len(TYPE_TEXT)))
            typing = TYPE_T0 <= t < TYPE_T0 + len(TYPE_TEXT) * TYPE_DT
            cursor = typing or int(t * 2) % 2 == 0
            tw[n * 2 + int(cursor)].over(frame, 1.0)
        if 43.2 <= t < 47.4:
            s = 600 - int(np.clip(t - 44.0, 0, 3))
            timers[s].over(frame, env(t, 43.2, 47.4, 0.5, 0.3))
        end1.over(frame, env(t, 49.0, 54.6, 1.5, 0.8))
        end2.over(frame, env(t, 51.2, 54.6, 1.4, 0.8))
        return frame

    return render


# ----------------------------------------------------------------- audio


def piano(f, dur=6.0, vel=0.5):
    t = np.arange(int(dur * SR)) / SR
    out = np.zeros_like(t)
    for n in range(1, 9):
        fn = f * n * np.sqrt(1 + 0.0004 * n * n)
        if fn > 12000:
            break
        decay = 0.55 + f / 900 + 0.45 * n
        amp = (1 / n**1.25) * (1.0 if n == 1 else 0.7)
        for det in (1.0, 1.0007):
            out += amp * np.sin(2 * np.pi * fn * det * t) * np.exp(-t * decay)
    attack = np.clip(t / 0.006, 0, 1)
    out *= attack
    out *= np.clip((dur - t) / 0.3, 0, 1)
    return out * vel * 0.18


def lowpassed_noise(n, cutoff, seed):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(n)
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    spec *= 1 / np.sqrt(1 + (freqs / cutoff) ** 4)
    return np.fft.irfft(spec, n)


def bandpassed_noise(n, lo, hi, seed):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(n)
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    spec *= 1 / np.sqrt(1 + (freqs / hi) ** 4) * (1 - 1 / np.sqrt(1 + (freqs / lo) ** 4))
    return np.fft.irfft(spec, n)


def reverb(x, seconds=2.6, wet=0.35, seed=1):
    n_ir = int(seconds * SR)
    t = np.arange(n_ir) / SR
    rng = np.random.default_rng(seed)
    ir = rng.standard_normal(n_ir) * np.exp(-t * 3.2)
    ir[: int(0.012 * SR)] = 0
    ir /= np.sqrt(np.sum(ir**2))
    n = len(x) + n_ir
    size = 1 << (n - 1).bit_length()
    y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    return x * (1 - wet) + y * wet * 1.4


def mute_after(x, t, ramp=0.01):
    i = int(t * SR)
    r = int(ramp * SR)
    x[i : i + r] *= np.linspace(1, 0, r)
    x[i + r :] = 0


def build_audio(path):
    n = int(DUR * SR)
    music = np.zeros(n)
    sfx = np.zeros(n)
    hz = {"F2": 87.31, "G2": 98.0, "A2": 110.0, "C3": 130.81, "G3": 196.0, "C4": 261.63,
          "E4": 329.63, "G4": 392.0, "A4": 440.0, "B4": 493.88, "C5": 523.25,
          "D5": 587.33, "E5": 659.25}

    def play(buf, t, names, vel, dur=6.0):
        for nm in names.split():
            s = piano(hz[nm], dur, vel)
            i = int(t * SR)
            j = min(n, i + len(s))
            buf[i:j] += s[: j - i]

    # Thema A, Prolog: Am – F – C – G, eine Melodienote alle 1,6 s
    seq = [(2.0, "A2 E5"), (3.6, "C5"), (5.2, "F2 A4"), (6.8, "C5"), (8.4, "C3 G4"),
           (10.0, "E5"), (11.6, "G2 D5"), (13.2, "B4")]
    for t, nm in seq:
        play(music, t, nm, 0.55 if " " in nm else 0.45)
    play(music, 14.8, "A2 E4 A4 C5", 0.32, 6.0)
    play(music, 17.4, "F2 C4 A4", 0.28, 5.0)
    prolog = reverb(music.copy(), wet=0.4)
    mute_after(prolog, 20.0)  # harter Schnitt: Musik ist schlagartig weg

    # Kapitel 2: Thema A, waermer
    ch2 = np.zeros(n)
    for t, nm in [(42.2, "A2 E5"), (43.8, "C5"), (45.4, "F2 A4"), (47.0, "C5")]:
        play(ch2, t, nm, 0.5)
    ch2 = reverb(ch2, wet=0.45, seed=2)
    fade = np.ones(n)
    i0, i1 = int(47.4 * SR), int(48.6 * SR)
    fade[i0:i1] = np.linspace(1, 0, i1 - i0)
    fade[i1:] = 0
    ch2 *= fade

    # Schlusskarte: C – F – C
    end = np.zeros(n)
    play(end, 48.9, "C3 G3 E4 C5", 0.4, 7.0)
    play(end, 51.1, "F2 A4 C5", 0.32, 5.0)
    play(end, 52.7, "C3 E4 G4 C5", 0.3, 3.3)
    end = reverb(end, wet=0.5, seed=3)

    music = prolog + ch2 + end

    # Raumton unter dem Interview
    room = lowpassed_noise(n, 300, 11) * 0.006
    tt = np.arange(n) / SR
    room_mask = ((tt >= 20.0) & (tt < 29.3)) | ((tt >= 32.5) & (tt < 37.5))
    sfx += room * room_mask

    # Drone unter der Muelltonne
    m = (tt >= 29.3) & (tt < 32.5)
    lfo = 0.75 + 0.25 * np.sin(2 * np.pi * 0.4 * tt)
    drone = (np.sin(2 * np.pi * 55 * tt) + 0.4 * np.sin(2 * np.pi * 82.5 * tt)) * 0.10 * lfo
    drone += lowpassed_noise(n, 180, 12) * 0.03
    att = np.clip((tt - 29.3) / 0.6, 0, 1)
    sfx += drone * m * att

    # Regen unter Zugfenster und Schulzeit
    rain_n = bandpassed_noise(n, 900, 6000, 13) * 0.025
    rmask = np.clip(np.minimum((tt - 5.0) / 1.0, (9.2 - tt) / 1.0), 0, 1)
    rmask += np.clip(np.minimum((tt - 42.0) / 0.8, (47.6 - tt) / 0.6), 0, 1)
    sfx += rain_n * rmask

    # True-Crime-Sound-Hit bei 37.5
    hit = np.zeros(n)
    i = int(37.5 * SR)
    th = np.arange(int(2.5 * SR)) / SR
    freq = 32 + 60 * np.exp(-th * 3)
    phase = 2 * np.pi * np.cumsum(freq) / SR
    boom = np.sin(phase) * np.exp(-th * 1.6) * 0.55
    boom += lowpassed_noise(len(th), 400, 14) * np.exp(-th * 7) * 0.25
    boom += bandpassed_noise(len(th), 2000, 8000, 15) * np.exp(-th * 30) * 0.06
    hit[i : i + len(th)] += boom
    hit = reverb(hit, seconds=3.0, wet=0.35, seed=4)
    sfx += hit

    # Schreibmaschinen-Ticks
    click = bandpassed_noise(int(0.02 * SR), 1500, 7000, 16)
    click *= np.exp(-np.arange(len(click)) / SR * 260)
    for k, ch in enumerate(TYPE_TEXT):
        if ch == " ":
            continue
        j = int((TYPE_T0 + k * TYPE_DT) * SR)
        sfx[j : j + len(click)] += click * 0.10 * RNG.uniform(0.7, 1.0)

    left = music * 0.98 + sfx
    right = music * 1.0 + sfx
    st = np.stack([left, right], axis=1)
    st /= np.max(np.abs(st)) / 0.89
    data = (st * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


# ----------------------------------------------------------------- main


def main():
    os.makedirs(WORK, exist_ok=True)
    wav = os.path.join(WORK, "ton.wav")
    build_audio(wav)
    render = build()
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", wav,
        "-vf", "noise=alls=3:allf=t,format=yuv420p",
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-c:v", "libx264", "-preset", "medium", "-crf", "24", "-tune", "film",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", "-shortest", OUT,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for k in range(int(DUR * FPS)):
        frame = render(k / FPS)
        proc.stdin.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        sys.exit("ffmpeg fehlgeschlagen")


if __name__ == "__main__":
    main()
