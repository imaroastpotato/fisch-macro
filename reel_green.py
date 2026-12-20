"""Detection for Fisch's current reel minigame (tuned from a teach-mode recording).

Layout: a long dark track near the bottom of the screen, your catch bar as a bright
lime-green block on it, and the fish as a thin vertical line (its colour varies per fish)
crossing the track. Detection is by *shape*, so it works for any fish.
"""
import numpy as np


def classify(rgb, cfg):
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    # your bar: bright lime green; also accept brighter / whiter / yellower shades
    # (the bar may light up while the mouse is held)
    green = (((g >= cfg["bar_min_g"] - 40) & (g - b >= 30) & (g >= r - 25) & (mn >= 90))
             | (mn >= 200))
    dark = (mx <= cfg["track_max"]) & (mx - mn <= 24)
    return green, dark


def presence(band, cfg):
    """0..1: how much the region looks like the reel track (columns that are uniformly
    track/bar from top to bottom). ~0.9+ while reeling, <0.15 otherwise. Doesn't care
    what colour the bar is, so a held/glowing bar still counts."""
    green, dark = classify(band, cfg)
    r, g, b = (band[..., i].astype(np.int16) for i in range(3))
    mn = np.minimum(np.minimum(r, g), b)
    other_bright = mn >= 90                     # any bright bar-ish pixel
    return float(((dark | green | other_bright).mean(axis=0) >= 0.9).mean() *
                 (1.0 if dark.mean() >= 0.15 else 0.0))


