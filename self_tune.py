"""Self-tuning while fishing.

1. DelayMeter - after every reel, measure how late the game really applies a click on THIS
   computer (screen grab + Roblox + display), from the reel's own record of clicks and bar
   positions. The planner steers by that number; a wrong one costs perfects (0.10 s instead of
   the true 0.135 s: 35% perfect instead of 40% in the simulator).
2. Tuner - small, careful experiments on the planner's settings, only on EASY fish (the reel's
   "+15% Progress Speed" text says how hard the fish is). A change is kept only if it beat the
   current settings on the same kind of fish; a trial is stopped the moment the fish leaves
   the bar. Every result is saved, so it keeps improving across sessions.
"""
import re
import threading

import numpy as np


# ------------------------------------------------------------------ delay
class DelayMeter:
    GRID = np.round(np.arange(0.05, 0.255, 0.005), 3)

    def __init__(self, store, log=None):
        self.store = store                  # learned.json dict (keeps "delay_hist", "machine_delay")
        self.log = log

    @staticmethod
    def estimate(t, hold, b, half, A, k, sign=1.0, win=0.3):
        """Best click delay for one reel: replay its clicks through the bar model for many short
        windows and pick the delay whose predicted bar paths fit best. None if too little data."""
        t, hold, b, half = map(np.asarray, (t, hold, b, half))
        if len(t) < 120:
            return None
        dt = 0.005
        G = DelayMeter.GRID
        tot = np.zeros(len(G))
        n = 0
        for i in range(6, len(t) - 6, 5):
            j = int(np.searchsorted(t, t[i] + win))
            if j >= len(t) - 1:
                break
            seg = slice(i - 5, j + 1)
            if np.isnan(b[seg]).any() or np.ptp(half[seg]) > 0.01:
                continue
            h = half[i]
            if b[seg].min() < h + 0.015 or b[seg].max() > 1 - h - 0.015:
                continue                    # walls clamp the bar: skip those windows
            ts = np.arange(t[i], t[j] + 1e-9, dt)
            # input sign for every candidate delay at once
            kk = np.searchsorted(t, ts[None, :] - G[:, None], side="right") - 1
            u = np.where(kk >= 0, np.where(hold[np.clip(kk, 0, None)] > 0, 1.0, -1.0), -1.0) * sign
            # bar path from rest; the unknown starting speed adds v0 * (1 - e^-k tau) / k, and
            # is fitted per candidate (a speed guessed from past frames lags and biases the delay)
            pos = np.empty((len(G), len(ts)))
            v = np.zeros(len(G))
            bb = np.full(len(G), b[i])
            for m in range(len(ts)):
                pos[:, m] = bb
                v = v + (A * u[:, m] - k * v) * dt
                bb = bb + v * dt
            idx = np.clip(np.searchsorted(ts, t[i + 1:j + 1]), 0, len(ts) - 1)
            tau = ts[idx] - ts[0]
            g = tau if k < 1e-6 else (1 - np.exp(-k * tau)) / k
            r = b[i + 1:j + 1][None, :] - pos[:, idx]
            v0 = (r * g[None, :]).sum(1) / max(float(g @ g), 1e-9)
            e = r - v0[:, None] * g[None, :]
            tot += (e * e).mean(axis=1)
            n += 1
        if n < 15:
            return None
        best = int(np.argmin(tot))
        # a flat curve = the reel didn't tell (bar barely moved): no answer
        if tot[best] > 0.85 * np.median(tot):
            return None
        return float(G[best])

    def add_reel(self, rec, A, k, sign=1.0):
        """rec: list of (t, hold, fish, bar_l, bar_r). Updates the stored machine delay.
        Returns the new delay if it changed, else None."""
        if not rec:
            return None
        t = np.array([r[0] for r in rec])
        hold = np.array([1 if r[1] else 0 for r in rec])
        bl = np.array([np.nan if r[3] is None else r[3] for r in rec], float)
        br = np.array([np.nan if r[4] is None else r[4] for r in rec], float)
        d = self.estimate(t - t[0], hold, (bl + br) / 2, (br - bl) / 2, A, k, sign)
        if d is None:
            return None
        hist = self.store.setdefault("delay_hist", [])
        hist.append(d)
        del hist[:-25]
        if len(hist) < 6:
            return None
        new = round(float(np.median(hist)), 3)
        old = self.store.get("machine_delay")
        if old is None or abs(new - old) >= 0.008:
            self.store["machine_delay"] = new
            if self.log:
                self.log.info("measured this computer's click delay: %.3f s (from the last %d reels%s)",
                              new, len(hist), "" if old is None else f", was {old:.3f}")
            return new
        return None


# ------------------------------------------------------------------ fish difficulty
_PS = re.compile(r"([+\-−]?)\s*(\d{1,3})\s*%\s*progress", re.I)


