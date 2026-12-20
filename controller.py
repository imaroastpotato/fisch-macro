"""Self-learning reel controller.

Every frame it
  1. learns how the catch bar responds to your input (acceleration while holding,
     while released, and drag) with recursive least squares, so it re-tunes itself
     within ~1 second for any rod, bar size or game update,
  2. tracks the fish's position and velocity,
  3. simulates the next ~0.35 s for a set of hold/release plans and picks the plan that
     keeps the fish inside the bar best (model-predictive control).
What it learns is saved between fish and between runs (learned.json).
"""
import math
from collections import deque

import numpy as np

_FREEZE_SKIP = __import__("os").environ.get("FM_FREEZE_SKIP", "0") == "1"   # tested 2026-12-20 in game_sim: no gain

DT = 1 / 60
PLAN_STEPS = (0, 1, 2, 4, 7, 11, 16, 22)



def _recent(h, span, ti):
    """Entries of the last `span` seconds (time at index ti), newest first; walks back only
    as far as needed, so a long history costs nothing at high look rates."""
    out = []
    if not h:
        return out
    end = h[-1][ti] - span
    for x in reversed(h):
        if x[ti] < end:
            break
        out.append(x)
    return out

class RLS:
    """Recursive least squares with a forgetting factor (fast online model fitting)."""

    def __init__(self, theta, lam=0.97, p0=5.0):
        self.theta = np.array(theta, float)
        self.P = np.eye(len(theta)) * p0
        self.lam = lam

    def update(self, x, y):
        x = np.asarray(x, float)
        Px = self.P @ x
        g = Px / (self.lam + x @ Px)
        self.theta += g * (y - x @ self.theta)
        self.P = (self.P - np.outer(g, Px)) / self.lam
        tr = np.trace(self.P)
        if tr > 1e3:
            self.P *= 1e3 / tr


DELAYS = (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4)


