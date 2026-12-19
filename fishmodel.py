"""How fish move, learned from the macro's own recorded reels (debug/reels/*/frames.csv), so the
planner can keep the bar where the fish is AND where it is likely to dart next.

From the user's 167 Oath reels: fish sit still, then dart; a quarter of darts cross >40% of the
track at up to ~9+ track widths/s, far faster than the bar can follow (~1.2/s). Darts from near
an edge go back toward the middle 83-85% of the time and land around the centre. A bar that
waits there catches them; a bar that chases arrives too late.
"""
import csv
import glob
import os

import numpy as np

BINS = 10                 # start-position bins across the track


def despike(f):
    """A big jump that snaps back within two frames is a misread, not the fish."""
    f = np.array(f, float)
    for i in range(1, len(f) - 2):
        if abs(f[i] - f[i - 1]) > 0.08:
            for k in (1, 2):
                if abs(f[i + k] - f[i - 1]) < 0.03:
                    f[i:i + k] = np.linspace(f[i - 1], f[i + k], k + 2)[1:-1]
                    break
    return f


def darts(t, f, min_size=0.08):
    """(start position, end position, start time) of every fast move in one fish path."""
    t, f = np.asarray(t, float), np.asarray(f, float)
    if len(t) < 10:
        return []
    v = np.convolve(np.gradient(f, t), np.ones(3) / 3, "same")
    moving = np.abs(v) > 0.15
    out, i, n = [], 0, len(t)
    while i < n:
        if moving[i]:
            j = i
            while j < n and moving[j]:
                j += 1
            a, b = max(i - 1, 0), min(j, n - 1)
            if abs(f[b] - f[a]) >= min_size:
                out.append((float(f[a]), float(f[b]), float(t[a])))
            i = j
        else:
            i += 1
    return out


def fit(paths, min_size=0.08):
    """paths: list of (t, fish) arrays. Returns a small dict (saved in learned.json)."""
    starts, ends, total = [], [], 0.0
    for t, f in paths:
        f = despike(f)
        total += float(t[-1] - t[0])
        for a, b, _ in darts(t, f, min_size):
            starts.append(a)
            ends.append(b)
    if len(starts) < 30 or total <= 0:
        return None
    starts, ends = np.array(starts), np.array(ends)
    table = []
    for k in range(BINS):
        lo, hi = k / BINS, (k + 1) / BINS
        sel = (starts >= lo - 0.05) & (starts < hi + 0.05)
        e = ends[sel] if sel.sum() >= 8 else ends
        table.append(np.round(np.quantile(e, np.linspace(0.02, 0.98, 25)), 4).tolist())
    return {"rate": round(len(starts) / total, 4), "ends": table, "n": int(len(starts)),
            "seconds": round(total, 1), "tau": 0.04}


def load_paths(root, pattern="*", last=400):
    """Fish paths from the macro's flight recorder."""
    out = []
    for p in sorted(glob.glob(os.path.join(root, pattern, "frames.csv")))[-last:]:
        try:
            r = list(csv.DictReader(open(p)))
        except OSError:
            continue
        t = np.array([float(x["t"]) for x in r])
        f = np.array([float(x["fish"]) if x.get("fish") else np.nan for x in r])
        ok = ~np.isnan(f)
        if ok.sum() > 120:
            out.append((t[ok], f[ok]))
    return out


class Scenarios:
    """Possible fish futures for the planner: no dart, or a dart starting at some moment and
    landing where darts from here usually land. Fixed random numbers keep it repeatable."""

    def __init__(self, model, k=32, seed=7):
        self.m = model
        rs = np.random.RandomState(seed)
        self.k = k
        self.u_time = rs.random_sample(k)        # when the dart starts (quantile of Exp(rate))
        self.u_end = rs.random_sample(k)         # where it lands (quantile of the end table)
        self.ends = np.array(model["ends"], float)
        self.rate = float(model["rate"])
        self.tau = float(model.get("tau", 0.04))

    def futures(self, fpred, tau):
        """fpred: (n,) the planner's no-dart guess at times tau (n,). Returns (k, n) fish paths:
        each scenario follows fpred until its dart, then moves to its landing spot."""
        f0 = float(fpred[0])
        b = min(int(f0 * BINS), BINS - 1)
        q = self.ends[b]
        land = np.interp(self.u_end, np.linspace(0, 1, len(q)), q)            # (k,)
        ts = -np.log(1 - self.u_time * (1 - 1e-9)) / max(self.rate, 1e-6)   # (k,) dart start
        dt = tau[None, :] - ts[:, None]                                    # time since dart
        frac = np.where(dt > 0, 1 - np.exp(-np.maximum(dt, 0) / self.tau), 0.0)
        return fpred[None, :] + frac * (land[:, None] - fpred[None, :])