def parse_progress_speed(lines):
    """'+15% Progress Speed' -> 15, '-35% Progress Speed' -> -35. Lines like
    '-60% True Progress Speed' are skipped. None if not read; (value, sure-of-sign)."""
    for s in lines or []:
        if "true" in s.lower():
            continue
        m = _PS.search(s)
        if m:
            sign = m.group(1)
            v = int(m.group(2))
            if v > 300:
                continue
            if sign in ("-", "−"):
                return -v, True
            return v, sign == "+"
    return None


class Difficulty:
    """Reads the reel's 'Progress Speed' line a few times (off the reel loop) and says whether
    this fish is easy: any '+' value ('+5%', '+15%', '+80%' ...)."""

    def __init__(self, reader, store):
        self.reader = reader                # rgb -> list of text lines
        self.store = store
        self.reads = []
        self.value = None
        self.sure = False
        self._busy = False

    def reset(self):
        self.reads, self.value, self.sure, self._busy = [], None, False, False

    def feed(self, strip):
        """Give it a reel strip now and then (it only works on one at a time, in a thread)."""
        if self._busy or len(self.reads) >= 3:
            return
        self._busy = True
        img = strip.copy()

        def work():
            try:
                r = parse_progress_speed(self.reader(img))
                if r is not None:
                    self.reads.append(r)
                    self._settle()
            except Exception:
                pass
            finally:
                self._busy = False
        threading.Thread(target=work, daemon=True).start()

    def _settle(self):
        sure = [v for v, ok in self.reads if ok]
        if sure:
            self.value = max(set(sure), key=sure.count)
            self.sure = True
        elif len(self.reads) >= 2:
            vals = [v for v, _ in self.reads]
            self.value = max(set(vals), key=vals.count)
            self.sure = False                # sign not seen: could be a '-' the reader dropped

    def easy(self, rod=None):
        """Easy fish = its Progress Speed has a clear '+' (any amount). True / False, or None
        while unknown. A number read without its sign is not trusted to be easy."""
        if self.value is None:
            return None
        if self.value < 0:
            return False
        return bool(self.sure and self.value > 0)

    def remember(self, rod):
        if self.value is None:
            return
        hist = self.store.setdefault("progress_speed", {}).setdefault(rod or "?", [])
        hist.append(self.value)
        del hist[:-60]


# ------------------------------------------------------------------ settings tuner
# planner settings it may try, the step it tries, and the allowed range
KNOBS = {
    "delay":       (0.01, 0.05, 0.25),
    "fish_look":   (0.05, 0.08, 0.6),
    "margin":      (0.08, 0.3, 0.85),
    "edge_pow":    (0.5, 1.0, 4.0),
    "edge_k":      (8.0, 4.0, 80.0),
    "fish_tc":     (0.02, 0.01, 0.15),
    "center_bias": (0.08, 0.0, 0.4),
}
BLOCK = 1.0          # seconds per A/B block inside one reel
SETTLE = 0.25        # ignore this long after each switch (the old settings' moves still landing)
N_REELS = 14         # easy reels per trial before deciding
MIN_GAIN = 0.03      # keep a change only if the fish sat >= 3% nearer the centre ...
T_NEED = 2.0         # ... clearly (paired t >= 2 over the reels) and not out of the bar more often


def reel_score(rec, t_from=0.5):
    """Mean distance of the fish from the bar centre (in half-bar widths, capped at 2) and the
    seconds it spent outside the bar. rec: list of (t, hold, fish, bar_l, bar_r)."""
    if len(rec) < 30:
        return None, None
    t0 = rec[0][0]
    errs, out = [], 0.0
    for i in range(1, len(rec)):
        t, _, f, l, r = rec[i]
        if t - t0 < t_from or f is None or l is None or r is None:
            continue
        h = max((r - l) / 2, 1e-3)
        e = abs(f - (l + r) / 2) / h
        errs.append(min(e, 2.0))
        if e > 1.0:
            out += t - rec[i - 1][0]
    if len(errs) < 20:
        return None, None
    return float(np.mean(errs)), out