class ReelController:
    def __init__(self, learned, cfg):
        self.cfg = cfg
        prior = [learned.get("acc_hold", 2.5), learned.get("acc_release", -2.5),
                 learned.get("drag", 1.5)]
        # one physics model per possible input delay; the best predictor wins
        self.models = [RLS(prior, lam=cfg["learn_forget"]) for _ in DELAYS]
        self.errs = [0.0] * len(DELAYS)
        start = learned.get("delay", cfg.get("latency", 0.05))
        self.best = int(np.argmin([abs(d - start) for d in DELAYS]))
        self.cmds = deque(maxlen=400)       # (time, hold) every command we sent
        self.reset()

    @property
    def model(self):
        return self.models[self.best]

    @property
    def delay(self):
        return DELAYS[self.best]

    def _hold_at(self, t):
        h = False
        for tc, hc in reversed(self.cmds):
            if tc <= t:
                return hc
        return h

    # ------------------------------------------------------------------ state
    def reset(self):
        # start each fish ready to re-learn quickly; throw away implausible estimates
        for m in self.models:
            ah, ar, k = m.theta
            if not (0.3 < ah < 40 and -40 < ar < -0.3 and 0 <= k < 12):
                m.theta = np.array([2.5, -2.5, 1.5])
            m.P = np.eye(3) * 5.0
        self.updates = 0
        self.prev_t = self.prev_b = self.prev_f = None
        self.v = 0.0
        self.prev_v = None
        self.vf = 0.0
        self.hold = False
        self.track_l = self.track_r = None
        self.history = deque(maxlen=2400)   # ~1.5 s even at 1000+ looks/s
        self.frames = 0
        self.pinned_l = self.pinned_r = False

    @property
    def params(self):
        ah, ar, k = self.model.theta
        return max(ah, 0.3), min(ar, -0.3), min(max(k, 0.0), 12.0)

    def learned(self):
        ah, ar, k = self.params
        return {"acc_hold": round(float(ah), 3), "acc_release": round(float(ar), 3),
                "drag": round(float(k), 3), "delay": self.delay}

    def unresponsive(self):
        """True if the bar has sat at the LEFT end (where it rests with no input) for ~1.5 s
        while we kept holding the mouse -> our input isn't reaching the game."""
        hist = _recent(self.history, 0.9, 3)
        if len(hist) < 20 or hist[0][3] - hist[-1][3] < 0.85:     # ~0.9 s, any look rate (newest first)
            return False
        holds = sum(h for h, _, _, _ in hist)
        bs = [b for _, b, _, _ in hist]
        at_left = all(bl - self.track_l < 0.01 for _, _, bl, _ in hist)
        return holds >= 0.8 * len(hist) and max(bs) - min(bs) < 0.004 and at_left

    # ------------------------------------------------------------------ main
    def update(self, t, fish, bar_l, bar_r):
        """Feed one observation, get back whether to hold the mouse."""
        b, half = (bar_l + bar_r) / 2, (bar_r - bar_l) / 2
        self.track_l = bar_l if self.track_l is None else min(self.track_l, bar_l)
        self.track_r = bar_r if self.track_r is None else max(self.track_r, bar_r)

        if self.prev_t is not None:
            dt = t - self.prev_t
            if 0.004 < dt < 0.2:
                v_raw = (b - self.prev_b) / dt
                self.v = 0.5 * self.v + 0.5 * v_raw
                vf_raw = (fish - self.prev_f) / dt
                self.vf = 0.6 * self.vf + 0.4 * vf_raw
                self.history.append((self.hold, b, bar_l, t))
                # the bar is pinned against an end of the track: physics model doesn't apply
                stalled = abs(v_raw) < 0.003 and (bar_l - self.track_l < 0.004 or
                                                  self.track_r - bar_r < 0.004)
                if self.prev_v is not None and not stalled:
                    a = float(np.clip((self.v - self.prev_v) / dt, -60, 60))
                    mid = (t + self.prev_t) / 2
                    for i, d in enumerate(DELAYS):
                        h = 1.0 if self._hold_at(mid - d) else 0.0
                        x = [h, 1.0 - h, -self.prev_v]
                        m = self.models[i]
                        err = a - float(np.dot(x, m.theta))
                        self.errs[i] = 0.97 * self.errs[i] + 0.03 * err * err
                        m.update(x, a)
                    self.updates += 1
                    if self.updates > 25:
                        self.best = int(np.argmin(self.errs))
                if stalled and self.hold and self.track_r - bar_r < 0.004:
                    self.pinned_r = True
                if stalled and not self.hold and bar_l - self.track_l < 0.004:
                    self.pinned_l = True
                self.prev_v = self.v
        self.prev_t, self.prev_b, self.prev_f = t, b, fish
        self.frames += 1

        self.hold = self._plan(b, half, fish)
        self.cmds.append((t, self.hold))
        return self.hold

    def _plan(self, b, half, fish):
        """Model-predictive control over a rich set of input patterns (holds, releases,
        switches and fast tapping at different duty cycles), simulated all at once."""
        ah, ar, k = self.params
        lo = self.track_l + half if self.pinned_l else 0.0
        hi = self.track_r - half if self.pinned_r else 1.0
        horizon = max(int(self.cfg["horizon"] / DT), 4)
        lat = max(int(round(self.delay / DT)), 0)
        plans = self._plan_set(horizon)
        n = plans.shape[0]
        # commands already sent but not yet felt by the bar (the input delay)
        now = self.prev_t if self.prev_t is not None else 0.0
        flight = np.array([self._hold_at(now - self.delay + (i + 0.5) * DT) for i in range(lat)],
                          dtype=bool)
        seq = np.concatenate([np.tile(flight, (n, 1)), plans], axis=1)
        bb = np.full(n, b)
        vv = np.full(n, self.v)
        decay = self.cfg["fish_vel_decay"]
        margin = half * 0.8
        cost = np.zeros(n)
        steps = seq.shape[1]
        for i in range(steps):
            vv = vv + (np.where(seq[:, i], ah, ar) - k * vv) * DT
            bb = bb + vv * DT
            low, high = bb < lo, bb > hi
            bb = np.where(low, lo, np.where(high, hi, bb))
            vv = np.where(low | high, 0.0, vv)
            if i >= lat:
                tt = (i + 1) * DT
                fp = min(max(fish + self.vf * decay * (1 - math.exp(-tt / decay)), 0.0), 1.0)
                e = np.abs(fp - bb)
                cost += e * e + np.where(e > margin, 0.05, 0.0)
        # end calmly: penalise leftover speed (the bar coasts)
        cost += 0.15 * horizon * vv * vv
        first = plans[:, 0]
        cost *= np.where(first == self.hold, 0.995, 1.0)
        return bool(first[int(np.argmin(cost))])

    _plans_cache = {}

    @classmethod
    def _plan_set(cls, H):
        if H in cls._plans_cache:
            return cls._plans_cache[H]
        plans = []
        for first in (True, False):
            for nsw in (0, 1, 2, 3, 5, 8, 12, 18, 26, H):
                p = np.full(H, not first)
                p[:min(nsw, H)] = first
                plans.append(p)
        # fast tapping: hold a fraction `duty` of each short period
        for period in (2, 3, 4, 6, 8):
            for duty in (0.25, 0.34, 0.5, 0.66, 0.75):
                on = max(1, int(round(period * duty)))
                for phase in range(period):
                    p = np.array([((i + phase) % period) < on for i in range(H)])
                    plans.append(p)
        # push first, then tap to settle
        for first in (True, False):
            for nsw in (2, 4, 8, 12):
                for duty in (0.34, 0.5, 0.66):
                    p = np.array([((i % 3) < round(3 * duty)) for i in range(H)])
                    p[:nsw] = first
                    plans.append(p)
        arr = np.unique(np.array(plans, dtype=bool), axis=0)
        cls._plans_cache[H] = arr
        return arr


