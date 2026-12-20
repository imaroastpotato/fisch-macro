"""Black Fairy's Special Action (every 5-8 s during a reel).

A cleaver-shaped panel pops up above the reel with a "SHIFT" key label under its middle. A
marker (a light vertical bar with dark sides) sweeps along the cleaver from one end to the
other (~250 px/s at a 922 px high window, either direction). Pressing the Special Action key
when the marker is over the middle gives +55% progress and stuns the fish for 4 s; pressing
elsewhere gives +10%. Measured on 4p5w66EUwSI and A7293YjrhQM (default grey Black Fairy reel).

How it works: find the white key label (= the middle), keep a short history of the cleaver
band's column brightness; the marker is the column that differs from the recent median (the
only thing that moves). Fit its motion, predict when it reaches the middle, and press the key
that long minus the input/screen latency ahead, from a timer thread so the reel loop's frame
rate doesn't matter. One press per popup. If the marker can't be tracked, press late anyway
for the +10%.
"""
import threading
import time

import numpy as np

# where to look, in window fractions (the label sits at about x 0.50, y 0.70)
POPUP_RECT = (0.33, 0.55, 0.67, 0.80)
LABEL_Y = 0.70 - POPUP_RECT[1]           # grey label centre, down from the crop top, in window heights
LABEL_Y_RED = 0.716 - POPUP_RECT[1]      # red skin: its dark SHIFT pill sits a little lower


def _boxsum(ii, h, w):
    return ii[h:, w:] - ii[:-h, w:] - ii[h:, :-w] + ii[:-h, :-w]