def _close_rows(mask, k=8):
    """Fill horizontal gaps up to k px (the fish line and bar arrows)."""
    h, w = mask.shape
    c = np.zeros((h, w + 1), dtype=np.int32)
    c[:, 1:] = np.cumsum(mask, axis=1)

    def window_any(m_cum, r):
        lo = np.clip(np.arange(w) - r, 0, w)
        hi = np.clip(np.arange(w) + r + 1, 0, w)
        return (m_cum[:, hi] - m_cum[:, lo]) > 0

    dil = window_any(c, k // 2)
    c2 = np.zeros((h, w + 1), dtype=np.int32)
    c2[:, 1:] = np.cumsum(~dil, axis=1)
    return ~window_any(c2, k // 2)


def _longest_runs(mask):
    """Length of the longest run of True in each row."""
    h, w = mask.shape
    padded = np.zeros((h, w + 2), dtype=np.int8)
    padded[:, 1:-1] = mask
    d = np.diff(padded, axis=1)
    out = np.zeros(h, dtype=np.int32)
    for y in range(h):
        starts = np.where(d[y] == 1)[0]
        if starts.size:
            ends = np.where(d[y] == -1)[0]
            out[y] = (ends - starts).max()
    return out


def find_track(rgb, cfg):
    """Find the reel track in a full-window frame.
    Returns (y0, y1, x0, x1) in pixels of rgb, or None."""
    H, W = rgb.shape[:2]
    top = int(H * cfg["reel_min_y"])
    region = rgb[top:]
    green, dark = classify(region, cfg)
    member = _close_rows(green | dark)
    runs = _longest_runs(member)
    # a track row: long dark/green run AND it contains a chunk of the lime bar
    rows = np.where((runs >= W * 0.3) & (green.sum(axis=1) >= W * 0.03))[0]
    if rows.size == 0:
        return None
    best = None
    for band in np.split(rows, np.where(np.diff(rows) > 2)[0] + 1):
        h = band[-1] - band[0] + 1
        if not 12 <= h <= 70:
            continue
        y0, y1 = band[0] + top, band[-1] + 1 + top
        g_band = green[band[0]:band[-1] + 1]
        # the track must contain some of the green bar (and the bar must be inside it)
        gcols = (g_band.mean(axis=0) >= 0.5).sum()
        if gcols < W * 0.02:
            continue
        cols = np.where(member[band[0]:band[-1] + 1].mean(axis=0) >= 0.6)[0]
        # longest contiguous span of track columns (allow small gaps for the fish line)
        spans = np.split(cols, np.where(np.diff(cols) > 8)[0] + 1)
        span = max(spans, key=len)
        x0, x1 = int(span[0]), int(span[-1]) + 1
        if x1 - x0 < W * 0.33:
            continue
        cand = (h, y0, y1, x0, x1)
        if best is None or cand[0] > best[0]:
            best = cand
    return None if best is None else best[1:]


class GreenReading:
    __slots__ = ("fish", "bar_l", "bar_r", "fish_rgb", "bar_rgb")

    def __init__(self, fish, bar_l, bar_r):
        self.fish, self.bar_l, self.bar_r = fish, bar_l, bar_r
        self.fish_rgb = self.bar_rgb = None


def track_rows(band, cfg):
    """The reel UI bounces up/down during effects, so find which rows of a (taller) grab
    actually contain the track. Returns (r0, r1) or None."""
    green, dark = classify(band, cfg)
    a = band.astype(np.int16)
    warm = ((a[..., 1] - a[..., 2]) >= 12) | (((a[..., 0] - a[..., 2]) >= 22) & ((a[..., 1] - a[..., 2]) >= 5))
    member = (green | dark | warm).mean(axis=1)
    rows = np.where(member >= 0.8)[0]
    if rows.size < 6:
        return None
    blocks = np.split(rows, np.where(np.diff(rows) > 1)[0] + 1)
    blk = max(blocks, key=len)
    if len(blk) < 6:
        return None
    return int(blk[0]), int(blk[-1]) + 1


# which bar colours the equipped rod uses: "green" (lime/olive, e.g. Blade of Glorp),
# "bright" (white -> pink -> red + slash marks, Ruinous Oath), or "auto" (unknown rod:
# green first, the rest only if green finds nothing). Set by the macro when the rod changes.
STYLE = "auto"


def bar_pixels(a):
    """Pixels that belong to a catch bar, any rod's colours: lime (Glorp etc.), dimmed
    olive/brown, white / pink / red (Ruinous Oath: white, turning pink -> red as it shrinks
    during a perfect catch; dark red when dimmed). The track itself is dark and neutral."""
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    gb, rb, bg = g - b, r - b, b - g
    mean = (r + g + b) / 3
    green = ((gb >= 12) | ((rb >= 18) & (gb >= 5))) & (bg < 10) & (rb >= 12)
    white = (mean >= 170) & (rb >= -12) & (np.abs(gb) <= 25)     # white / light pink
    # pink / red / dark red: clearly saturated (reddish-brown dirt is greyer: r-b < 0.35 r)
    red = (rb >= 28) & (r >= 70) & (bg < 12) & (rb >= 0.38 * r)
    # salmon pink / faded tan: the Oath bar turns these when the fish is OUTSIDE it
    # (e.g. 190,134,134 and 77,68,57) - exactly when it matters most to keep seeing it
    salmon = (r >= 150) & (rb >= 40) & (rb >= 0.25 * r) & (np.abs(gb) <= 20)
    # boss reels (e.g. Olympian Devil): the bar glows magenta / mint green (seen in videos:
    # 238,134,223 and 55,182,115). Checked: changes nothing on recorded Ruinous Oath reels.
    magenta = (r >= 170) & (b >= 150) & (g <= 0.7 * np.minimum(r, b))
    mint = (g >= 150) & (g - r >= 60) & (g - b >= 40)
    # pale mint / pale lavender bars on Terminus boss reels (190,238,214 / 175,94,194)
    pale_mint = (g >= 175) & (g - r >= 25) & (g - b >= 8) & (b >= 120)
    lavender = (r >= 140) & (b >= 140) & (g <= 0.72 * np.minimum(r, b))
    # ice-blue bars (seen on a Verdant Oath video: 176,216,241 fading to 135,171,205)
    ice = (b >= 150) & (b - r >= 40) & (g - r >= 20) & (mean >= 125)
    if not _PALE:
        return green | white | red | salmon | magenta | mint
    return green | white | red | salmon | magenta | mint | pale_mint | lavender | ice


def progress_pixels(a):
    """Filled part of the catch-progress bar: green, or white (Ruinous Oath)."""
    mean = a.mean(axis=2)
    green = ((a[..., 1] - a[..., 2]) >= 20) & (mean >= 60)
    if STYLE == "castbound":
        # rainbow fill: lime -> yellow -> aqua -> blue; the empty part is dark grey-blue
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        rainbow = (np.maximum(np.maximum(r, g), b) >= 150) & ((np.maximum(np.maximum(r, g), b)
                                                              - np.minimum(np.minimum(r, g), b)) >= 70)
        return rainbow
    if STYLE == "green":
        return green
    if STYLE == "darkheart":
        # Darkheart fills its progress bar BLACK (~0-25); the empty part is grey (~60)
        return mean <= 30
    white = (mean >= 200) & (np.abs(a[..., 0] - a[..., 2]) <= 30)
    # during a perfect streak the Oath progress bar turns pink, then red
    red = ((a[..., 0] >= 180) & ((a[..., 0] - a[..., 1]) >= 50)
           & (np.abs(a[..., 1] - a[..., 2]) <= 25))
    return green | white | red


def _read_castbound(band, expect_w=None):
    """Castbound: light-purple (lavender) track, rainbow bar (aqua through its middle,
    dark green while the fish is outside it), the fish shown as a purple SWORD, and a pink
    diamond riding on the bar (ignored). Learned from a showcase video."""
    h, w = band.shape[:2]
    a = band.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    lum = (r + g + b) / 3
    lav = (b > g + 12) & (r > g + 4) & (lum > 35) & (lum < 150)
    sword = (b - g >= 50) & (r - g >= 10) & (r < 0.8 * b) & (r < 175) & (lum >= 45)
    track = (lav & ~sword).mean(axis=0) >= 0.5
    sw = sword.mean(axis=0) >= 0.35
    # ---- fish: the sword's blade (thin purple block); widest-allowed ~8% of the track
    fish = None
    idx = np.flatnonzero(sw)
    if idx.size:
        groups = [gr for gr in np.split(idx, np.where(np.diff(idx) > 2)[0] + 1)
                  if 2 <= len(gr) <= max(6, int(0.08 * w))]
        if groups:
            # the real sword is deep blue-purple (blue-green ~95-130); a see-through track over
            # a pink/purple background passes the colour test too, but much more weakly (~55-60)
            bg_ = (b - g).astype(np.float32)
            gr = max(groups, key=lambda gr: float(bg_[:, gr].mean()))
            fish = (gr[0] + gr[-1] + 1) / 2 / w
    # ---- bar: the longest stretch that is not track (the sword over it is bridged)
    cols = np.flatnonzero(~track)
    if cols.size < w * 0.04:
        return None
    runs = np.split(cols, np.where(np.diff(cols) > 3)[0] + 1)
    def real(run):
        # a run that is only sword (fish outside the bar) is not the bar
        return (~sw[run]).sum()
    runs = [x for x in runs if real(x) >= w * 0.04]
    if not runs:
        return None
    if expect_w:
        span = min(runs, key=lambda x: abs(real(x) - expect_w * w))
    else:
        span = max(runs, key=real)
    lo, hi = span[0], span[-1]
    while lo < hi and sw[lo]:            # the sword touching an end of the bar isn't bar
        lo += 1
    while hi > lo and sw[hi]:
        hi -= 1
    if hi - lo + 1 < w * 0.04:
        return None
    return GreenReading(fish, lo / w, (hi + 1) / w)


def _read_darkheart(band, expect_w=None):
    """Darkheart: neutral grey see-through track (~61), a near-BLACK bar (~16) with white
    arrow icons, and the fish as a black stick with a thin light-grey outline (~130) that
    runs through the whole track. Inside the black bar only the two outline edges show.
    Learned from two screenshots of the user's game (2026-12-19)."""
    h, w = band.shape[:2]
    if h < 4 or w < 40:
        return None
    lum = band.astype(np.int16).mean(axis=2)
    dark = (lum < 40).mean(axis=0)
    light = (lum >= 95).mean(axis=0)
    # ---- fish: light outline lines through (nearly) every row of the track, 4-10 px apart
    fish = None
    idx = np.flatnonzero(light >= 0.8)
    if idx.size:
        lines = [g for g in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1) if len(g) <= 3]
        cent = [(g[0] + g[-1]) / 2 for g in lines]
        pairs = [(c0 + c1) / 2 for c0, c1 in zip(cent, cent[1:]) if 4 <= c1 - c0 <= 10]
        if pairs:
            fish = pairs[0] if len(pairs) == 1 else None
            if fish is None:
                # several: the one whose inside is darkest (the stick is black)
                fish = min(pairs, key=lambda c: lum[:, max(int(c) - 1, 0):int(c) + 2].mean())
        elif len(cent) == 1:
            # one edge hidden (bar end, effect): the stick is on its dark side
            c = cent[0]; i = int(round(c))
            left = lum[:, max(i - 5, 0):max(i - 1, 0)].mean() if i > 2 else 999
            right = lum[:, i + 2:i + 6].mean() if i + 6 <= w else 999
            fish = c - 3.5 if left < right else c + 3.5
        if fish is not None:
            fish = (fish + 0.5) / w
    # ---- bar: near-black columns; bridge arrow icons and the fish outline, never grey track
    cols = np.flatnonzero(dark >= 0.6)
    if cols.size < w * 0.04:
        return None
    col_lum = lum.mean(axis=0)
    def joins(i):
        gap = cols[i + 1] - cols[i] - 1
        if gap <= 2:
            return True
        if gap > 14:
            return False
        g = col_lum[cols[i] + 1:cols[i + 1]]
        trackish = (g >= 45) & (g <= 85) & (light[cols[i] + 1:cols[i + 1]] < 0.5)
        return trackish.mean() < 0.5
    cuts = [i for i in range(len(cols) - 1) if not joins(i)]
    runs = [r for r in np.split(cols, np.array(cuts, dtype=int) + 1) if len(r) >= w * 0.04]
    if not runs:
        return None
    if expect_w:
        span = min(runs, key=lambda r: abs((r[-1] - r[0] + 1) - expect_w * w))
    else:
        span = max(runs, key=len)
    return GreenReading(fish, span[0] / w, (span[-1] + 1) / w)


def _normalised(band):
    """Undo a whole-screen tint / dimming (boss fights tint everything blue or purple,
    Dreambreaker dims the screen): scale each colour so the band's brightest pixels are
    back to their usual level. None if the picture already looks normal."""
    a = band.astype(np.float32)
    hi = np.percentile(a.reshape(-1, 3), 99.0, axis=0)
    if hi.max() < 40:
        return None                                   # nothing bright in it: not a reel
    gain = np.clip(235.0 / np.maximum(hi, 1.0), 0.7, 1.8)
    if np.all(np.abs(gain - 1.0) < 0.08):
        return None
    return np.clip(a * gain, 0, 255).astype(np.uint8)


def read_band(band, cfg, expect_w=None):
    r = _read_band_styled(band, cfg, expect_w)
    if (r is None or r.fish is None) and _NORMALISE:
        nb = _normalised(band)
        if nb is not None:
            r2 = _read_band_styled(nb, cfg, expect_w)
            if r2 is not None and r2.fish is not None:
                global LAST_NORM
                LAST_NORM = (band, nb)            # the macro's checks use the corrected picture
                # (kept as the picture itself, not id(band): ids are reused once a picture is
                # freed, and a later picture could then get this old corrected one)
                return r2
    return r


LAST_NORM = (None, None)


def checked_band(band):
    """The picture the last reading actually used (brightness-corrected if it was)."""
    return LAST_NORM[1] if LAST_NORM[0] is band else band


import os as _os2
_THIN = _os2.environ.get("RG_THIN", "1") == "1"
# Ruinous Oath blue-grey line: a see-through track over lavender scenery shows faint bluish
# specks in clusters; a real fish line stands alone (checked on 34,744 saved Oath frames)
_ISO = _os2.environ.get("RG_ISO", "1") == "1"
_JOIN = _os2.environ.get("RG_JOIN", "1") == "1"
_GLUM = _os2.environ.get("RG_GLUM", "0") == "1"   # off: worse together with RG_JOIN (sim + real Glorp reels)
_NORMALISE = _os2.environ.get("RG_NORM", "1") == "1"


def _read_band_styled(band, cfg, expect_w=None):
    if STYLE == "castbound":
        return _read_castbound(band, expect_w)
    if STYLE == "darkheart":
        return _read_darkheart(band, expect_w)
    if STYLE == "green":
        return _read_band(band, cfg, expect_w, False)
    if STYLE == "bright":
        return _read_band(band, cfg, expect_w, True)
    return _read_band(band, cfg, expect_w, False) or _read_band(band, cfg, expect_w, True)


import os as _os
import time as _time_mod
_LUM_RULE = _os.environ.get("RG_LUM", "1") == "1"
_PALE = _os.environ.get("RG_PALE", "1") == "1"


class Decor:
    """Some rods draw a fixed picture over the track (Noiseform: green grass blades across
    the middle). It looks like bar, but it never moves. Learned per reel: a column that
    looks like bar again and again while the real bar is somewhere else is decoration."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.w = None
        self.out_n = None            # frames this column was well away from the read bar
        self.out_hit = None          # ...and still looked like bar
        self.mask = None

    def note(self, band, r, now=None):
        # count at most ~50 times a second, so it learns at the same pace on fast screens
        _t = _time_mod.monotonic() if now is None else now
        if _t - getattr(self, "_last_note", 0.0) < 0.014:     # (60 looks/s and slower: unchanged)
            return
        self._last_note = _t
        w = band.shape[1]
        if self.w != w:
            self.w, self.out_n, self.out_hit, self.mask = w, np.zeros(w), np.zeros(w), None
        x = np.arange(w) / w
        away = (x < r.bar_l - 0.04) | (x > r.bar_r + 0.04)
        if r.fish is not None:
            away &= np.abs(x - r.fish) > 0.03
        hit = bar_pixels(band.astype(np.int16)).mean(axis=0) >= 0.5
        self.out_n += away
        self.out_hit += away & hit
        m = (self.out_n >= 25) & (self.out_hit >= 0.85 * self.out_n)
        m[:int(0.04 * w) + 1] = False           # track ends: the bar meets the wall here
        m[w - int(0.04 * w) - 1:] = False
        self.mask = m if m.any() else None

    def get(self, w):
        return self.mask if self.w == w else None


def line_columns(band):
    """Columns that look like a fish line: thin, and clearly brighter or darker than the
    pixels on both sides in most rows (the test fish_by_shape uses), or bluer than red in
    a thin group (Ruinous Oath's blue-grey line)."""
    h, w = band.shape[:2]
    out = np.zeros(w, bool)
    if w < 20 or h < 4:
        return out
    s3 = band.astype(np.int16)
    a = s3.sum(axis=2)
    for k in (3, 5):
        C = a[:, k:-k]
        dl = C - a[:, :-2 * k]
        dr = C - a[:, 2 * k:]
        m = np.minimum(np.abs(dl), np.abs(dr))
        ok = ((dl > 0) == (dr > 0)) & (np.abs(a[:, :-2 * k] - a[:, 2 * k:]) < np.maximum(m, 1))
        strong = (np.where(ok, m, 0) > 45).mean(axis=0)
        out[k:w - k] |= strong >= 0.8
    blue = ((s3[..., 2] - s3[..., 0]) >= 14).mean(axis=0) >= 0.2
    idx = np.where(blue)[0]
    if idx.size:
        for gr in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1):
            if len(gr) <= max(10, w // 50):
                out[gr] = True
    return out


class Scenery:
    """Scenery seen through the see-through track (pale outlines, rocks) can look exactly
    like a fish line. It never moves, so: a column that looks like a fish line again and
    again while the fish is read somewhere else is scenery, and the fish finders skip it
    (checked against the game's own progress bar on 159 recorded Ruinous Oath reels)."""

    def __init__(self):
        self.on = True
        self.reset()

    def reset(self):
        self.w = None
        self.n = self.hit = self.at = None
        self.cols = None

    def note(self, band, r, now=None):
        # count at most ~50 times a second, so it learns at the same pace on fast screens
        _t = _time_mod.monotonic() if now is None else now
        if _t - getattr(self, "_last_note", 0.0) < 0.014:     # (60 looks/s and slower: unchanged)
            return
        self._last_note = _t
        # learned and checked on Ruinous Oath reels only: the macro switches it on per rod
        # (self.on), so every other rod reads exactly as before
        if not _SCEN or not self.on or r is None or r.fish is None:
            return
        w = band.shape[1]
        if self.w != w:
            self.w, self.n, self.hit, self.at, self.cols = w, np.zeros(w), np.zeros(w), np.zeros(w), None
        x = np.arange(w) / w
        away = np.abs(x - r.fish) > 0.05
        line = line_columns(band)
        # a little slack: the outline sways a pixel or two
        line = line | np.r_[line[1:], False] | np.r_[False, line[:-1]]
        self.n += away
        self.hit += away & line
        self.at += np.abs(x - r.fish) <= 0.012
        # the real fish's own spot is read as the fish most of the time; scenery only now
        # and then (spread over the outline's few pixels)
        at = np.convolve(self.at, np.ones(7), "same")
        m = (self.n >= 20) & (self.hit >= 0.7 * self.n) & (at < 0.25 * self.hit)
        if not m.any():
            self.cols = None
            return
        idx = np.where(m)[0]
        self.cols = [((g[0] - 2) / w, (g[-1] + 3) / w)
                     for g in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1)]

    def get(self, w):
        return self.cols if (self.on and self.w == w and self.cols) else None

    def blocked(self, x):
        return self.on and bool(self.cols) and any(a0 <= x <= a1 for a0, a1 in self.cols)


DECOR = Decor()
SCENERY = Scenery()
_SCEN = _os2.environ.get("RG_SCEN", "1") == "1"


def _read_band(band, cfg, expect_w, ext):
    """band: rgb crop exactly covering the track.
    Returns GreenReading (positions as fractions 0..1 of the track) or None if no bar.

    The bar is bright lime while the fish is inside it, and dims to a dark olive/brown
    while the fish is outside it (the track also turns see-through then). So the bar is
    found as the block of columns that are clearly warmer/greener than the neutral track,
    and the fish as the thin purple line (blue above green), with a fallback for the dark
    line drawn over a bright bar."""
    h, w = band.shape[:2]
    a = band.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    gb = (g - b).mean(axis=0)              # greenness per column
    rb = (r - b).mean(axis=0)              # warmth per column
    bg = (b - g).mean(axis=0)              # purple-ness per column

    # ---- fish line
    fish = None
    rows_purple = ((b - g) >= 22).mean(axis=0)          # how much of the height is purple
    edge = max(3, w // 60)
    purple = np.where((bg >= 22) & (rows_purple >= 0.7))[0]
    purple = purple[(purple >= edge) & (purple < w - edge)]
    if purple.size:
        def stands_out(gr):
            # a real fish line is thin: clearly more purple than the area just beside it
            # on BOTH sides (purple scenery / tinted track ends are wide)
            k0, k1, pad = gr[0], gr[-1] + 1, max(6, w // 60)
            sides = [bg[max(k0 - 2 * pad, 0):max(k0 - 3, 0)], bg[k1 + 3:k1 + 2 * pad]]
            sides = [x for x in sides if x.size >= 3]
            return len(sides) == 2 and all(bg[gr].mean() - np.median(x) >= 14 for x in sides)
        groups = [gr for gr in np.split(purple, np.where(np.diff(purple) > 1)[0] + 1)
                  if len(gr) <= max(10, w // 50) and stands_out(gr)]
        if groups:
            gr = max(groups, key=lambda gr: bg[gr].mean())
            fish = (gr[0] + gr[-1] + 1) / 2 / w

    # ---- bar: warm/green columns (bright or dimmed), not the purple line
    # the bar (lime, or brown/olive when dimmed) always has red well above blue (>= ~29);
    # green scenery showing through the see-through track has red ~= blue
    barcol = (((gb >= 12) | ((rb >= 22) & (gb >= 5))) & (bg < 10) & (rb >= 12)) | \
             ((bar_pixels(a).mean(axis=0) >= 0.6) if ext else False)
    if ext:
        # Ruinous Oath's bar dims to a flat olive (~80,90,69: red only ~11 above blue) while
        # the fish is outside it. Accept that only as a flat block, uniform top to bottom.
        mean = a.mean(axis=2)
        olive = ((g - b) >= 12) & ((r - b) >= 3) & ((g - r) >= 3) & (mean >= 45) & (mean <= 150)
        flat = mean.std(axis=0) <= 14
        barcol = barcol | ((olive.mean(axis=0) >= 0.8) & flat)
    # a bar is always clearly brighter than the (dark) track it sits on. Over a red sky
    # (Terminus, boss arenas) the see-through track turns dark maroon, which on colour
    # alone passes as a dimmed brown bar
    col_lum = a.mean(axis=2).mean(axis=0)
    track_lum = float(np.percentile(col_lum, 20))
    dark_cols = col_lum <= track_lum
    trk = a[:, dark_cols].reshape(-1, 3).mean(axis=0) if dark_cols.any() else np.zeros(3)
    if STYLE == "green" and _LUM_RULE and _GLUM and track_lum < 90:
        # lime bars (Blade of Glorp): a tinted see-through track can look green too, but the
        # bar - even dimmed - is always clearly brighter than the track
        barcol = barcol & (col_lum >= track_lum + 14)
    if track_lum < 130 and trk[0] - trk[2] >= 25 and trk[0] >= 1.6 * trk[1] and _LUM_RULE:
        # red context: the track glows orange/red where the sky shows through. Bars here
        # are pink / white / mint / lavender / olive - all with plenty of blue - or, if
        # red (Ruinous Oath mid-streak), far brighter than the track
        cr = r.mean(axis=0).astype(float)
        cb = b.mean(axis=0).astype(float)
        bluish = cb >= 0.5 * np.maximum(cr, 1)
        barcol = barcol & (col_lum >= track_lum + 14) & (bluish | (col_lum >= track_lum + 60))
    decor = DECOR.get(w)
    if decor is not None:
        barcol = barcol & ~decor
    cols = np.where(barcol)[0]
    if cols.size < w * 0.04:
        return None
    # bridge the fish line / arrows / Ruinous Oath's slash marks cutting across the bar
    lum = a.mean(axis=2)
    def joins(i):
        gap = cols[i + 1] - cols[i]
        if gap <= 10:
            return True
        if decor is not None and decor[cols[i] + 1:cols[i + 1]].mean() >= 0.6:
            # the bar passing under a fixed decoration: bridge only if bar-coloured
            # on both sides right next to it
            return True
        if not ext or gap > max(10, w // 20):
            return False
        # bright bars (Ruinous Oath): the grey arrow icons and slash marks cut the bar into
        # pieces - join them when the gap is arrow/slash sized and not track-dark
        g = lum[:, cols[i] + 1:cols[i + 1]]
        if float(np.median(g)) >= 45:
            return True
        # a wider gap is only bridged if it's a near-black slash mark (Ruinous Oath),
        # never scenery
        g = lum[:, cols[i] + 1:cols[i + 1]]
        return float((g < 16).mean()) >= 0.2
    cuts = [i for i in range(len(cols) - 1) if not joins(i)]
    spans = np.split(cols, np.array(cuts, dtype=int) + 1)
    if expect_w and _JOIN and len(spans) > 1:
        # something crossing the bar (a light beam, an effect) can cut it in two: pieces
        # that together make exactly the expected width are one bar
        W = expect_w * w
        joined = []
        for i in range(len(spans) - 1):
            a0, a1 = spans[i], spans[i + 1]
            gap = a1[0] - a0[-1] - 1
            total = a1[-1] - a0[0] + 1
            if gap <= 0.4 * W and abs(total - W) <= 0.12 * W and min(len(a0), len(a1)) >= 0.15 * W:
                joined.append(np.arange(a0[0], a1[-1] + 1))
        spans = spans + joined
    if expect_w:
        # we know how wide the bar is: prefer the candidate of that width (scenery seen
        # through the track can also look green/warm)
        W = expect_w * w
        span = min(spans, key=lambda sp: abs(len(sp) - W))
        if len(span) > 1.25 * W and not _clean_edges(a, span) \
                and not (ext and _UNIFORM and _uniform_block(a, span, w)):
            # (Ruinous Oath: the bar widens ~1.5x and turns see-through dark red when the
            # perfect is lost; one even colour end to end is that wider bar, not scenery)
            # (a span with crisp bar edges at both ends is the real bar that has grown,
            # e.g. Ruinous Oath's bar re-growing after its shrink: keep it whole)
            span = _cut_to_bar(a, span, W)
        elif len(span) < 0.6 * W:
            span = max(spans, key=len)
    else:
        span = max(spans, key=len)
    if len(span) < w * 0.04:
        return None
    bar_l, bar_r = span[0] / w, (span[-1] + 1) / w
    if decor is not None and expect_w:
        near = lambda i0, i1: decor[max(i0, 0):max(min(i1, w), 0)].any()
        under_r = near(span[-1] + 1, span[-1] + 4)
        under_l = near(span[0] - 3, span[0])
        if under_r and not under_l:
            bar_r = min(bar_l + expect_w, 1.0)
        elif under_l and not under_r:
            bar_l = max(bar_r - expect_w, 0.0)

    if fish is not None and not (bar_l - 0.01 <= fish <= bar_r + 0.01):
        # e.g. Noiseform: the track's dark-blue shading passes as a purple line while the
        # real (near-black) line sits on the bright bar
        inner = _dark_line_in_bar(a, span)
        if inner is not None and (b - g)[:, int(fish * w)].mean() < 40 and lum[:, int(fish * w)].mean() < 50:
            fish = inner
    if fish is None:
        # any colour of fish line (e.g. the Ancient Dragon's dark-grey line): find it by shape
        fish = fish_by_shape(band, exclude=((bar_l, bar_l), (bar_r, bar_r)))
    if fish is None and ext:
        # blue-grey line (Ruinous Oath) over a red/white bar, even where a slash crosses it:
        # thin columns that are clearly bluer than red in most rows
        blue = ((b - r) >= 14).mean(axis=0)
        # a slash across the line can hide most of it: 20% of rows is enough (the bar's grey
        # arrow icons are neutral grey, never bluer than red, so they can't pass)
        cand = np.where(blue >= 0.2)[0]
        cand = cand[(cand >= edge) & (cand < w - edge)]
        if cand.size:
            bluer = (b - r).mean(axis=0)
            def thin_line(gr):
                # a fish line is thin and clearly bluer than the track on BOTH sides; the
                # track's own ends fade slightly blue (a gradient, not a line)
                k0, k1, pad = gr[0], gr[-1] + 1, max(6, w // 60)
                sides = [bluer[max(k0 - 2 * pad, 0):max(k0 - 2, 0)], bluer[k1 + 2:k1 + 2 * pad]]
                sides = [x for x in sides if x.size >= 3]
                return len(sides) == 2 and all(bluer[gr].mean() - np.median(x) >= 6 for x in sides)
            allg = np.split(cand, np.where(np.diff(cand) > 1)[0] + 1)
            def alone(gr):
                # specks of scenery come 3+ together within a few % of the track
                if not _ISO:
                    return True
                near = max(12, w // 30)
                return sum(1 for o in allg if o is not gr and len(o) <= max(10, w // 50)
                           and min(abs(o[0] - gr[-1]), abs(gr[0] - o[-1])) <= near) < 2
            groups = [gr for gr in allg
                      if len(gr) <= max(10, w // 50)
                      and (not _THIN or 0.04 * w <= gr[0] <= 0.96 * w or thin_line(gr))
                      and alone(gr)
                      and not SCENERY.blocked((gr[0] + gr[-1] + 1) / 2 / w)]
            if groups:
                gr = max(groups, key=lambda gr: blue[gr].mean())
                fish = (gr[0] + gr[-1] + 1) / 2 / w
    if fish is None:
        # dark line over a bright bar: column much darker than its bar neighbours
        lum = a.mean(axis=2).mean(axis=0)
        inside = np.arange(span[0] + 3, span[-1] - 2)
        if inside.size:
            ref = np.median(lum[span[0]:span[-1] + 1])
            # the fish line is dark (~80); the bar's arrow icons are lighter grey (>=130)
            dark_rows = (a.mean(axis=2) < 110).mean(axis=0)
            dips = inside[(lum[inside] < ref * 0.75) & (dark_rows[inside] >= 0.5)]
            if dips.size:
                groups = [gr for gr in np.split(dips, np.where(np.diff(dips) > 1)[0] + 1)
                          if len(gr) <= max(10, w // 50)]
                if groups:
                    gr = min(groups, key=lambda gr: lum[gr].mean())
                    fish = (gr[0] + gr[-1] + 1) / 2 / w
    return GreenReading(fish, bar_l, bar_r)


def _dark_line_in_bar(a, span):
    """A thin near-black vertical line across a bright bar (the fish), or None."""
    w = a.shape[1]
    lum2 = a.mean(axis=2)
    lum = lum2.mean(axis=0)
    inside = np.arange(span[0] + 3, span[-1] - 2)
    if inside.size < 4:
        return None
    ref = np.median(lum[span[0]:span[-1] + 1])
    if ref < 90:
        return None
    dark_rows = (lum2 < 70).mean(axis=0)
    dips = inside[(lum[inside] < ref * 0.5) & (dark_rows[inside] >= 0.7)]
    if not dips.size:
        return None
    groups = [gr for gr in np.split(dips, np.where(np.diff(dips) > 1)[0] + 1)
              if len(gr) <= max(8, w // 60)]
    if len(groups) != 1:
        return None
    gr = groups[0]
    return (gr[0] + gr[-1] + 1) / 2 / w


def _straightness(a):
    col = a.astype(np.int32).sum(axis=2)
    edge = np.abs(np.diff(col, axis=1))                # (rows, w-1) horizontal change
    return (edge > 30).mean(axis=0)                    # edge present in most rows = vertical line


def _clean_edges(a, span, need=0.75):
    """Both ends of the span are sharp vertical lines through (almost) every row: a real
    bar's sides, not scenery fading into the track."""
    s = _straightness(a)
    l, r = int(span[0]), int(span[-1])
    def best(i):
        lo, hi = max(i - 2, 0), min(i + 2, len(s))
        return float(s[lo:hi].max()) if hi > lo else 0.0
    return best(l) >= need and best(r) >= need


_UNIFORM = _os.environ.get("RG_UNIFORM", "1") == "1"


def _uniform_block(a, span, w):
    """The span is one even colour from end to end (a bar), not bar + scenery: nearly every
    column's mean colour is close to the span's median colour, and the columns just outside
    it are clearly different (so it isn't the whole track tinted)."""
    cols = a[:, span].mean(axis=0)                      # (n, 3) mean colour per column
    med = np.median(cols, axis=0)
    near = (np.abs(cols - med).max(axis=1) <= 16).mean()
    if near < 0.9:
        return False
    out = [x for x in (np.arange(max(span[0] - 12, 0), max(span[0] - 2, 0)),
                       np.arange(min(span[-1] + 3, w), min(span[-1] + 13, w))) if x.size >= 4]
    if not out:
        return False
    return all(np.abs(a[:, x].mean(axis=(0, 1)) - med).max() >= 14 for x in out)


def _cut_to_bar(a, span, W):
    """The bar merged with scenery: find the bar's own straight left/right edges
    (sharp in every row) a bar-width apart inside the span."""
    W = int(round(W))
    col = a.astype(np.int32).sum(axis=2)
    edge = np.abs(np.diff(col, axis=1))                # (rows, w-1) horizontal change
    straight = (edge > 30).mean(axis=0)                # edge present in most rows = vertical line
    s0, s1 = max(span[0] - 3, 0), min(span[-1] + 3, a.shape[1] - 2)
    best = None
    for l in range(s0, max(s1 - W, s0) + 1):
        r = min(l + W, a.shape[1] - 2)
        sc = straight[l] + straight[r]
        if best is None or sc > best[0]:
            best = (sc, l, r)
    _, l, r = best
    return np.arange(l + 1, r + 1)


def progress_score(strip):
    """How much a strip looks like the progress bar: every column is either filled
    (green/white) or the dark empty part, and the fill starts at the left."""
    a = strip.astype(np.int16)
    filled = progress_pixels(a).mean(axis=0) >= 0.5
    empty = (a.mean(axis=2) <= 70).mean(axis=0) >= 0.5
    k = int(filled.sum())
    left = filled[:k].mean() if k else 1.0
    return float((filled | empty).mean() * left)


def progress_contrast(rgb, top, ph, c0, c1):
    """How much rows top..top+ph stand out from the rows just above and below them. The real
    progress bar is a thin strip with its own colour (fill + dark empty part + outline); plain
    background or a dark track edge looks the same 3 px further up or down (score near 0).
    progress_score alone gives a plain dark strip full marks (it looks like an empty bar)."""
    H = rgb.shape[0]
    a0, a1 = top - 3, top + ph + 2
    if top < 0 or a0 < 0 or a1 + 1 > H or c1 - c0 < 10:
        return 0.0
    mid = rgb[top:top + ph, c0:c1].astype(np.int16).mean(axis=0)
    up = rgb[a0:a0 + 1, c0:c1].astype(np.int16).mean(axis=0)
    dn = rgb[a1:a1 + 1, c0:c1].astype(np.int16).mean(axis=0)
    d = np.minimum(np.abs(mid - up).sum(axis=1), np.abs(mid - dn).sum(axis=1)) / 3
    return float(np.median(d))


PROG_CONTRAST = 10.0


def read_progress(strip):
    """strip: rgb crop of the progress bar's interior. Returns fill 0..1 (fills from the left)."""
    a = strip.astype(np.int16)
    filled = progress_pixels(a)
    col = filled.mean(axis=0) >= 0.5
    return float(col.mean())


def calibrate(frames, cfg):
    """Find the fixed track rectangle from a teach recording.
    Returns (x0, y0, x1, y1) as fractions of the window, or None."""
    H, W = frames[0].shape[:2]
    top = int(H * cfg["reel_min_y"])
    reel, accs, gaccs = [], np.zeros((H - top, W)), np.zeros((H - top, W))
    for f in frames:
        if f.shape[:2] != (H, W):
            continue
        g, dk = classify(f[top:], cfg)
        runs = _longest_runs(_close_rows(g | dk))
        bar_rows = (runs >= W * 0.3) & (g.sum(axis=1) >= W * 0.05)
        if bar_rows.sum() >= 10:                # this frame shows the reel
            reel.append(f)
            accs += g | dk
            gaccs += g
    if len(reel) < 3:
        return None
    acc, gacc = accs / len(reel), gaccs / len(reel)
    # track rows: nearly always dark-or-green across a wide span, and the bar visits them
    rows = np.where(((acc >= 0.85).sum(axis=1) >= W * 0.3) &
                    ((gacc >= 0.03).sum(axis=1) >= W * 0.03))[0]
    if rows.size == 0:
        return None
    band = max(np.split(rows, np.where(np.diff(rows) > 1)[0] + 1), key=len)
    y0, y1 = band[0] + 2, band[-1] - 1
    if y1 - y0 < 4:
        return None
    col = (acc[y0:y1] >= 0.6).mean(axis=0) >= 0.6
    xs = np.where(col)[0]
    runs = np.split(xs, np.where(np.diff(xs) > 40)[0] + 1)
    # the run that the bar actually moves on
    r = max(runs, key=lambda r: gacc[y0:y1, r[0]:r[-1] + 1].sum())
    return r[0] / W, (y0 + top) / H, (r[-1] + 1) / W, (y1 + top) / H


def find_track_y(img, cfg, valid, confirm=None):
    """Search a column strip (the track's x-range, full height) for the reel track.
    `valid(band)` confirms a candidate. Returns the track's centre row or None."""
    a = img.astype(np.int16)
    green, dark = classify(img, cfg)
    warm = ((a[..., 1] - a[..., 2]) >= 12) | (((a[..., 0] - a[..., 2]) >= 22) & ((a[..., 1] - a[..., 2]) >= 5))
    member = (green | dark | warm).mean(axis=1)
    rows = np.where(member >= 0.8)[0]
    if rows.size < 6:
        return None
    best = None
    for blk in np.split(rows, np.where(np.diff(rows) > 1)[0] + 1):
        if not 8 <= len(blk) <= 80:
            continue
        band = img[blk[0] + 1:blk[-1]]
        if valid(band) and (confirm is None or confirm((blk[0] + blk[-1]) / 2)):
            c = (blk[0] + blk[-1]) / 2
            if best is None or len(blk) < best[1]:
                best = (c, len(blk))
    return None if best is None else best[0]


def track_rows_edges(band, expect_h, n=1):
    """Find the track by SHAPE, not colour: its top and bottom are straight horizontal
    edges running across (almost) the whole width, ~expect_h px apart. Works over any
    background (snow, bright water, boats...). Returns (r0, r1) or None."""
    a = band.astype(np.int16).sum(axis=2)
    H = a.shape[0]
    if H < 8:
        return None
    d = a[1:] - a[:-1]                                   # row y+1 minus row y
    thr = 24
    down = (d < -thr).mean(axis=1)    # gets darker going down (bright bg -> dark track top)
    up = (d > thr).mean(axis=1)       # gets brighter going down
    edge = np.maximum(down, up)
    lo, hi = int(expect_h * 0.6), int(expect_h * 1.5) + 1
    cands = []
    for top in range(H - 1):
        if edge[top] < 0.35:
            continue
        for bot in range(top + lo, min(top + hi, H - 1)):
            if edge[bot] < 0.35:
                continue
            cands.append((edge[top] + edge[bot], top + 1, bot + 1))
    if not cands:
        return None if n == 1 else []
    cands.sort(reverse=True)
    if n == 1:
        return cands[0][1], cands[0][2]
    out = []
    for sc, t, b in cands:                       # distinct candidates, best first
        if all(abs(t - t2) > 3 for t2, _ in out):
            out.append((t, b))
        if len(out) >= n:
            break
    return out


def fish_by_shape(band, exclude=()):
    """Find the fish line by SHAPE: a thin vertical line through the whole track that
    differs from the pixels on BOTH sides of it in every row (any colour: purple fish,
    dark-grey dragon line...). A bar edge differs on one side only, so it isn't picked.
    Returns its x as a fraction of the width, or None."""
    h, w = band.shape[:2]
    if w < 20 or h < 4:
        return None
    a = band.astype(np.int16).sum(axis=2)               # brightness, 0..765
    best = None
    sl = SCENERY.get(w)
    if sl is not None:
        exclude = tuple(exclude) + tuple(sl)
    for k in (3, 5):
        C = a[:, k:-k]
        dl = C - a[:, :-2 * k]
        dr = C - a[:, 2 * k:]
        m = np.minimum(np.abs(dl), np.abs(dr))
        ok = ((dl > 0) == (dr > 0)) & (np.abs(a[:, :-2 * k] - a[:, 2 * k:]) < np.maximum(m, 1))
        score = np.where(ok, m, 0)
        strong = (score > 45).mean(axis=0)
        val = np.median(score, axis=0) * strong
        for x0, x1 in exclude:
            val[max(int(x0 * w) - k - 2, 0):int(x1 * w) - k + 3] = 0
        i = int(np.argmax(val))
        if strong[i] >= 0.8 and (best is None or val[i] > best[0]):
            best = (val[i], (i + k + 0.5) / w)
    return None if best is None else best[1]


# ---- Olympian god fights (Bellona / Apollo / Poseidon / Zeus / Hades, needed for the
# Olympian Godbreaker): their reel is a different picture - a long pale mint-to-lavender
# track (about 1.8x as wide as the normal one, and higher up), a glowing bar of changing
# colour and size that is TALLER than the track, and a thin cyan/lavender fish line.
# Read from a tall, wide grab; returns a GreenReading (track fractions) or None.
OLYMP_TB = None                      # (top, bottom, x0, x1) of the track in the last grab


def read_olympian(strip):
    global OLYMP_TB
    a = strip.astype(np.int16)
    H, W = a.shape[:2]
    lum = a.mean(axis=2)
    bright = lum >= 125
    frac = bright[:, int(0.30 * W):int(0.70 * W)].mean(axis=1)
    rows = np.r_[False, frac >= 0.85, False].astype(np.int8)
    d = np.diff(rows)
    st, en = np.where(d == 1)[0], np.where(d == -1)[0] - 1
    if st.size == 0:
        return None
    i = int(np.argmax(en - st))
    t, b = int(st[i]), int(en[i])
    th = b - t + 1
    if th < 5 or th > 0.3 * H:
        return None
    xs = np.where(bright[(t + b) // 2])[0]
    if xs.size < 0.4 * W:
        return None
    x0, x1 = int(xs[0]), int(xs[-1])
    L = float(x1 - x0)
    # it is centred and long (menus / white water are not both)
    if L < 0.55 * W or abs((x0 + x1) / 2 - W / 2) > 0.08 * W:
        return None
    k = max(2, int(0.25 * th))
    up = a[max(t - k - 1, 0):max(t - 1, 0)]
    dn = a[b + 2:b + 2 + k]
    if up.shape[0] < 1 or dn.shape[0] < 1:
        return None
    OLYMP_TB = (t, b, x0, x1)
    tl = float(np.median(lum[t + 1:b, x0:x1 + 1]))
    over = (up.mean(axis=2).mean(axis=0) >= 0.72 * tl) & (dn.mean(axis=2).mean(axis=0) >= 0.72 * tl)
    # a bar has a top and a bottom: light beams and flares keep going far above/below it
    fu = a[max(t - 3 * k - 1, 0):max(t - 2 * k - 1, 0)].mean(axis=2)
    fd = a[b + 2 + 2 * k:b + 2 + 3 * k].mean(axis=2)
    if fu.shape[0]:
        over &= fu.mean(axis=0) < 0.72 * tl
    if fd.shape[0]:
        over &= fd.mean(axis=0) < 0.72 * tl
    over[:x0] = False
    over[x1 + 1:] = False
    # fish line: thin and cyan just above the track, much more than its neighbours
    fw = max(3, int(0.012 * L))
    cy = ((up[..., 1].astype(np.float32) + up[..., 2]) / 2 - up[..., 0]).mean(axis=0)
    ker = np.ones(3 * fw, np.float32) / (3 * fw)
    left = np.convolve(cy, ker, "full")[:W]                       # mean of [x-3fw+1, x]
    lo = np.r_[np.full(fw, np.nan, np.float32), left[:-fw]]       # ends fw left of x
    right = np.convolve(cy[::-1], ker, "full")[:W][::-1]
    ro = np.r_[right[fw:], np.full(fw, np.nan, np.float32)]
    side = np.nanmax(np.vstack([lo, ro]), axis=0)
    loc = cy - side
    loc[:x0 + fw] = -1e9
    loc[x1 - fw:] = -1e9
    j = int(np.nanargmax(loc))
    fish = (j - x0) / L if loc[j] >= 35 else None
    cols = np.where(over)[0]
    if cols.size == 0:
        r = GreenReading(fish, None, None)
        return r if fish is not None else None
    groups = np.split(cols, np.where(np.diff(cols) > fw + 2)[0] + 1)
    g = max(groups, key=len)
    if len(g) < 0.04 * L:
        return GreenReading(fish, None, None) if fish is not None else None
    return GreenReading(fish, (g[0] - x0) / L, (g[-1] + 1 - x0) / L)


# ---------------------------------------------------------------- Black Fairy (grey reel)
# Black Fairy's own reel: five thin "strings" across the track, the bar is a see-through dark
# box with a thin light border (top and bottom border lines exist only over the bar), the
# FISH is a tall silver dagger standing through the track (sticks out above and below), and a
# small cross marks the bar's middle. Measured on 4p5w66EUwSI / A7293YjrhQM / eBKV7Qh0yRU.
BF_LAST = None
BF_UP, BF_DN = 1.0, 0.65        # how far above / below the bar to look for the dagger (x bar height)


def read_blackfairy(strip):
    """Read the Black Fairy reel from the macro's tall strip. GreenReading(fish, bar_l, bar_r)
    in fractions of the strip width, or None."""
    global BF_LAST
    a = strip.astype(np.int16)
    H, W = a.shape[:2]
    lum = a.sum(2) // 3
    k = 3
    up = np.empty_like(lum); dn = np.empty_like(lum)
    up[k:] = lum[:-k]; up[:k] = lum[:k]
    dn[:-k] = lum[k:]; dn[-k:] = lum[-k:]
    rid = lum - np.maximum(up, dn)                  # thin light horizontal lines
    edge = rid > 6
    cnt = edge.sum(1)
    hw = H / 0.2416 if H > 60 else 922              # window height this strip came from
    hmin, hmax = int(0.024 * hw), int(0.050 * hw)
    cand = [y for y in range(2, H - 2) if cnt[y] >= 0.10 * W and cnt[y] >= cnt[y - 1] and cnt[y] >= cnt[y + 1]]
    x0, x1 = int(0.02 * W), int(0.98 * W)
    box = np.ones(9) / 9
    best = None
    for i, yt in enumerate(cand):
        et = edge[max(0, yt - 1):yt + 2].any(0)
        for yb in cand[i + 1:]:
            h = yb - yt
            if h < hmin: continue
            if h > hmax: break
            eb = edge[max(0, yb - 1):yb + 2].any(0)
            both = et & eb
            # the bar's border lines are continuous; scenery edges are spotty
            dense = np.convolve(both, box, mode="same") >= 0.6
            idx = np.flatnonzero(dense)
            if len(idx) < 0.05 * W: continue
            gaps = np.flatnonzero(np.diff(idx) > max(8, int(0.06 * W)))   # bridge the dagger / cross
            starts = np.r_[idx[0], idx[gaps + 1]]; ends = np.r_[idx[gaps], idx[-1]]
            j = int(np.argmax(ends - starts)); l, r = int(starts[j]) - 4, int(ends[j]) + 4
            l, r = max(l, 0), min(r, W - 1)
            run = r - l + 1
            if run < 0.06 * W: continue
            fill = both[l:r + 1].mean()
            out = np.r_[et[x0:l], et[r + 1:x1]]       # border rows stop at the bar; strings don't
            outb = np.r_[eb[x0:l], eb[r + 1:x1]]
            of = (out.mean() if len(out) else 0) + (outb.mean() if len(outb) else 0)
            # the five strings run across the track outside the bar
            strings_ok = True
            if len(out) >= 0.10 * W and h > 8:
                cols = np.r_[np.arange(x0, max(x0, l - 3)), np.arange(min(x1, r + 4), x1)]
                fr = edge[yt + 3:yb - 2][:, cols].mean(1)
                strings_ok = int(((fr[1:-1] >= 0.3) & (fr[1:-1] >= fr[:-2]) & (fr[1:-1] >= fr[2:])).sum()) >= 2
            mid = (yt + yb) / 2
            prior = 1.0 / (1.0 + ((mid - 0.5 * H) / (0.15 * H)) ** 2)
            score = run * fill * (1 - min(of, 1.0)) * prior * (1.0 if strings_ok else 0.2) * (1 + 0.01 * h)
            if best is None or score > best[0]:
                best = (score, yt, yb, l, r, fill, strings_ok)
    if best is None or best[5] < 0.45 or not best[6]:
        return None
    _, yt, yb, l, r, _, _ = best
    h = yb - yt
    # the dagger: a narrow upright shape standing through the track. Find the column that
    # differs from its neighbours (either way: silver on dark scenery, dark-edged on a bright
    # sky) in the same direction all the way up, just above and just below the bar.
    def col_score(r0, r1):
        r0, r1 = max(0, r0), min(H, r1)
        if r1 - r0 < 3: return None
        L = lum[r0:r1].astype(np.float32)
        o = max(6, int(0.013 * W))
        nb = np.empty_like(L)
        nb[:, o:-o] = (L[:, :-2 * o] + L[:, 2 * o:]) / 2
        nb[:, :o] = L[:, :o]; nb[:, -o:] = L[:, -o:]
        d = L - nb
        return np.abs(d.mean(0)) * np.minimum(1.0, np.abs(np.sign(d).mean(0)) * 1.5)
    above = col_score(yt - int(BF_UP * h), yt - 1)
    below = col_score(yb + 2, yb + 2 + int(BF_DN * h))
    BF_LAST = (yt, yb)
    if above is None:
        return GreenReading(None, l / W, (r + 1) / W)
    sc = above if below is None else 0.6 * above + 0.4 * below
    sc[:x0] = 0; sc[x1:] = 0
    fw = max(3, int(0.008 * W))
    sm = np.convolve(sc, np.ones(fw) / fw, mode="same")
    x = int(np.argmax(sm))
    # narrow: well above the columns a little to each side (scenery, popups, the burst)
    side = max(sm[max(0, x - 7 * fw):max(1, x - 3 * fw)].max(initial=0),
               sm[x + 3 * fw:x + 7 * fw].max(initial=0))
    fish = None
    if sm[x] >= 18 and side <= 0.6 * sm[x]:
        fish = (x + 0.5) / W
    return GreenReading(fish, l / W, (r + 1) / W)


def read_executioner(strip):
    """Black Fairy with its mastery skin 'The Executioner': a bright red rounded bar, and
    the FISH is a pale pink cross on the track. Measured on f-I48qnJ8Hk.
    GreenReading(fish, bar_l, bar_r) in strip fractions, or None."""
    a = strip.astype(np.int16)
    H, W = a.shape[:2]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    hw = H / 0.2416 if H > 60 else 922
    red = (r >= 150) & (r - g >= 90) & (r - b >= 80)
    rows = np.flatnonzero(red.mean(1) >= 0.12)
    if len(rows) < 0.015 * hw:
        return None
    gaps = np.flatnonzero(np.diff(rows) > 2)
    st = np.r_[rows[0], rows[gaps + 1]]; en = np.r_[rows[gaps], rows[-1]]
    j = int(np.argmax(en - st)); y0, y1 = int(st[j]), int(en[j])   # the progress bar is thin
    if y1 - y0 + 1 < 0.015 * hw or y1 - y0 + 1 > 0.06 * hw:
        return None
    q = (y1 - y0) // 4
    idx = np.flatnonzero(red[y0 + q:y1 - q + 1].mean(0) >= 0.5)
    if len(idx) < 0.06 * W:
        return None
    gg = np.flatnonzero(np.diff(idx) > max(8, int(0.08 * W)))       # the cross can cover a part
    s_ = np.r_[idx[0], idx[gg + 1]]; e_ = np.r_[idx[gg], idx[-1]]
    k = int(np.argmax(e_ - s_)); l, rr = int(s_[k]), int(e_[k])
    if rr - l < 0.06 * W:
        return None
    h = y1 - y0 + 1
    Y0, Y1 = max(0, y0 - h // 2), min(H, y1 + h // 2)
    R_, G_, B_ = r[Y0:Y1], g[Y0:Y1], b[Y0:Y1]
    pale = (R_ >= 195) & (G_ >= 165) & (B_ >= 145) & (R_ - B_ >= 12) & (R_ - G_ >= 6)
    fw = max(3, int(0.02 * W))
    sm = np.convolve(pale.mean(0), np.ones(fw) / fw, mode="same")
    x = int(np.argmax(sm))
    fish = (x + 0.5) / W if sm[x] >= 0.25 else None
    return GreenReading(fish, l / W, (rr + 1) / W)


# ---- Oath boss / hunt fights (Wrath of Olympus): heavy effects, grey pill fish stick ----
# built from video cs5kGeW8k9Y (Olympian Devil); used only as a backup on long Oath reels

def read_oath_boss(strip, t, b, expect_w=None):
    """Boss-fight reading for the Oath. strip = tall grab, t/b = track rows.
    Returns (fish, bar_l, bar_r) as fractions, any of them None."""
    a = strip.astype(np.int16); H, w = a.shape[:2]
    lum = a.mean(axis=2); sat = a.max(axis=2) - a.min(axis=2)
    th = b - t
    # ---- fish: grey pill stick (~6 px) straight down through the track: in each track row
    # its centre differs from BOTH pixels 5 px away in the same direction (a bar edge differs
    # on one side only; the diagonal slash doesn't stay in one column)
    tr = a[max(t - 12, 0):min(b + 6, H)].astype(np.int16); L = tr.mean(axis=2); Sg = tr.max(axis=2) - tr.min(axis=2)
    k = 5
    P = np.pad(L, ((0, 0), (k, k)), mode="edge"); lft, rgt = P[:, :-2 * k], P[:, 2 * k:]
    dl, dr = L - lft, L - rgt
    line = (((dl >= 15) & (dr >= 15)) | ((dl <= -15) & (dr <= -15))) & (Sg <= 30) & (L >= 60) & (L <= 170)
    if _STICK_COLOUR:
        # grey stick on a COLOURED bar (red/pink...) can be as bright as the bar: compare colour
        Pc = np.pad(tr, ((0, 0), (k, k), (0, 0)), mode="edge")
        cl = np.abs(tr - Pc[:, :-2 * k]).mean(axis=2); cr = np.abs(tr - Pc[:, 2 * k:]).mean(axis=2)
        line |= (cl >= 25) & (cr >= 25) & (Sg <= 30) & (L >= 60) & (L <= 190)
    score = line.mean(axis=0)
    score = np.convolve(score, np.ones(3) / 3, "same")
    fish = None
    j = int(np.argmax(score))
    if score[j] >= 0.45:
        g = np.where(score >= 0.8 * score[j])[0]
        g = g[np.abs(g - j) <= 4]
        fish = (g[0] + g[-1] + 1) / 2 / w
    # ---- bar: flat bright block inside the track rows that stops at the track edges
    inn = lum[t + 2:b - 2]
    col = np.median(inn, axis=0)
    flat = (np.percentile(inn, 75, axis=0) - np.percentile(inn, 25, axis=0)) <= 20
    base = np.percentile(col, 25)
    outside = np.median(lum[max(t - 30, 0):max(t - 20, 1)], axis=0)   # beams reach far above; the bar's glow doesn't
    # inside contrast vs track, and the block must not continue outside (beam)
    bright = (col - base >= 28) & (col - np.maximum(outside, base) >= 0.45 * (col - base))
    mostly = ((inn - base) >= 28).mean(axis=0) >= 0.6        # flat except where the slash crosses
    cand = bright & (flat | mostly)
    idx = np.where(cand)[0]
    if idx.size:                                   # bridge the fish stick / slash / icons (<= 12 px)
        runs = np.split(idx, np.where(np.diff(idx) > 1)[0] + 1)
        for r0, r1 in zip(runs[:-1], runs[1:]):
            if r1[0] - r0[-1] <= 13:
                cand[r0[-1]:r1[0]] = True
    idx = np.where(cand)[0]
    bar = None
    if idx.size:
        runs = [g for g in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1) if len(g) >= 0.05 * w]
        if runs:
            if expect_w:
                g = min(runs, key=lambda g: abs(len(g) / w - expect_w))
            else:
                g = max(runs, key=len)
            bar = (g[0] / w, (g[-1] + 1) / w)
    return fish, (None if bar is None else bar[0]), (None if bar is None else bar[1])


class BossHazards:
    """Attack warnings in boss fights: a tall column that suddenly appears above the track
    (light beam / harp / spear / sword warning). Found by CHANGE against a slow background,
    only in rows well above the track (the fish icon and the bar's glow stay below)."""
    def __init__(self):
        self.bg = None; self.last_t = None; self.zones = []   # (x0, x1, first_seen, last_seen)
    def reset(self):
        self.__init__()
    def update(self, strip, t, b, now):
        lo, hi = max(t - 90, 0), max(t - 30, 1)
        if hi - lo < 20:
            return []
        reg = strip[lo:hi].astype(np.float32).mean(axis=2)          # rows x cols lum
        if self.bg is None or self.bg.shape != reg.shape:
            self.bg = reg.copy(); self.last_t = now; return []
        dt = min(max(now - self.last_t, 0.0), 0.5); self.last_t = now
        diff = np.abs(reg - self.bg)
        changed = (diff >= _HZ_DIFF).mean(axis=0)                    # per column: share of rows changed
        w = reg.shape[1]
        cols = changed >= _HZ_ROWS
        found = []
        if cols.mean() < 0.4:                                        # not a whole-screen flash / shake
            idx = np.where(cols)[0]
            if idx.size:
                for g in np.split(idx, np.where(np.diff(idx) > 3)[0] + 1):
                    if 0.025 * w <= g[-1] - g[0] + 1 <= 0.3 * w and self._sharp(reg - self.bg if _HZ_ONDIFF else reg, g[0], g[-1]):
                        found.append((g[0] / w, (g[-1] + 1) / w))
            # falling spears / arrows / swords: thin, strongly orange, new
            rgbr = strip[lo:hi].astype(np.int16)
            org = ((rgbr[..., 0] - rgbr[..., 2]) >= 45) & (rgbr[..., 0] >= 100) & (rgbr[..., 0] > rgbr[..., 1] + 15)
            oc = (org.mean(axis=0) >= 0.25) & (changed >= 0.25)
            idx = np.where(oc)[0]
            if idx.size:
                for g in np.split(idx, np.where(np.diff(idx) > 2)[0] + 1):
                    if g[-1] - g[0] + 1 <= 0.03 * w:
                        c = (g[0] + g[-1] + 1) / 2 / w
                        found.append((c - 0.02, c + 0.02))      # a spear hits a bit wider than it looks
        # background follows slowly (~3 s), except where a column is showing (so it stays visible)
        k = min(1.0, dt / 3.0)
        mask = np.ones(w, bool)
        for x0, x1 in found:
            mask[int(x0 * w):int(x1 * w)] = False
        self.bg[:, mask] += k * (reg[:, mask] - self.bg[:, mask])
        self.bg[:, ~mask] += 0.15 * k * (reg[:, ~mask] - self.bg[:, ~mask])
        # zones: merge with existing ones (same place), drop after 0.4 s unseen
        zs = []
        for x0, x1 in found:
            for z in self.zones:
                if x0 < z[1] and x1 > z[0]:
                    zs.append((x0, x1, z[2], now)); break
            else:
                zs.append((x0, x1, now, now))
        for z in self.zones:
            if now - z[3] < 0.4 and not any(z[0] < a[1] and z[1] > a[0] for a in zs):
                zs.append(z)
        self.zones = [z for z in zs if now - z[2] < 3.0]               # strikes are over in ~3 s
        return self.zones

    @staticmethod
    def _sharp(reg, g0, g1):
        """Warning columns have straight, crisp sides top to bottom (wisps and glows are round
        and blurry): each side differs from 4 px outside it in most rows."""
        w = reg.shape[1]
        def side(x_in, x_out):
            if not (0 <= x_out < w):
                return True                          # at the screen edge: one side is enough
            return (np.abs(reg[:, x_in] - reg[:, x_out]) >= _HZ_SIDE).mean() >= 0.7
        ok_l, ok_r = side(min(g0 + 1, w - 1), g0 - 4), side(max(g1 - 1, 0), g1 + 4)
        inner = reg[:, g0 + 2:max(g1 - 1, g0 + 3)]
        flat = float(np.median(inner.std(axis=1))) <= 14 if inner.shape[1] >= 3 else True
        if not flat:
            return False
        if ok_l and ok_r:
            return True
        if not _HZ_ONESIDE or not (ok_l or ok_r) or g1 - g0 + 1 < 0.05 * w:
            return False
        # one crisp side only (the other fades): accept only a column that BRIGHTENS while the
        # ground just beyond its crisp side stays still (camera moves change both)
        if float(np.median(reg[:, g0 + 2:max(g1 - 1, g0 + 3)])) < 10:
            return False
        out = reg[:, max(g0 - 28, 0):max(g0 - 4, 0)] if ok_l else reg[:, min(g1 + 4, w):min(g1 + 28, w)]
        return out.size > 0 and float(np.median(np.abs(out))) <= 6


_HZ_DIFF = float(_os2.environ.get("HZ_DIFF", "12"))
_HZ_ONDIFF = _os2.environ.get("HZ_ONDIFF", "1") == "1"
_HZ_ONESIDE = _os2.environ.get("HZ_ONESIDE", "1") == "1"
_HZ_ROWS = float(_os2.environ.get("HZ_ROWS", "0.7"))
_HZ_SIDE = float(_os2.environ.get("HZ_SIDE", "10"))
_STICK_COLOUR = _os2.environ.get("RG_STICKCOL", "1") == "1"
HAZARDS = BossHazards()


def dodge_target(fish, bar_l, bar_r, zones, margin=0.02, bar_v=0.0, acc=1.2, delay=0.135, strike=0.55):
    """Where to aim the bar centre so it is out of every attack column (boss fights).
    Keeps the fish inside when possible: the closest safe spot to the fish wins.
    Returns the fish itself when nothing threatens the bar."""
    if not zones:
        return fish
    half = (bar_r - bar_l) / 2
    bad = [(z0 - margin, z1 + margin) for z0, z1, *_ in zones]
    hit = lambda c: any(c - half < z1 and c + half > z0 for z0, z1 in bad)
    if not hit(fish) and not hit((bar_l + bar_r) / 2):
        return fish
    cands = [fish] + [z0 - half for z0, _ in bad] + [z1 + half for _, z1 in bad]
    cands = [min(max(c, half), 1 - half) for c in cands]
    ok = [c for c in cands if not hit(c)]
    if not ok:
        return fish
    centre = (bar_l + bar_r) / 2
    def reach(c):                      # time to get there pushing flat out (Oath bar physics)
        d = c - centre
        if abs(d) < 1e-6:
            return 0.0
        v = bar_v if d > 0 else -bar_v
        return delay + (-v + (v * v + 2 * acc * abs(d)) ** 0.5) / acc
    # out of the way before the strike lands comes first; then keep the fish closest
    in_time = [c for c in ok if reach(c) <= strike]
    if in_time:
        return min(in_time, key=lambda c: abs(c - fish))
    return min(ok, key=reach)