def simulate(controller_factory, seconds=30.0, seed=0, fps=40, latency=0.04,
             acc_hold=2.2, acc_release=-2.8, drag=1.2, bar_half=0.07, fish_speed=0.25, target_rate=1.5):
    """Offline test harness: fake Fisch reel physics, returns fraction of time fish is in the bar."""
    rng = np.random.default_rng(seed)
    track_l, track_r = 0.30, 0.70
    b, v = track_l + bar_half, 0.0
    f, f_target = 0.5, 0.5
    sim_dt = 1 / 240
    pending = []  # (apply_time, hold)
    hold = False
    ctrl = controller_factory()
    t, next_frame, inside, total = 0.0, 0.0, 0, 0
    while t < seconds:
        if rng.random() < sim_dt * target_rate:
            f_target = rng.uniform(track_l + 0.02, track_r - 0.02)
        f += np.clip(f_target - f, -fish_speed * sim_dt, fish_speed * sim_dt)
        while pending and pending[0][0] <= t:
            hold = pending.pop(0)[1]
        v += ((acc_hold if hold else acc_release) - drag * v) * sim_dt
        b += v * sim_dt
        if b < track_l + bar_half:
            b, v = track_l + bar_half, 0.0
        if b > track_r - bar_half:
            b, v = track_r - bar_half, 0.0
        if t >= next_frame:
            next_frame += 1 / fps
            noise = rng.normal(0, 0.0007)
            decision = ctrl(t, f, b - bar_half + noise, b + bar_half + noise)
            pending.append((t + latency, decision))
            total += 1
            inside += abs(f - b) < bar_half
        t += sim_dt
    return inside / max(total, 1)


class ProTapper:
    """Taps like a skilled player (short ~70 ms presses, rate sets the push), learned from
    a teach recording: brake the bar's drift, steer toward the fish. Better than a human
    because it uses where things WILL be when its click lands (input delay), not where
    they were, never tires, and saturates instantly on big fish dashes."""

    def __init__(self, learned, cfg):
        self.cfg = cfg
        self.delay = learned.get("delay", 0.25)
        self.duty = 0.5
        self.reset()

    def reset(self):
        self.prev_t = self.prev_b = self.prev_f = None
        self.vb = self.vf = 0.0
        self.hold = False
        self.acc = 0.0
        self.t_press = self.t_release = -1.0
        self.history = deque(maxlen=2400)   # ~1.5 s even at 1000+ looks/s
        self.track_l = None
        self.mode = "spam"
        self.rest_f, self.rest_t = None, None      # where/since when the fish sits still
        self.move_t = None
        self.darts = 0

    def learned(self):
        return {"delay": self.delay}

    def unresponsive(self):
        """Holding/tapping a lot for ~1.2 s but the bar hasn't budged -> our clicks aren't
        reaching the game (e.g. the mouse is over something clickable)."""
        h = self.history
        if len(h) < 20 or h[-1][0] - h[0][0] < 1.2:
            return False
        recent = _recent(h, 1.2, 0)
        held = sum(x[1] for x in recent) / len(recent)
        bs = [x[2] for x in recent]
        resting_left = recent[0][3] - 2 * (recent[0][3] - recent[0][2]) < 0.03   # bar_l ~ 0
        return held >= 0.6 and max(bs) - min(bs) < 0.015 and resting_left

    def update(self, t, fish, bar_l, bar_r):
        c = self.cfg
        b, half = (bar_l + bar_r) / 2, (bar_r - bar_l) / 2
        if self.prev_t is not None:
            dt = t - self.prev_t
            if 0.004 < dt < 0.2:
                a = min(dt / c["pro_smooth"], 1.0)
                self.vb += a * ((b - self.prev_b) / dt - self.vb)
                if abs(fish - self.prev_f) > c.get("pro_teleport", 9):
                    self.vf = 0.0      # fish blinked to a new spot: go there, don't extrapolate
                else:
                    self.vf += a * ((fish - self.prev_f) / dt - self.vf)
                # sigma-delta: track the wanted duty cycle with real taps
                self.acc += (self.duty - (1.0 if self.hold else 0.0)) * dt
        else:
            dt = 0.0
        self.prev_t, self.prev_b, self.prev_f = t, b, fish
        # dart trigger: a fish that sat still and suddenly jumps is about to dash (most do it
        # ~2.5 s in). Go all-in that way on the FIRST frame instead of waiting for the
        # smoothed speed to build up - the bar needs every millisecond.
        dart = c.get("pro_dart", 0.0)
        if dart:
            if self.rest_f is None:
                self.rest_f, self.rest_t = fish, t
            elif abs(fish - self.rest_f) <= 0.004:
                self.move_t = None                       # still resting
            elif t - self.rest_t < 0.3:
                self.rest_f, self.rest_t = fish, t       # wasn't resting long: start over
            elif self.move_t is not None and t - self.move_t > 0.12:
                self.rest_f, self.rest_t = fish, t       # slow drift, not a dash
                self.move_t = None
            elif abs(fish - self.rest_f) < dart:
                if self.move_t is None:
                    self.move_t = t                      # starting to move: watch next frame
            else:
                step = fish - self.rest_f
                self.mode = "hold" if step > 0 else "release"
                if dt > 0 and abs(step) <= c.get("pro_teleport", 9):
                    self.vf = max(min(step / dt, 1.5), -1.5)   # trust the jump, not the average
                self.darts += 1
                self.rest_f, self.rest_t, self.move_t = fish, t, None
        d = self.delay
        e = (fish + self.vf * d) - (b + self.vb * d)          # error when our click lands
        # where the bar will coast to (it slides after you let go) vs where the fish will be
        coast = self.vb * (d + c["pro_coast"])
        rel = ((fish + self.vf * d) - (b + coast)) / max(half, 1e-3)   # -1/+1 = bar edges
        # three zones like a player: hold / let go / spam, with hysteresis
        if self.mode == "hold" and rel < c["pro_exit"]:
            self.mode = "spam"
        elif self.mode == "release" and rel > -c["pro_exit"]:
            self.mode = "spam"
        if self.mode == "spam":
            if rel > c["pro_zone"]:
                self.mode = "hold"
            elif rel < -c["pro_zone"]:
                self.mode = "release"
        if self.mode == "hold":
            self.duty = 1.0
        elif self.mode == "release":
            self.duty = 0.0
        else:                                                    # near: keep tapping fast
            lo = c["pro_min_duty"]
            self.duty = min(max(0.5 + c["pro_kp"] * e - c["pro_kv"] * self.vb, lo), 1 - lo)
        # tap like a player: every press is a short fixed tap; the push is set by how
        # soon the next tap comes (gap = tap * (1 - duty) / duty)
        tap = c["pro_tap"]
        if self.duty >= 0.95:
            want = True                                     # fish far right: hold
        elif self.duty <= 0.05:
            want = False                                    # fish far left: let go
        elif self.hold:
            want = t - self.t_press < tap
        else:
            gap = tap * (1 - self.duty) / max(self.duty, 0.05)
            gap = min(max(gap, c["pro_gap"]), 0.6)
            want = t - self.t_release >= gap
        if want and not self.hold:
            self.t_press = t
        if not want and self.hold:
            self.t_release = t
        self.hold = want
        self.history.append((t, want, b, bar_r))
        return want