def find_label(lum, ch, hw):
    """The white 'SHIFT' label under the cleaver: a compact white box with dark text.
    Returns (centre x, centre y) in the image, or None."""
    bw, bh = max(8, int(0.050 * hw)), max(4, int(0.015 * hw))
    if lum.shape[0] <= bh + 2 or lum.shape[1] <= bw + 2:
        return None
    m = ((lum > 185) & (ch < 40)).astype(np.int32)
    ii = np.zeros((m.shape[0] + 1, m.shape[1] + 1), np.int32)
    ii[1:, 1:] = m.cumsum(0).cumsum(1)
    s = _boxsum(ii, bh, bw) / float(bh * bw)
    # a label is white with dark above and below it (the diamond): score that contrast
    sc = s.copy()
    sc[bh:] -= s[:-bh]
    sc[:-bh] = np.minimum(sc[:-bh], s[:-bh] - s[bh:])
    sc[:bh] = -1
    sc[-bh:] = -1
    y, x = np.unravel_index(int(np.argmax(sc)), sc.shape)
    if s[y, x] < 0.45:
        return None
    p = max(4, int(0.009 * hw))
    Y0, X0 = max(0, y - p), max(0, x - p)
    Y1, X1 = min(m.shape[0], y + bh + p), min(m.shape[1], x + bw + p)
    # just above and below the label is the dark diamond (a glow may touch its sides)
    above = m[Y0:y, x:x + bw].mean() if y > Y0 else 0.0
    below = m[y + bh:Y1, x:x + bw].mean() if Y1 > y + bh else 0.0
    if max(above, below) > 0.3:          # part of a big white area (lights, sky), not a label
        return None
    if (lum[y:y + bh, x:x + bw] < 110).mean() < 0.05:   # a label has dark text in it
        return None
    # the label's own white columns: the run (small gaps allowed) around the box's middle
    colw = m[y:y + bh].sum(0) >= 2
    mid = x + bw // 2
    l = r = mid
    gap = 0
    while l > 0 and gap <= 2:
        l -= 1
        gap = 0 if colw[l] else gap + 1
    gap = 0
    while r < len(colw) - 1 and gap <= 2:
        r += 1
        gap = 0 if colw[r] else gap + 1
    if r - l - 6 > 0.085 * hw:           # runs on into something else white: use the box
        return float(x + bw / 2.0), int(y + bh // 2)
    cx = (l + 3 + r - 3) / 2.0
    return float(cx), int(y + bh // 2)


def find_label_red(lum, ch, hw, rgb=None):
    """The Executioner skin's key label: a dark rounded pill ('SHIFT' in red letters) on a
    pale pink cross - pale above and below the pill's middle. Returns (centre x, y) or None."""
    bw, bh = max(12, int(0.10 * hw)), max(5, int(0.022 * hw))
    Hh, Ww = lum.shape
    if Hh <= 3 * bh + 2 or Ww <= bw + 2:
        return None
    def integ(mask):
        ii = np.zeros((Hh + 1, Ww + 1), np.int32)
        ii[1:, 1:] = mask.astype(np.int32).cumsum(0).cumsum(1)
        return ii
    dark = _boxsum(integ(lum < 50), bh, bw) / float(bh * bw)        # [Hh-bh+1, Ww-bw+1]
    aw = bw // 2                                                     # cross arm: middle half
    pal = _boxsum(integ((lum > 150) & (ch < 90)), bh - 2, aw) / float((bh - 2) * aw)
    ny, nx = dark.shape
    ys = np.arange(bh, ny - bh - 2)
    if len(ys) == 0:
        return None
    xs = np.arange(nx)
    up = pal[(ys - bh)[:, None], (xs + bw // 4)[None, :]]
    dn = pal[(ys + bh + 2)[:, None], (xs + bw // 4)[None, :]]
    d = dark[ys]
    sc = np.where((d >= 0.75) & (np.minimum(up, dn) >= 0.5), d + np.minimum(up, dn), -1)
    k = int(np.argmax(sc))
    if sc.flat[k] < 0:
        return None
    y, x = int(ys[k // nx]), int(k % nx)
    row = lum[y + bh // 2] < 50
    l, r = x, x + bw - 1
    while l > 0 and row[l - 1]:
        l -= 1
    while r < len(row) - 1 and row[r + 1]:
        r += 1
    if r - l > 0.16 * hw:
        return float(x + bw / 2.0), int(y + bh // 2)
    return float((l + r) / 2.0), int(y + bh // 2)


def _peaks(D, lo, hi, floor, n=3, sep=15):
    """Up to n strongest local peaks of D in [lo, hi) above floor, at least sep apart."""
    seg = D[lo:hi].copy()
    out = []
    for _ in range(n):
        i = int(np.argmax(seg))
        if seg[i] < floor:
            break
        out.append(lo + i)
        seg[max(0, i - sep):i + sep + 1] = 0
    return out


class SpecialAction:
    def __init__(self, press, lat=0.045, log=None, clock=time.time, timer=threading.Timer):
        self.clock = clock
        self.timer_cls = timer
        self.press = press
        self.lock = threading.Lock()               # callable: taps the Special Action key
        self.lat = lat                   # screen + input delay to lead the marker by
        self.log = log
        self.reset()
        self.presses = 0
        self.fallbacks = 0
        self.press_log = []              # (clock time, why) of every press, for the flight recorder
        self.trace = None                # set to [] to record (t, marker x, middle)

    def reset(self):
        if getattr(self, "timer", None) is not None:
            self._cancel()
        self.hist = []                   # column brightness of the cleaver band
        self.track = []                  # (t, marker x)
        self.labels = []                 # recent label centres
        self.first = None                # when this popup was first seen
        self.last_seen = 0.0
        self.done = False
        self.moved = 0
        self.timer = None

    def _fire(self, why):
        with self.lock:
            if self.done:
                return
            self.done = True
        self.presses += 1
        self.press_log.append((self.clock(), why))
        self.press_log = self.press_log[-50:]
        try:
            self.press()
        except Exception:
            if self.log:
                self.log.exception("special action key")
        if self.log:
            self.log.info("Black Fairy special action: pressed (%s)", why)

    def update(self, img, now, hw=922):
        """Feed one look at the popup area (RGB, POPUP_RECT of the window) taken at `now`."""
        r, g, b = img[..., 0], img[..., 1], img[..., 2]
        lum = ((r.astype(np.uint16) + g + b) // 3).astype(np.int16)
        ch = (np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)).astype(np.int16)
        lab, ly0 = find_label(lum, ch, hw), LABEL_Y
        if lab is None:
            lab, ly0 = find_label_red(lum, ch, hw), LABEL_Y_RED
        if lab is not None and (abs(lab[0] - img.shape[1] / 2.0) > 0.015 * hw
                                or abs(lab[1] - ly0 * hw) > 0.01 * hw):
            lab = None                       # the label sits at one spot: mid-window, 0.70 down
        if lab is None:
            if self.first is not None and now - self.last_seen > 0.4:
                self.reset()                 # popup gone
            return
        if self.first is None or now - self.last_seen > 0.4:
            self.reset()
            self.first = now
        self.last_seen = now
        if self.labels and (abs(lab[0] - self.labels[-1][0]) > 2 or abs(lab[1] - self.labels[-1][1]) > 2):
            self.hist, self.track = [], []   # the popup is still sliding/popping in
        self.labels.append(lab)
        self.labels = self.labels[-8:]
        if self.done:
            return
        cx = float(np.median([l[0] for l in self.labels]))
        ly = int(np.median([l[1] for l in self.labels]))
        y0, y1 = max(0, int(ly - 0.115 * hw)), max(1, int(ly - 0.062 * hw))
        if y1 - y0 < 5:
            return
        P = lum[y0:y1].mean(0).astype(np.float32)
        if self.hist and np.array_equal(P, self.hist[-1]):
            return                           # same screen frame as last look (loop > 60 Hz)
        self.hist.append(P)
        self.hist = self.hist[-10:]
        still = (len(self.labels) >= 4
                 and np.ptp([l[0] for l in self.labels[-4:]]) <= 2
                 and np.ptp([l[1] for l in self.labels[-4:]]) <= 2)
        if now - self.first > 1.0 and not self.done and self.moved >= 2 and still:
            # no clean track by now: the marker has gone past - take the small bonus
            self.fallbacks += 1
            self._fire("fallback")
            return
        if len(self.hist) < 4:
            return
        B = np.median(np.array(self.hist[:-1]), 0)
        D = np.convolve(np.abs(P - B), np.ones(5) / 5, mode="same")
        half = int(0.18 * hw)
        lo, hi = max(0, int(cx - half)), min(len(D), int(cx + half))
        if hi - lo < 10:
            return
        peaks = _peaks(D, lo, hi, 12.0)
        if not peaks:
            return
        self.moved += 1                      # something moves along the cleaver (the marker)
        x = self._pick(peaks, now, hw)
        if x is None:
            return
        self.track.append((now, float(x)))
        if self.trace is not None:
            self.trace.append((now, float(x), cx))
        self.track = self.track[-6:]
        if len(self.track) < 3:
            return
        ts = np.array([p[0] for p in self.track]); xs = np.array([p[1] for p in self.track])
        v, x0 = np.polyfit(ts - ts[-1], xs, 1)
        if abs(v) < 0.08 * hw or abs(v) > 1.5 * hw:
            return
        resid = np.abs(xs - (x0 + v * (ts - ts[-1]))).max()
        if resid > 0.012 * hw + 3:
            return
        t_cross = ts[-1] + (cx - x0) / v
        if t_cross < now - 0.05:             # already past the middle
            return
        wait = t_cross - self.lat - self.clock()
        if wait <= 0.004:
            self._cancel()
            self._fire(f"marker {x0:.0f}->{cx:.0f} at {v:.0f} px/s")
        elif wait < 0.2 and len(self.track) >= 4:
            # (re)book the press with the newest estimate; a later look refines it again
            self._cancel()
            self.timer = self.timer_cls(wait, self._fire, args=(f"timed, {v:.0f} px/s",))
            self.timer.daemon = True
            self.timer.start()

    def _cancel(self):
        t, self.timer = self.timer, None
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass

    def _pick(self, peaks, now, hw):
        """Which bright change continues the marker's sweep; restarts the track when the old
        one is lost or has stalled (a still glow is not the marker)."""
        if self.track:
            tp, xp = self.track[-1]
            dt = max(now - tp, 1e-3)
            ok = [x for x in peaks if abs(x - xp) / dt <= 1.6 * hw]
            if len(self.track) >= 2:
                pr = self._pred(now)
                ok = [x for x in ok if abs(x - pr) <= 0.02 * hw + 6]
            if ok:
                return min(ok, key=lambda x: abs(x - (self._pred(now) if len(self.track) >= 2 else xp)))
            stalled = len(self.track) >= 3 and abs(self.track[-1][1] - self.track[0][1]) < 0.02 * hw
            if now - tp <= 0.12 and not stalled:
                return None
        self.track = []
        return peaks[0]

    def _pred(self, t):
        if len(self.track) < 2:
            return self.track[-1][1]
        (t1, x1), (t2, x2) = self.track[-2], self.track[-1]
        v = (x2 - x1) / max(t2 - t1, 1e-3)
        return x2 + v * (t - t2)
