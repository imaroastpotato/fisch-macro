"""Picks the best reel reader for each rod by itself.

While a reel runs, a few times a second the same picture is also read with ONE of the other
readers (taking turns, ~2 ms, so the reel isn't slowed). The game's own progress bar is the
referee: it rises only while the real fish is inside the bar. After each reel every reader
gets a score for how often its reading agreed with the referee; per rod, these add up in
learned.json. When another reader clearly beats the one in use over many reels, the macro
switches to it (and it keeps checking, so it can switch back).

Works the same at any screen speed: sampling is by time, not by frames.
"""
import time

import reel_green

STYLES = ("auto", "green", "bright", "castbound", "darkheart")
SAMPLE_EVERY = 0.1        # seconds between samples (one reader per sample, taking turns)
MIN_N = 80                # samples a reader needs before it can win
MARGIN = 0.04             # must beat the reader in use by this much (0.04 = 4 points)
UNREAD = 0.6              # a missed look is worth this much (the macro keeps its last input,
                          # which is usually still fine); a WRONG reading is worth nothing
CAP = 800                 # old results fade: scores are scaled down past this many samples
MIN_REELS = 6             # and only after this many audited reels for the rod


def _in_bar(r, margin=0.01):
    if r is None or r.fish is None or r.bar_l is None:
        return None
    return bool(r.bar_l - margin <= r.fish <= r.bar_r + margin)


class ReaderAudit:
    def __init__(self, learned, log=None):
        self.learned = learned
        self.log = log
        self.samples = []
        self.turn = 0
        self.next_t = 0.0
        self.rod = None
        self.on = False

    # -------------------------------------------------------------- per rod state
    def _rod_state(self, rod):
        a = self.learned.setdefault("reader_audit", {})
        st = a.setdefault(rod, {})
        st.setdefault("scores", {})
        st.setdefault("reels", 0)
        return st

    def style_for(self, rod, default):
        """The reader this rod should use: the audited winner, if there is one."""
        st = self.learned.get("reader_audit", {}).get(rod or "", {})
        s = st.get("style")
        return s if s in STYLES else default

    # -------------------------------------------------------------- during a reel
    def start(self, rod, enabled=True):
        self.samples, self.rod = [], rod
        self.on = bool(enabled and rod and reel_green.STYLE in STYLES)
        self.next_t = 0.0

    def sample(self, now, band, cfg, expect_w):
        """Call with the band the live reading just used. Cheap: does nothing most frames."""
        if not self.on or now < self.next_t or band is None:
            return
        self.next_t = now + SAMPLE_EVERY
        cur = reel_green.STYLE
        others = [s for s in STYLES if s != cur]
        style = others[self.turn % len(others)]
        self.turn += 1
        try:
            mine = reel_green._read_band_styled(band, cfg, expect_w)   # the reader in use (raw)
            reel_green.STYLE = style
            alt = reel_green._read_band_styled(band, cfg, expect_w)
        except Exception:
            return
        finally:
            reel_green.STYLE = cur
        self.samples.append((now, cur, _in_bar(mine), style, _in_bar(alt)))

    # -------------------------------------------------------------- after a reel
    def finish(self, prog_hist):
        """Score this reel's samples against the progress bar. Returns the reader to switch
        to (or None)."""
        if not self.on or len(self.samples) < 5 or len(prog_hist) < 10:
            self.on = False
            return None
        self.on = False
        pt = [t for t, _ in prog_hist]
        pp = [p for _, p in prog_hist]

        def prog_at(t):
            # progress at time t (nearest reading before/after, linear)
            import bisect
            i = bisect.bisect_left(pt, t)
            if i <= 0:
                return pp[0]
            if i >= len(pt):
                return pp[-1]
            t0, t1 = pt[i - 1], pt[i]
            f = 0 if t1 == t0 else (t - t0) / (t1 - t0)
            return pp[i - 1] + f * (pp[i] - pp[i - 1])

        st = self._rod_state(self.rod)
        sc = st["scores"]
        used = 0
        for t, cur, mine, style, alt in self.samples:
            if t - 0.2 < pt[0] or t + 0.2 > pt[-1]:
                continue
            dp = prog_at(t + 0.2) - prog_at(t - 0.2)
            if abs(dp) < 0.004:
                continue                        # progress flat / unclear: no verdict
            truth = dp > 0
            for s, v in ((cur, mine), (style, alt)):
                c = sc.setdefault(s, [0.0, 0.0, 0.0])      # [right, read, judged]
                if len(c) == 2:
                    c[:] = [0.0, 0.0, 0.0]
                c[2] += 1
                if v is not None:
                    c[1] += 1
                    c[0] += v == truth
            used += 1
        if used == 0:
            return None
        st["reels"] += 1
        for c in sc.values():                   # fade old results (rods' looks change by place)
            if c[-1] > CAP:
                k = CAP / c[-1]
                c[:] = [x * k for x in c]
        return self._decide(st, reel_green.STYLE)

    def _decide(self, st, cur):
        sc = {s: c for s, c in st["scores"].items() if len(c) == 3 and c[2] >= MIN_N}
        if st["reels"] < MIN_REELS or cur not in sc:
            return None
        # value: right readings + UNREAD for every missed look; and how often a reading is right
        acc = {s: (c[0] + UNREAD * (c[2] - c[1])) / c[2] for s, c in sc.items()}
        right = {s: c[0] / max(c[1], 1) for s, c in sc.items()}
        best = max(acc, key=acc.get)
        if (best != cur and acc[best] >= acc[cur] + MARGIN
                and right[best] >= right[cur] - 0.01):   # never trade for more WRONG readings
            if self.log:
                self.log.info("reader check: the '%s' reader fits %s better than '%s' "
                              "(%.0f%% vs %.0f%% agreement with the progress bar) - switching",
                              best, self.rod, cur, acc[best] * 100, acc[cur] * 100)
            st["style"] = best
            st["switched"] = time.strftime("%Y-%m-%d %H:%M")
            return best
        return None

    def report(self, rod):
        st = self.learned.get("reader_audit", {}).get(rod or "", {})
        return {s: {"reads": round(c[1] / c[2], 3), "right": round(c[0] / max(c[1], 1), 3), "n": int(c[2])}
                for s, c in st.get("scores", {}).items() if len(c) == 3 and c[2]}