class PredictiveReel:
    """Plans ahead with the measured bar physics (holding pushes the bar toward +vh,
    letting go toward vr, with a lag tau; the game applies clicks `delay` late).
    Each look: roll the bar forward through clicks already sent, then try ~100 hold/let-go
    plans for the next second and keep the one that stays closest to the fish."""

    def __init__(self, learned, cfg):
        self.cfg = cfg
        self.reset()

    def reset(self):
        self.prev_t = self.prev_b = self.prev_f = None
        self.vb = self.vf = 0.0
        self.sent = deque()           # (time, hold) inputs, for replaying the delay window
        self.hold = False
        self.history = deque(maxlen=2400)   # ~1.5 s even at 1000+ looks/s
        self.mode = "mpc"
        self.darts = 0

    def learned(self):
        return {"delay": self.cfg["mpc_delay"]}

    def unresponsive(self):
        h = self.history
        if len(h) < 20 or h[-1][0] - h[0][0] < 1.2:
            return False
        recent = _recent(h, 1.2, 0)
        held = sum(x[1] for x in recent) / len(recent)
        bs = [x[2] for x in recent]
        resting_left = recent[0][3] - 2 * (recent[0][3] - recent[0][2]) < 0.03
        return held >= 0.6 and max(bs) - min(bs) < 0.015 and resting_left

    def update(self, t, fish, bar_l, bar_r):
        c = self.cfg
        b, half = (bar_l + bar_r) / 2, (bar_r - bar_l) / 2
        vh, vr, tau, d = c["mpc_vh"], c["mpc_vr"], c["mpc_tau"], c["mpc_delay"]
        if self.prev_t is not None:
            dt = t - self.prev_t
            if 0.004 < dt < 0.2:
                a = min(dt / c["pro_smooth"], 1.0)
                # bar speed: blend the measured change with what the physics says
                model_v = self.vb + ((vh if self._held_at(t - d) else vr) - self.vb) * dt / tau
                meas_v = (b - self.prev_b) / dt
                self.vb = model_v + a * (meas_v - model_v)
                if abs(fish - self.prev_f) > c.get("pro_teleport", 9):
                    self.vf = 0.0
                else:
                    self.vf += a * ((fish - self.prev_f) / dt - self.vf)
        self.prev_t, self.prev_b, self.prev_f = t, b, fish
        while self.sent and self.sent[0][0] < t - d - 0.1:
            self.sent.popleft()

        # 1) roll the bar forward through the delay window using the clicks already sent
        step = 0.01
        pb, pv = b, self.vb
        tt = t - d
        while tt < t:
            tgt = vh if self._held_at(tt) else vr
            pv += (tgt - pv) * step / tau
            pb += pv * step
            pb = min(max(pb, half), 1 - half)
            tt += step
        # 2) candidate plans from the moment our new click lands: action a for s seconds,
        #    then the opposite. Score by distance to the predicted fish.
        H, dt2 = c["mpc_horizon"], 0.02
        n = int(H / dt2)
        s_grid = np.arange(0, n + 1)
        best, best_cost = None, None
        fish_v = max(min(self.vf, 1.2), -1.2)
        k = np.arange(1, n + 1) * dt2
        f_pred = np.clip(fish + fish_v * np.minimum(k + d, c["mpc_fish_look"]), 0, 1)
        w = np.exp(-k / c["mpc_focus"])                       # near future matters most
        for first in (True, False):
            tgt = np.where(np.arange(n)[None, :] < s_grid[:, None],
                           vh if first else vr, vr if first else vh)
            v = np.empty((len(s_grid), n)); x = np.empty((len(s_grid), n))
            cv = np.full(len(s_grid), pv); cx = np.full(len(s_grid), pb)
            for i in range(n):
                cv = cv + (tgt[:, i] - cv) * dt2 / tau
                cx = np.clip(cx + cv * dt2, half, 1 - half)
                v[:, i] = cv; x[:, i] = cx
            err = np.abs(x - f_pred[None, :]) / max(half, 1e-3)
            cost = (w * (err ** 2 + c["mpc_out"] * (err > c["mpc_margin"]))).sum(1)
            i = int(np.argmin(cost))
            if best_cost is None or cost[i] < best_cost:
                best_cost, best = cost[i], (first if s_grid[i] > 0 else not first)
        want = bool(best)
        self.hold = want
        self.sent.append((t, want))
        self.history.append((t, want, b, bar_r))
        return want

    def _held_at(self, when):
        h = False
        for ts, v in self.sent:
            if ts <= when:
                h = v
            else:
                break
        return h