class Tuner:
    """Careful experiments on one rod's planner settings, on EASY fish only.

    Inside an easy reel the current settings and ONE changed setting take turns every BLOCK
    seconds (random which goes first), so both are judged on the same fish. If the fish gets
    near the bar's edge while the changed setting is in charge, the rest of that reel goes back
    to the current settings. After N_REELS easy reels: keep the change only if the fish stayed
    clearly nearer the centre with it and didn't leave the bar more. Everything is kept in
    store['tune'][rod], so it carries on across sessions."""

    def __init__(self, store, rod, base, log=None, rng=None):
        self.log = log
        self.rng = rng or np.random.default_rng()
        self.rod = rod or "?"
        self.base = dict(base)
        s = store.setdefault("tune", {}).setdefault(self.rod, {})
        s.setdefault("best", {})
        s.setdefault("trial", None)         # {"knob", "value", "diffs": [], "outs": [close calls trial, current]}
        s.setdefault("tried", 0)
        s.setdefault("kept", 0)
        s.setdefault("dirs", {})
        s.setdefault("log", [])
        self.s = s
        self.active = False
        self.aborted = False
        self.t0 = None
        self.first_trial = False
        self.acc = None

    def hint(self, knob, offset):
        """Where a knob probably should go, as an offset from now (e.g. toward the measured
        click delay): it is tried that way first, in bigger steps when it is far off."""
        if knob in KNOBS and offset:
            self.s["dirs"][knob] = 1 if offset > 0 else -1
            self.s.setdefault("far", {})[knob] = abs(float(offset))

    def settings(self, trial=False):
        out = dict(self.base)
        out.update(self.s["best"])
        if trial and self.s["trial"]:
            out[self.s["trial"]["knob"]] = self.s["trial"]["value"]
        return out

    def _new_trial(self):
        knob = list(KNOBS)[self.s["tried"] % len(KNOBS)]
        step, lo, hi = KNOBS[knob]
        cur = self.settings()[knob]
        far = self.s.get("far", {}).get(knob, 0.0)
        step = max(step, min(far / 2, 4 * step))   # far off: halve the gap per try
        d = self.s["dirs"].get(knob, 1)
        val = float(np.clip(cur + d * step, lo, hi))
        if abs(val - cur) < 1e-9:
            d = -d
            val = float(np.clip(cur + d * step, lo, hi))
        self.s["dirs"][knob] = d
        self.s["trial"] = {"knob": knob, "value": round(val, 4), "diffs": [], "outs": [0.0, 0.0]}

    # -- one reel
    def start(self, easy, t):
        """Call when the fish's difficulty is known. Returns the settings to use now."""
        self.active = bool(easy)
        self.aborted = False
        self.t0 = t
        self.acc = {True: [0.0, 0], False: [0.0, 0]}      # trial? -> [err sum, looks]
        self.stopped = False
        self.danger = None                   # whose turn it was at the first close call
        self._last_t = t
        if not self.active:
            return self.settings()
        if self.s["trial"] is None:
            self._new_trial()
        self.first_trial = bool(self.rng.random() < 0.5)
        return self.settings(self._is_trial(t))

    def _is_trial(self, t):
        if not self.active or self.aborted:
            return False
        blk = int((t - self.t0) / BLOCK)
        return (blk % 2 == 0) == self.first_trial

    def look(self, t, fish, bar_l, bar_r):
        """Every look during the reel. Returns the settings to switch to, or None to keep."""
        if not self.active or fish is None or bar_l is None or bar_r is None:
            self._last_t = t
            return None
        was = self._is_trial(self._last_t)
        h = max((bar_r - bar_l) / 2, 1e-3)
        e = abs(fish - (bar_l + bar_r) / 2) / h
        into = (t - self.t0) % BLOCK
        if not self.stopped and into >= SETTLE:
            a = self.acc[was]
            a[0] += min(e, 2.0)
            a[1] += 1
        if not self.stopped and e > 0.92:
            # first close call: stop scoring BOTH sides here (fair: neither gets to skip its
            # hard moments), note whose turn it was, and finish the reel on the safe settings
            self.stopped = True
            self.danger = was
            if was:
                self.aborted = True
                self._last_t = t
                return self.settings()
        self._last_t = t
        now = self._is_trial(t)
        return self.settings(now) if now != was else None

    def finish(self):
        """After the reel. Returns a log line when the trial was decided."""
        if not self.active or self.s["trial"] is None:
            return None
        self.active = False
        (es, en), (bs, bn) = self.acc[True], self.acc[False]
        tr = self.s["trial"]
        if self.danger is not None:
            tr["outs"][0 if self.danger else 1] += 1        # close calls: [trial, current]
        if en < 30 or bn < 30:
            return None                      # too short / stopped too early to compare
        tr["diffs"].append(round(es / en - bs / bn, 4))
        tr.setdefault("base_err", []).append(round(bs / bn, 4))
        if len(tr["diffs"]) < N_REELS:
            return None
        return self._decide()

    def _decide(self):
        tr = self.s["trial"]
        D = np.array(tr["diffs"])
        base = float(np.mean(tr["base_err"]))
        m = float(D.mean())
        tstat = -m / (D.std(ddof=1) / np.sqrt(len(D)) + 1e-9)
        keep = (-m >= MIN_GAIN * base and tstat >= T_NEED and tr["outs"][0] <= tr["outs"][1])
        knob, val = tr["knob"], tr["value"]
        old = self.settings()[knob]
        self.s["tried"] += 1
        self.s["trial"] = None
        self.s["log"].append([knob, old, val, round(m, 4), round(tstat, 2), bool(keep)])
        del self.s["log"][:-200]
        self.s.get("far", {}).pop(knob, None)
        if keep:
            self.s["best"][knob] = val
            self.s["kept"] += 1
            return (f"self-tune ({self.rod}): KEPT {knob} {old:g} -> {val:g}: fish "
                    f"{-m / base:.0%} nearer the bar centre over {len(D)} easy reels")
        self.s["dirs"][knob] = -self.s["dirs"].get(knob, 1)
        return (f"self-tune ({self.rod}): tried {knob} {old:g} -> {val:g}, not clearly better "
                f"({-m / base:+.0%}), staying at {old:g}")