class OathMPC:
    """Physics-model planner, fitted to Ruinous Oath reels (works for any rod: the
    physics re-fit itself online).

    Measured bar physics:  dv/dt = +A (holding) / -A (released) - k*v,  clicks land
    `delay` s late (A ~1.2 track/s^2, k ~0.6/s, delay ~0.135 s).
      1. OBSERVER: keeps its own estimate of bar position + speed, driven by the clicks it
         already sent and corrected by each new look - far less noisy than differencing
         frames, and it knows where the bar is heading even before the screen shows it.
      2. LOOK-AHEAD: rolls the bar forward through the clicks still "in flight" (the delay)
         to where it will be when the next click lands.
      3. PLAN: tries ~150 hold/let-go plans (push, brake, then hover) over the next 0.8 s
         against the predicted fish path and picks the one that keeps the fish deepest
         inside the bar - so it brakes early instead of overshooting.
    All of it is vectorised numpy: well under a millisecond per decision."""

    STEP = 0.02

    def __init__(self, learned, cfg):
        self.cfg = cfg
        self.A = float(cfg.get("oath_acc", 1.2))
        self.k = float(cfg.get("oath_drag", 0.6))
        self.delay = float(cfg.get("oath_delay", 0.135))
        self.H = float(cfg.get("oath_horizon", 0.8))
        self.fish_look = float(cfg.get("oath_fish_look", 0.25))
        self.margin = float(cfg.get("oath_margin", 0.6))
        # cost shape: calm while the fish sits near the bar's middle, steep near the edges
        self.edge_pow = float(cfg.get("oath_edge_pow", 2.0))
        self.edge_k = float(cfg.get("oath_edge_k", 20.0))
        # fish near a track edge tend to dart back toward the middle: lean the bar that way
        self.center_bias = float(cfg.get("oath_center_bias", 0.0))
        # bar model shape (fitted from real reels, sim/physics.json "brake_cap"): an extra push
        # while the button fights the bar's motion, and a top speed. 0 = the plain model.
        self.brake = float(cfg.get("oath_brake", 0.0))
        self.vmax = float(cfg.get("oath_vmax", 0.0))
        self.fish_tc = float(cfg.get("oath_fish_tc", 0.05))
        # optional: plan over possible fish darts (fishmodel.py); risk = weight of those futures
        self.risk = float(cfg.get("oath_risk", 1.0))
        self.scen = None
        if cfg.get("oath_fish_model"):
            import fishmodel
            self.scen = fishmodel.Scenarios(cfg["oath_fish_model"], k=int(cfg.get("oath_scen_k", 32)))
        self.sign = float(cfg.get("oath_sign", 1.0))    # -1 = holding pushes the bar LEFT
        # rod passives that change the bar's speed depending on the fish:
        # Precision Rod: x1.4 while the fish is off the bar, x0.6 while on it;
        # Wingkeeper: faster moving toward the fish, slower moving away
        self.mod_in = float(cfg.get("oath_mod_in", 1.0))
        self.mod_out = float(cfg.get("oath_mod_out", 1.0))
        self.mod_tow = float(cfg.get("oath_mod_toward", 1.0))
        self.mod_away = float(cfg.get("oath_mod_away", 1.0))
        self.mods = any(x != 1.0 for x in (self.mod_in, self.mod_out, self.mod_tow, self.mod_away))
        # Dreambreaker: controls flip after 40% progress (the macro passes progress in)
        self.invert_at = cfg.get("oath_invert_at")
        self.progress = None
        self._fish_obs = None
        # live physics learning (any rod): a bank of candidate bar models is scored on how
        # well each predicts the bar's real path; the planner switches to the best one
        self.adapt = bool(cfg.get("oath_adapt", True))
        Ag = np.array([0.5, 0.7, 0.9, 1.2, 1.5, 1.9, 2.4, 3.0, 3.8])
        kg = np.array([0.2, 0.6, 1.0, 1.6])
        sg = np.array([1.0, -1.0])
        G = np.array(np.meshgrid(Ag, kg, sg, indexing="ij")).reshape(3, -1)
        self.bankA, self.bankK, self.bankS = G
        self.bank_score = np.zeros(G.shape[1])
        self.bank_n = 0
        self.bank_t = 0.0
        self.bank_switches = []
        self._build_plans()
        self.reset()

    # ---------------------------------------------------------------- plans
    def _build_plans(self):
        n = int(round(self.H / self.STEP))
        self.n = n
        plans = []
        for first in (1.0, -1.0):
            for s1 in (1, 2, 3, 4, 6, 8, 11, 15, 20, 26, 33, n):
                for s2 in (0, 1, 2, 3, 5, 8, 12, 18):
                    if s1 >= n and s2:
                        continue
                    p = np.full(n, np.nan)              # nan = "hover" (feedback tail)
                    p[:s1] = first
                    p[s1:s1 + s2] = -first
                    plans.append(p)
        self.plans = np.array(plans)
        self.first = self.plans[:, 0] > 0
        self.w = np.exp(-np.arange(1, n + 1) * self.STEP / 0.5)
        self.w /= self.w.sum()

    def reset(self):
        self.sent = deque()                 # (time, hold)
        self.hold = False
        self.b = self.v = None
        self.t_est = None
        self.prev_t = self.prev_f = None
        self.vf = 0.0
        self.history = deque(maxlen=2400)   # ~1.5 s even at 1000+ looks/s
        self.half = None
        self.frame_dt = 0.02
        self.meas = deque()                 # (t, bar centre, half width) for physics learning
        self.sent_long = deque()            # (time, hold) for the last ~1 s
        self.bank_t = -1e9
        self._flip_votes = 0
        self._flipf, self._flip_t = 1.0, -1e9
        self.progress = None

    def learned(self):
        return {"delay": self.delay, "oath_acc": round(self.A, 3), "oath_drag": round(self.k, 3),
                "oath_sign": self.sign}

    def unresponsive(self):
        h = self.history
        if len(h) < 20 or h[-1][0] - h[0][0] < 1.2:
            return False
        recent = _recent(h, 1.2, 0)
        held = sum(x[1] for x in recent) / len(recent)
        bs = [x[2] for x in recent]
        resting_left = recent[0][3] - 2 * (recent[0][3] - recent[0][2]) < 0.03
        return held >= 0.6 and max(bs) - min(bs) < 0.015 and resting_left

    def _plan_costs(self, t, fish, b0, v0, half, lo, hi):
        """Cost of every candidate plan (lower = better), from where the bar will be when the
        click sent now lands."""

        # -- plan
        S, n, A, k = self.STEP, self.n, self.A, self.k
        P = self.plans
        m = P.shape[0]
        tau = (np.arange(1, n + 1) * S) + self.delay
        vf = max(min(self.vf, 1.5), -1.5)
        # fish swim like an exponential approach to a target: fast off the mark, slowing in
        # (measured: ~1/s start, settles in ~0.35 s) -> the target is about fish + v * Tf
        Tf = self.fish_look
        fpred = np.clip(fish + vf * Tf * (1.0 - np.exp(-tau / Tf)), 0.0, 1.0)
        if getattr(self, "future", None) is not None:       # testing only: perfect fish knowledge
            fpred = self.future(t + tau)
        b = np.full(m, b0)
        v = np.full(m, v0)
        cost = np.zeros(m)
        mgn = half * self.margin
        scen = getattr(self, "scen", None)
        if scen is not None:
            Bpath = np.empty((m, n))
        # the decision holds at least until the next look
        hold_steps = max(1, int(round(self.frame_dt / S)))
        for i in range(n):
            u = P[:, i]
            if i < hold_steps:
                u = P[:, 0]
            # hover tail: PD toward the predicted fish
            e_now = fpred[i] - b
            fb = np.clip(6.0 * e_now - 3.0 * (v - vf * (tau[i] < self.fish_look)), -1.0, 1.0)
            sg = self._sign()
            u = np.where(np.isnan(u), sg * fb, u)
            if self.mods:
                acc = sg * A * self._mult(u, b, fpred[i], half) * u - k * v
            else:
                acc = sg * A * u - k * v
            if self.brake:
                push = np.sign(sg * u)
                acc = acc + np.where(push != np.sign(v), push * self.brake, 0.0)
            v = v + acc * S
            if self.vmax:
                v = np.clip(v, -self.vmax, self.vmax)
            b = b + v * S
            low, high = b < lo, b > hi
            b = np.where(low, lo, np.where(high, hi, b))
            v = np.where(low, np.maximum(v, 0), np.where(high, np.minimum(v, 0), v))
            if scen is not None:
                Bpath[:, i] = b
            e = np.abs(fpred[i] - b)
            if self.center_bias:
                ec = np.abs(fpred[i] + self.center_bias * (0.5 - fpred[i]) - b)
                # inside the safe zone aim a bit centre-ward; outside it, only the fish counts
                e = np.where(e <= mgn, 0.5 * (e + ec), e)
            cost += self.w[i] * ((e / half) ** self.edge_pow
                                 + self.edge_k * (e > mgn) * ((e - mgn) / half + 0.2))
        if scen is not None:
            # the same cost averaged over possible darts: prefer bar positions that would
            # still hold the fish if it darted to where fish from here usually go
            F = scen.futures(fpred, tau)                                   # (k, n)
            E = np.abs(F[None, :, :] - Bpath[:, None, :])                 # (m, k, n)
            C = (E / half) ** self.edge_pow + self.edge_k * (E > mgn) * ((E - mgn) / half + 0.2)
            cs = (C * self.w[None, None, :]).sum(axis=2).mean(axis=1)
            r = self.risk
            cost = (1 - r) * cost + r * cs
        return cost

    def _held_at(self, when):
        h = False
        for ts, v in self.sent:
            if ts <= when:
                h = v
            else:
                break
        return h

    def _roll(self, b, v, t0, t1, lo, hi):
        """Advance the bar model from t0 to t1 with the clicks that land in between."""
        A, k, d = self.A, self.k, self.delay
        step = 0.005
        t = t0
        f = self._fish_obs
        while t < t1 - 1e-9:
            h = min(step, t1 - t)
            u = 1.0 if self._held_at(t + h / 2 - d) else -1.0
            m = self._mult(u, b, f, lo) if self.mods and f is not None else 1.0
            a = self._sign() * A * m * u - k * v
            if self.brake:
                push = 1.0 if self._sign() * u > 0 else -1.0
                if push != np.sign(v):
                    a += push * self.brake
            v += a * h
            if self.vmax:
                v = min(max(v, -self.vmax), self.vmax)
            b += v * h
            if b < lo:
                b, v = lo, max(v, 0.0)
            elif b > hi:
                b, v = hi, min(v, 0.0)
            t += h
        return b, v

    def _sign(self):
        if self.invert_at is not None and self.progress is not None and self.progress >= float(self.invert_at):
            return -self.sign
        return self.sign

    def _mult(self, u, b, f, half):
        """speed multiplier from rod passives (works on numbers or numpy arrays)"""
        inside = np.abs(f - b) <= half
        m = np.where(inside, self.mod_in, self.mod_out)
        toward = (self._sign() * u) * (f - b) > 0
        return m * np.where(toward, self.mod_tow, self.mod_away)

    def _learn(self, t):
        """Every 0.1 s: replay the last 0.4 s of real bar positions through every candidate
        model (same clicks, same delay) and score how well each one predicted it."""
        if not self.adapt or t - self.bank_t < 0.1:
            return
        flipf = self._sign() / self.sign          # 1, or -1 after a planned flip (Dreambreaker)
        if flipf != getattr(self, "_flipf", 1.0):
            self._flipf, self._flip_t = flipf, t
        if t - getattr(self, "_flip_t", -1e9) < 0.5:
            return                                  # window spans the flip: wait
        self.bank_t = t
        M = [m for m in self.meas if m[0] >= t - 0.45]
        if len(M) < 12 or M[-1][0] - M[0][0] < 0.35:
            return
        ts = np.array([m[0] for m in M]); bs = np.array([m[1] for m in M]); hs = np.array([m[2] for m in M])
        fs = np.array([m[3] for m in M])
        if np.ptp(hs) > 0.01:                 # bar width changing: skip
            return
        half = float(hs[-1])
        lo, hi = half + 0.004, 1 - half - 0.004
        if _FREEZE_SKIP and np.ptp(bs) < 0.004 and bs.min() > lo and bs.max() < hi:
            return              # bar held still by the game (start of every reel): nothing to learn
        # windows against a wall are kept: the models clamp at the walls too, and a bar that
        # stays pinned while the clicks say "move away" is the clearest sign of flipped controls
        n0 = 1
        sent = list(self.sent_long)
        dt = 0.01
        tgrid = np.arange(ts[0], ts[-1] + 1e-9, dt)
        st = np.array([x[0] for x in sent]) if sent else np.array([np.inf])
        sh = np.array([x[1] for x in sent], float) if sent else np.array([0.0])
        k_ = np.searchsorted(st, tgrid - self.delay, side="right") - 1
        U = np.where(k_ >= 0, np.where(sh[np.clip(k_, 0, None)] > 0, 1.0, -1.0), -1.0)
        idx = np.clip(np.searchsorted(tgrid, ts[n0:]), 0, len(tgrid) - 1)
        tau = (tgrid - tgrid[0])[:, None]
        Kb = np.maximum(self.bankK, 1e-6)[None, :]
        gain = (1 - np.exp(-Kb * tau)) / Kb        # how a starting speed v0 moves the bar
        F = np.interp(tgrid, ts, fs)
        def sim(v0):
            b = np.full(self.bankA.shape, bs[0]); v = v0.copy()
            pos = np.empty((len(tgrid), b.size))
            for i in range(len(tgrid)):
                pos[i] = b
                if self.mods:
                    inside = np.abs(F[i] - b) <= half
                    mm = np.where(inside, self.mod_in, self.mod_out)
                    tw = (flipf * self.bankS * U[i]) * (F[i] - b) > 0
                    mm = mm * np.where(tw, self.mod_tow, self.mod_away)
                    v = v + (flipf * self.bankS * self.bankA * mm * U[i] - self.bankK * v) * dt
                else:
                    v = v + (flipf * self.bankS * self.bankA * U[i] - self.bankK * v) * dt
                b = b + v * dt
                low, high = b < half, b > 1 - half
                b = np.where(low, half, np.where(high, 1 - half, b))
                v = np.where(low, np.maximum(v, 0), np.where(high, np.minimum(v, 0), v))
            return pos
        # best starting speed per model (least squares; the path is linear in it away from walls)
        base = sim(np.zeros(self.bankA.shape))
        g = gain[idx]
        r = bs[n0:, None] - base[idx]
        v0 = np.clip((g * r).sum(axis=0) / np.maximum((g * g).sum(axis=0), 1e-9), -3, 3)
        pos = sim(v0)
        err = ((pos[idx] - bs[n0:, None]) ** 2).mean(axis=0)
        self.bank_score = 0.96 * self.bank_score + err
        self.bank_n += 1
        # fast check for controls that flip mid-reel: the same model with the other sign
        # explaining the last ~0.4 s far better, three times running -> flip now
        cur = np.flatnonzero((np.abs(self.bankA - self.A) < 1e-6) & (np.abs(self.bankK - self.k) < 1e-6))
        if cur.size == 2:
            mine = cur[self.bankS[cur] == self.sign]
            other = cur[self.bankS[cur] != self.sign]
            if mine.size and other.size and err[mine[0]] > 0.0004 and err[other[0]] < 0.25 * err[mine[0]]:
                self._flip_votes = getattr(self, "_flip_votes", 0) + 1
            else:
                self._flip_votes = 0
            if self._flip_votes >= 3 and flipf < 0:
                # we flipped because the rod's passive says so, but the bar disagrees:
                # this rod doesn't flip after all - stop doing it (for the rest of the session)
                self.invert_at = None
                self._flip_votes = 0
                self.bank_switches.append((round(t, 2), self.A, self.k, self.sign, "no flip"))
                return
            if self._flip_votes >= 3:
                self.sign = -self.sign
                self._flip_votes = 0
                self.bank_score[:] = 0.0
                self.bank_n = 10
                self.bank_switches.append((round(t, 2), self.A, self.k, self.sign))
                return
        if self.bank_n < 15:
            return
        cur = np.flatnonzero((np.abs(self.bankA - self.A) < 1e-6) & (np.abs(self.bankK - self.k) < 1e-6)
                             & (self.bankS == self.sign))
        cur_score = self.bank_score[cur[0]] if cur.size else np.inf
        best = int(np.argmin(self.bank_score))
        if self.bank_score[best] < 0.8 * cur_score:
            self.A, self.k, self.sign = float(self.bankA[best]), float(self.bankK[best]), float(self.bankS[best])
            self.bank_switches.append((round(t, 2), self.A, self.k, self.sign))

    def coast(self, t, fish):
        """The bar is hidden for a moment (a popup or effect over it): keep steering on the
        model's own estimate of where the bar is, toward where the fish was last seen.
        In tests with the bar hidden 0.3-1.2 s this kept 37% perfect vs 6% by letting go."""
        if self.b is None or self.t_est is None or getattr(self, "_half", None) is None:
            return self.hold
        h = self._half
        b, _ = self._roll(self.b, self.v, self.t_est, t, h, 1 - h)
        self._coasting = True
        try:
            return self.update(t, fish, b - h, b + h)
        finally:
            self._coasting = False

    # ---------------------------------------------------------------- main
    def update(self, t, fish, bar_l, bar_r):
        b_meas, half = (bar_l + bar_r) / 2, max((bar_r - bar_l) / 2, 0.02)
        lo, hi = half, 1 - half
        self._half = half
        if self.adapt and not getattr(self, "_coasting", False):
            self.meas.append((t, b_meas, half, fish))
            while self.meas and self.meas[0][0] < t - 0.6:
                self.meas.popleft()
            self._learn(t)
        # -- observer
        if self.b is None or self.t_est is None or t - self.t_est > 0.3:
            self.b, self.v = b_meas, 0.0
        else:
            self.frame_dt = 0.8 * self.frame_dt + 0.2 * min(max(t - self.t_est, 0.004), 0.15)
            pb, pv = self._roll(self.b, self.v, self.t_est, t, lo, hi)
            e = b_meas - pb
            if abs(e) > 0.12:                     # misread or model badly off: re-sync
                self.b, self.v = b_meas, pv
            else:
                dt_o = max(t - self.t_est, 1e-4)
                if dt_o >= 0.02:                  # ~50 looks/s or slower: as measured/tuned
                    self.b = pb + 0.6 * e
                    self.v = pv + 0.25 * e / max(dt_o, 0.01)
                else:                             # faster screens / Macs: same correction per SECOND
                    r_ = dt_o / 0.02
                    self.b = pb + (1 - 0.4 ** r_) * e
                    self.v = pv + 0.25 * e * r_ / 0.02
        self.t_est = t
        # -- fish speed (smoothed, ignores teleports)
        if self.prev_t is not None:
            dt = t - self.prev_t
            if 0.004 < dt < 0.2:
                jump = fish - self.prev_f
                if abs(jump) > self.cfg.get("pro_teleport", 0.1):
                    self.vf = 0.0
                else:
                    a = min(dt / self.fish_tc, 1.0)
                    self.vf += a * (jump / dt - self.vf)
        if self.prev_t is None or not (0 <= t - self.prev_t <= 0.004):
            self.prev_t, self.prev_f = t, fish    # (very fast screens: measure over >= 4 ms)
        self._fish_obs = fish
        while self.sent and self.sent[0][0] < t - self.delay - 0.2:
            self.sent.popleft()

        # -- where the bar will be when the click we send NOW lands
        b0, v0 = self._roll(self.b, self.v, t, t + self.delay, lo, hi)
        cost = self._plan_costs(t, fish, b0, v0, half, lo, hi)
        best = int(np.argmin(cost))
        want = bool(self.first[best])
        self.hold = want
        self.sent.append((t, want))
        self.sent_long.append((t, want))
        while self.sent_long and self.sent_long[0][0] < t - 1.2:
            self.sent_long.popleft()
        self.history.append((t, want, b_meas, bar_r))
        return want
