#!/usr/bin/env python3
"""
Fisch auto-fisher for macOS — built for long unattended (overnight) runs.

How it thinks:
  * REACTIVE: every tick it looks at the screen and reacts to what's there
    (reel bar visible -> reel, waiting for a bite -> shake, idle -> cast), so a fast
    bite from a high-lure rod can never knock it out of sync.
  * SELF-LEARNING REEL: learns how your bar moves (any rod / bar size) within ~1 s
    and plans ahead to keep the fish inside it. Learned values persist in learned.json.
  * SELF-HEALING: detects when your input isn't reaching the game, re-equips the rod,
    notices a frozen/disconnected game, adapts to small colour changes, and can rejoin.
  * AI SUPERVISOR (optional): when stuck, Claude looks at a screenshot and picks a
    recovery action. Needs `ant auth login` or ANTHROPIC_API_KEY.

Hotkeys: F6 = start / pause, F7 = quit. Failsafe: mouse to the TOP-LEFT screen corner.
Usage:  ./run.sh   |   ./run.sh --pick (colour picker)   |   ./run.sh --debug
"""
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections import deque
from logging.handlers import RotatingFileHandler

import numpy as np
try:
    import tkinter as tk
except ImportError:                      # Arch: sudo pacman -S tk
    tk = None

from brain import Brain
import catchlog
import rods
from controller import OathMPC, ProTapper, ReelController
if sys.platform == "darwin":
    import macos_io as platform_io
else:
    import linux_io as platform_io
from platform_io_names import *  # noqa: F401,F403  (click, key_tap, mouse_down, ...)
import reader_audit
import reel_green
from vision import Screen, find_shake_button, locate_reel, read_reel, thumb

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
LEARNED_PATH = os.path.join(HERE, "learned.json")
CATCHES_PATH = os.path.join(HERE, "catches.csv")      # every fish ever caught, with weight
DEBUG_DIR = os.path.join(HERE, "debug")
LOG_PATH = os.path.join(HERE, "macro.log")

_OATH_WIDE = os.environ.get("FM_OATH_WIDE", "0") == "1"   # see Macro._w_err (tested 2026-12-20: worse, off)
_LIVE = False                     # set by main(): only the real app writes history.csv
# where to look for the progress bar under the track (px from where it normally is). Glorp's
# glowing bar is taller than its track, so its track row reads ~12 px low and the strip sits
# above the old -4..8 window: live Glorp progress was read only 2.6x/s (Oath 33x/s), 19 Dec
# Searched in two steps: the usual window first, and only if the bar isn't there, further up
# (one search over both let a wrong row outscore the real bar on some Oath pictures)
_PROG_DYS = list(range(-4, 9))
_PROG_DYS_UP = list(range(int(os.environ.get("FM_PROG_DY0", "-16")), -4))   # (FM_PROG_DY0=-4: old way)
_FAKE_STILL = float(os.environ.get("FM_FAKE_STILL", "7.0"))  # s of stillness before a fake check
_OATH_MED = os.environ.get("FM_OATH_MED", "1") == "1"     # see oath["ws"] in the reel loop
_CHECK_NORM = os.environ.get("RG_CHECKNORM", "0") == "1"   # see Macro._checks_ok (tested 2026-12-20: Oath 0.909 -> 0.879, off)


def why_lost(dur, out_s, prog_max, boss):
    """A short, friendly reason for a lost fish (shown in the window and the log)."""
    if boss:
        return "A boss fight – those are tough ones"
    if dur < 3.5 and prog_max < 0.15:
        return "It slipped away right at the start"
    if prog_max >= 0.6:
        return f"So close – it got away at {prog_max:.0%}"
    if dur > 0 and out_s / dur > 0.5:
        return "A fast fish – it kept escaping the bar"
    return "It wriggled out of the bar too often"


def why_not_perfect(oath, out_s, dur):
    """Why a catch wasn't perfect, in a few words."""
    if oath.get("on") and oath.get("lost") is not None:
        return f"Caught – it slipped out once at {oath['lost']:.1f}s"
    if oath.get("on") and not oath.get("shrunk"):
        return "Caught – it slipped out in the first 2s"
    if out_s >= 0.02:
        return f"Caught – it was out of the bar for {out_s:.1f}s"
    return "Caught"

DEFAULTS = {
    "ui_scene": True,             # the little fishing animation in the status window
    "ui_sound": False,            # a soft sound on a perfect catch (macOS)
    # --- casting ---
    "cast_hold": 0.25,            # seconds to hold the cast click (auto-lengthens after misses)
    # --- shaking ---
    "shake_mode": "none",         # "none" (rods with no shake, e.g. Blade of Glorp), "click", or "navigation"
    "shake_interval": 0.08,
    "shake_timeout": 15.0,        # max wait for a bite; shortens itself once it learns your rod
    "shake_white_min": 245,
    # --- reel detection ---
    "reel_mode": "green",         # "green" = current Fisch reel (lime bar on dark track); "old" = legacy
    "reel_rect": [0.2973, 0.8482, 0.702, 0.8698],  # x0,y0,x1,y1 of the track, fractions of window
    "progress_rect": [0.3891, 0.8991, 0.6109, 0.9046],  # the catch-progress bar under the track
    "bar_min_g": 185,             # how bright-green a pixel must be to count as your bar
    "track_max": 75,              # how dark a pixel must be to count as the track
    "fish_color": [67, 75, 91],
    "fish_tol": 10,
    "bar_color": [241, 241, 241],
    "bar_tol": 18,
    "adapt_colors": True,         # slowly follow small colour changes (lighting, updates)
    "light_track_extra": 30,      # 2nd try for see-through tracks over bright water
    "reel_search": [0.10, 0.12],
    # Olympian Devil hunt (Godbreaker unlock): its reel is a different, wider picture
    # higher up the screen; looked for (a few times a second) only while no normal reel shows
    "olymp_reels": True,
    "reader_audit": True,         # check the other reel readers against the progress bar, switch if one fits the rod better
    "self_tune": True,            # learn while fishing: measure the click delay, try small setting
                                  # changes on EASY fish ('+N% Progress Speed'), keep what's better
    "bf_special": True,           # Black Fairy: press the Special Action key on its popup
    "bf_special_key": "shift",
    "bf_special_lat": 0.045,      # lead (s) for screen + input delay when timing that press
    "olymp_rect": [0.04, 0.58, 0.96, 0.92],
    "blind_keep": 0.25,
    "blind_coast": 1.2,           # bar hidden: keep steering on the physics model this long (s)
    "track_jump_px": 30,
    "pro_dart": 0.010,            # resting fish jumping this far (track fraction) = dash
    "home_tol": 0.03,
    "pro_teleport": 0.1,
    # predictive controller ("controller": "mpc"): physics measured from your reels
    "mpc_vh": 0.61, "mpc_vr": -0.66, "mpc_tau": 0.6, "mpc_delay": 0.15,
    "mpc_horizon": 1.0, "mpc_fish_look": 0.3, "mpc_focus": 0.4, "mpc_out": 4.0,
    "mpc_margin": 0.85,          # fish moving more than this in one look = it blinked             # a NEW reel must be this close (window frac) to the usual spot          # mid-reel the track can't move further than this per look           # keep the last input this long when a frame can't be read  # look this far above/below the usual track spot (window fractions)
    "reel_vpad": 0.6,             # extra height grabbed above/below the track (reel bounces)
    "reel_end_grace": 1.5,        # reel counts as over only after the track is gone this long
    "reel_min_y": 0.7,            # only accept a reel bar in the lower part of the window
    "snapshots": True,
    "flight_recorder": True,      # log every reel frame-by-frame to debug/reels (newest 8)            # save a picture of each detected reel to ./debug (newest 30)
    "reel_timeout": 600.0,        # boss fights (Olympian Devil) can last minutes
    "loop_delay": 0.6,
    "after_catch_delay": 0.2,     # pause before recasting after a catch
    # --- reel controller ---
    "controller": "auto",         # "auto" = physics planner for Ruinous Oath, player-style tapper otherwise; "pro"; "oath"
    # --- physics planner (OathMPC), measured on Ruinous Oath reels ---
    "oath_acc": 1.2,              # bar acceleration while holding / released (track widths / s^2)
    "oath_drag": 0.6,
    "oath_delay": 0.135,          # how late the game applies a click (s)
    "oath_horizon": 0.8,
    "oath_fish_look": 0.35,       # fish swim time-constant (exponential approach to target)
    "oath_fish_tc": 0.035,
    "oath_margin": 0.6,
    "pro_kp": 12.0,                # pull toward the fish
    "pro_kv": 8.0,                 # brake the bar's drift
    "pro_dash": 1.5,              # fish this far outside the bar (x half-width) -> full hold/release
    "pro_tap": 0.06,              # length of one tap in seconds (yours were ~70 ms)
    "pro_gap": 0.03,              # shortest gap between taps
    "pro_zone": 0.4,              # fish this far toward a bar edge (1 = edge) -> long hold / let go
    "pro_exit": 0.3,              # ...until it's back near the middle, then spam taps again
    "pro_coast": 0.2,             # extra seconds of bar slide to allow for (stop holding early)
    "pro_min_duty": 0.15,         # when near the fish never hold/release longer than this allows
    "pro_max_press": 9.0,         # longest single press (9 = no limit)
    "pro_smooth": 0.03,           # velocity smoothing time
    "horizon": 0.8,               # seconds the planner looks ahead
    "latency": "auto",            # input+capture delay in seconds, or "auto"
    "fish_vel_decay": 0.25,
    "learn_forget": 0.999,        # lower = adapts faster but noisier
    # --- unattended / recovery ---
    "rod_key": "3",               # hotbar slot your rod is in
    "reequip_after_fails": 2,
    "frozen_secs": 90,
    "rejoin": False,              # rejoin after many misses (you may spawn away from water)
    "rejoin_after_fails": 12,
    "place_id": 16732694052,
    "rejoin_load_secs": 60,
    "click_spots": [[0.5, 0.72], [0.2, 0.72], [0.8, 0.72], [0.5, 0.6], [0.3, 0.35], [0.7, 0.35]],
    "anti_idle_secs": 240,        # nudge Roblox this often when nothing else was pressed (AFK kick = 20 min)
    "ai_can_pause": False,        # False = never give up: keep retrying instead of pausing
    "ai_watch_secs": 180,         # if no catch for this long, the AI checks the screen (0 = off)
    "max_hours": 0,
    "corner_failsafe": True,
    # --- AI supervisor ---
    "ai_enabled": True,
    "ai_provider": "ollama",      # "ollama" (free, local) or "claude" (paid API, Haiku)
    "ollama_model": "gemma3:12b", # any Ollama model with vision (Google Gemma 3)
    "ollama_url": "http://localhost:11434",
    "ai_after_fails": 3,          # ask the AI after this many casts in a row with no bite
    "ai_max_calls_per_hour": 20,
    "ai_can_rejoin": True,        # let the AI rejoin on a disconnect even if "rejoin" is off
}

log = logging.getLogger("fisch")


def setup_logging():
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = RotatingFileHandler(LOG_PATH, maxBytes=2_000_000, backupCount=2)
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    log.addHandler(fh)
    log.addHandler(sh)


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def load_config():
    cfg = dict(DEFAULTS)
    user = load_json(CONFIG_PATH, {})
    if isinstance(user.get("rod_key"), int):   # old configs stored a keycode
        user.pop("rod_key")
    for k in ("after_cast_delay", "nav_toggle_key", "lookahead", "deadzone", "reel_region"):
        user.pop(k, None)                        # options from older versions
    if user.get("reel_timeout") == 90.0:        # old default cut boss fights (minutes long) short
        user["reel_timeout"] = DEFAULTS["reel_timeout"]
    cfg.update(user)
    save_json(CONFIG_PATH, cfg)
    return cfg


# ----------------------------------------------------------------------------- macro
_HOME_PREF = os.environ.get("FM_HOME_PREF", "1") == "1"
_STICK_IN_BAR = os.environ.get("FM_STICK_IN_BAR", "1") == "1"
_PROG_FIX = os.environ.get("FM_PROG_FIX", "1") == "1"     # progress bar: reject plain dark rows
_ROD_WATCH = os.environ.get("FM_ROD_WATCH", "1") == "1"   # re-read the rod when its slot changes
_OATH_TRUTH = os.environ.get("FM_OATH_TRUTH", "1") == "1"  # Oath: score perfects from its bar


class Macro:
    def __init__(self, cfg, debug=False):
        self.cfg = cfg
        self.debug = debug
        self.learned = load_json(LEARNED_PATH, {})
        for k in ("fish_color", "bar_color"):
            if k in self.learned and cfg["adapt_colors"]:
                cfg[k] = self.learned[k]
        self.base_colors = {k: list(DEFAULTS[k]) for k in ("fish_color", "bar_color")}
        self.brain = Brain(cfg)
        self.active = threading.Event()
        self.quit = threading.Event()
        self.teaching = threading.Event()
        self.teach_frames = 0
        self.teach_clicks = []
        self.state, self.detail = "Paused", "F6 to start"
        self.catches = self.fail_streak = self.rejoins = self.errors = self.lost = 0
        self.last_catch = self.started_at = None
        self.holding = False
        self.hotkeys_ok = True
        self.nav_on = False
        self.cast_at = None
        self.reel_region = None
        self.last_full = None
        self.win = None
        self.slow_reels = 0
        self.slow_streak = 0          # reels in a row read slower than 35 looks/s
        self.slow_note = ""           # shown in the window between reels while that lasts
        self.quick_recast = True
        self.last_cast_quick = False
        self.quick_results = deque(maxlen=10)
        self.quick_off_at = 0
        self.named = []               # (fish name, kg) read from the catch messages
        self.prev_read = None
        self.xp, self.level0, self.level1 = 0.0, None, None
        self.session_t0 = time.time()
        self.show_summary = None      # text for the overlay to pop up
        self.can_read_names = catchlog.available()
        self.last_thumb = None
        self.last_change = time.time()
        self.no_window_since = None
        self.frame_time = 0.03
        self.unresponsive_reels = 0
        self.ignored = []             # (top, bottom, expires) screen bands that were fake reels
        self.bite_times = deque(maxlen=20)
        self.rod = None               # equipped rod (read from the hotbar) and its profile
        self.rod_profile = None
        self.rod_checked = 0.0
        self.perfects = 0
        last = rods.profile(self.learned.get("rod", "")) if self.learned.get("rod") else None
        self.audit = reader_audit.ReaderAudit(self.learned, log)
        reel_green.STYLE = self.audit.style_for(self.learned.get("rod"),
                                                (last or {}).get("stats", {}).get("bar_style", "auto"))
        self.reel_dy = 0.0            # (old follower; unused)
        self.track_y = None           # where the track was last seen (fraction of window)
        self.track_row = None
        self.cur_w = None             # this reel's bar width (changes per fish)
        self.track_home = self.learned.get("track_home")
        self.reel_ys = []   # where the track sits (window frac)
        self.track_t = 0.0
        self.last_input = time.time()
        self.user_paused = True
        self.quick_losses = 0
        self.wait_pics = 0
        self.ai_lock = threading.Lock()
        self.ai_pending = None
        threading.Thread(target=self._watch_loop, daemon=True).start()
        self.bar_width = float(self.learned.get("bar_width", 0.35))
        self.bar_width_n = int(self.learned.get("bar_width_n", 0))
        self.spot = int(self.learned.get("click_spot", 0))
        threading.Thread(target=self._anti_idle_loop, daemon=True).start()
        self.ctrl = self._make_ctrl()

    def _make_ctrl(self):
        """"auto": the physics planner (OathMPC) for Ruinous Oath-style bars, whose physics it
        was measured on; the player-style tapper for everything else."""
        kind = self.cfg.get("controller", "auto")
        if kind == "auto":
            # the physics planner for every rod (it learns each rod's bar live; tested on slow,
            # fast, slippery, heavy and flipped bars) unless it was failing on this rod before
            mine = self.learned.get("rods", {}).get(self.rod or "", {})
            kind = "pro" if mine.get("controller") == "pro" else "oath"
        cls = {"pro": ProTapper, "oath": OathMPC}.get(kind, ReelController)
        return cls(self.learned, self._ctrl_cfg())

    def _ctrl_cfg(self):
        c = self.cfg
        lat = c["latency"] if c["latency"] != "auto" else self.frame_time + 0.02
        out = {"horizon": c["horizon"], "latency": lat,
               "fish_vel_decay": c["fish_vel_decay"], "learn_forget": c["learn_forget"],
               **{k: v for k, v in c.items() if k.startswith(("pro_", "oath_"))}}
        # bar physics for THIS rod: what was learned before, else a guess from its passive.
        # Ruinous Oath keeps its measured physics fixed; every other rod keeps learning.
        name = self.rod or self.learned.get("rod") or ""
        phys = self.learned.get("rods", {}).get(name, {}).get("physics")
        prof = rods.profile(name) if name else None
        if name == "Ruinous Oath":
            out["oath_adapt"] = False
        elif phys:
            out.update(oath_acc=phys["A"], oath_drag=phys["k"], oath_sign=phys["sign"])
        elif prof:
            out["oath_acc"] = float(c.get("oath_acc", 1.2)) * prof.get("bar_speed", 1.0)
            if prof.get("friction"):
                out["oath_drag"] = 1.6
        if prof and not getattr(self, "olymp", False):     # passives are off in god fights
            for key in ("mod_in", "mod_out", "mod_toward", "mod_away", "invert_at"):
                if key in prof:
                    out["oath_" + key] = prof[key]
        return out

    def _rod_learning(self, outcome):
        """After each reel: keep the bar physics learned for this rod, and fall back to the
        old tapper for a rod where the planner keeps losing fish."""
        if not self.rod or not isinstance(self.ctrl, OathMPC) or getattr(self, "olymp", False):
            return                       # (god fights aren't this rod's usual bar: learn nothing)
        mine = self.learned.setdefault("rods", {}).setdefault(self.rod, {})
        if self.ctrl.adapt and self.ctrl.bank_switches:
            new = {"A": self.ctrl.A, "k": self.ctrl.k, "sign": self.ctrl.sign}
            if mine.get("physics") != new:
                log.info("learned this rod's bar physics: push %.2f, drag %.2f%s", new["A"], new["k"],
                         ", controls FLIPPED" if new["sign"] < 0 else "")
                mine["physics"] = new
        hist = mine.setdefault("recent", [])
        hist.append(outcome == "lost")
        del hist[:-8]
        if self.rod != "Ruinous Oath" and len(hist) >= 6 and sum(hist) >= 3:
            mine["controller"] = "pro"
            log.warning("the planner lost %d of the last %d fish with %s - using the tapper for this rod",
                        sum(hist), len(hist), self.rod)
            self.ctrl = self._make_ctrl()
        save_json(LEARNED_PATH, self.learned)

    # -- control
    # -- teach mode: record the screen while YOU fish, so the detection can be tuned
    def toggle_teach(self):
        if self.teaching.is_set():
            self.teaching.clear()
            self.set("Paused", f"teach saved {self.teach_frames} pics")
            log.info("teach mode stopped – %d frames in %s", self.teach_frames, self.teach_dir)
            return
        if self.active.is_set():
            self.pause("teach mode")
        self.teach_dir = os.path.join(HERE, "teach", time.strftime("%Y%m%d_%H%M%S"))
        os.makedirs(self.teach_dir, exist_ok=True)
        self.teach_frames = 0
        self.teach_clicks = []
        self.teaching.set()
        self.set("Teaching", "fish by hand – F8 to stop")
        log.info("teach mode started -> %s", self.teach_dir)
        threading.Thread(target=self._teach_loop, daemon=True).start()

    def _teach_loop(self):
        """Record while YOU fish: full-window pictures 4x/s, the reel bar ~40x/s with
        positions + progress, and every mouse press/release you make (clicks.csv)."""
        from PIL import Image
        import queue
        screen = Screen()
        rows, bands = [], []
        saveq = queue.Queue(maxsize=40)

        def saver():
            while True:
                item = saveq.get()
                if item is None:
                    return
                try:
                    Image.fromarray(item[0]).save(item[1], compress_level=1)
                except Exception:
                    pass
        saver_t = threading.Thread(target=saver, daemon=True)
        saver_t.start()
        next_full = 0.0
        t0 = time.time()
        while self.teaching.is_set() and not self.quit.is_set() and self.teach_frames < 1200:
            win = find_roblox_window()
            if not win:
                time.sleep(0.1)
                continue
            now = time.time()
            if now >= next_full:
                next_full = now + 0.25
                rgb, _ = screen.grab(win)
                # saving a big picture is slow: hand it to a background thread so the
                # reel keeps being sampled ~40x/s
                saveq.put((np.ascontiguousarray(rgb).copy(),
                           os.path.join(self.teach_dir, f"{self.teach_frames:04d}.png")))
                self.teach_frames += 1
            band = screen.grab(self.green_rect(win))[0]
            if self.present(band):
                r = self.read(band)
                prog = reel_green.read_progress(screen.grab(self.progress_rect(win))[0])
                rows.append((round(now - t0, 4),
                             None if r is None or r.fish is None else round(r.fish, 4),
                             None if r is None else round(r.bar_l, 4),
                             None if r is None else round(r.bar_r, 4), round(prog, 3)))
                if len(bands) < 1500 and len(rows) % 2 == 0:
                    bands.append(np.ascontiguousarray(band).copy())
            self.detail = f"rec {self.teach_frames} pics {len(self.teach_clicks)} clicks"
            time.sleep(0.005)
        saveq.put(None)
        saver_t.join(timeout=30)
        # save
        with open(os.path.join(self.teach_dir, "reel.csv"), "w") as f:
            f.write("t,fish,bar_l,bar_r,progress\n")
            for row in rows:
                f.write(",".join("" if v is None else str(v) for v in row) + "\n")
        with open(os.path.join(self.teach_dir, "clicks.csv"), "w") as f:
            f.write("t,down\n")
            for tc, d in self.teach_clicks:
                f.write(f"{round(tc - t0, 4)},{d}\n")
        for k in range(0, len(bands), 40):
            Image.fromarray(np.vstack(bands[k:k + 40])).save(
                os.path.join(self.teach_dir, f"bands_{k // 40:02d}.png"))
        log.info("teach saved: %d pictures, %d reel samples, %d mouse events",
                 self.teach_frames, len(rows), len(self.teach_clicks))
        if self.teaching.is_set():
            self.toggle_teach()

    def toggle(self):
        if self.active.is_set():
            self.pause("F6 to resume")
            self.user_paused = True
            if self.catches or self.lost:
                self.show_summary = self.summary_text()
        else:
            if self.started_at is None:
                self.started_at = time.time()
            if self.teaching.is_set():
                self.toggle_teach()
            self.last_change = time.time()
            self.cast_at = None
            self.nav_on = False
            log.info("started")
            if self.last_catch:
                self.last_catch = time.time()     # paused time isn't "no catches"
            self.user_paused = False
            self.last_input = time.time()
            # started with the window's button: put Roblox back in front so clicks land in it
            try:
                focus_roblox()
            except Exception:
                pass
            self.active.set()

    def _read_catch(self, win):
        """Read 'You just caught a X at Y kg!' a few times over ~2 s; keep the usual answer."""
        from collections import Counter
        reads, xps, scr, t0 = [], [], Screen(), time.time()
        for at in (0.4, 0.8, 1.3, 2.0):
            time.sleep(max(0.0, t0 + at - time.time()))
            try:
                img = scr.grab(win)[0]
                r = catchlog.read_catch(img)
                if not xps or not self.level1:        # xp popup + level shown around the catch
                    xp, lv = catchlog.read_extra(img)
                    if xp:
                        xps.append(xp)
                    if lv:
                        self.level1 = lv
                        if self.level0 is None:
                            self.level0 = lv
            except Exception:
                r = None
            if r and r != self.prev_read:       # not the previous fish's message
                reads.append((r[0][:1].upper() + r[0][1:], r[1]))
        got_xp = Counter(xps).most_common(1)[0][0] if xps else None
        if got_xp:
            self.xp += got_xp
        if not reads:
            if got_xp:
                log.info("   +%s xp", f"{got_xp:,.0f}")
            return
        name, kg = Counter(reads).most_common(1)[0][0]
        self.prev_read = (name, kg)
        name = catchlog.clean_name(name)        # misread letters fixed: 'Wastered' -> 'Mastered'
        self.named.append((name, kg))
        kgs = "?" if kg is None else f"{kg:,.1f} kg"
        log.info("   fish: %s (%s)%s", name, kgs, f"  +{got_xp:,.0f} xp" if got_xp else "")
        if self.state == "Caught" or self.active.is_set():
            why = self.detail[len("Caught – "):] if (self.detail or "").startswith("Caught – ") else ""
            self.detail = (f"{name} – {why}" if why else f"{name} {kgs}")[:46]
        try:
            if os.path.exists(CATCHES_PATH):
                with open(CATCHES_PATH) as f:
                    head = f.readline().strip()
                if head == "time,fish,kg":          # older file: add the xp column
                    with open(CATCHES_PATH) as f:
                        body = f.read().split("\n", 1)[1]
                    with open(CATCHES_PATH, "w") as f:
                        f.write("time,fish,kg,xp\n" + body)
            else:
                with open(CATCHES_PATH, "w") as f:
                    f.write("time,fish,kg,xp\n")
            with open(CATCHES_PATH, "a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},{name.replace(',', ' ')},"
                        f"{'' if kg is None else kg},{'' if got_xp is None else got_xp}\n")
        except OSError:
            pass

    def _history(self, result, perfect):
        """One line per reel in history.csv (the History window). Never in tests/sims."""
        if not _LIVE or os.environ.get("FM_NO_HISTORY") == "1":
            return
        try:
            import history
            history.record(self.rod, result, perfect)
        except Exception:
            pass

    def summary_text(self):
        text = catchlog.summary(self.named, self.catches, self.lost,
                                time.time() - self.session_t0, self.xp, self.level0, self.level1)
        if self.catches:
            mastered = sum(1 for n, _ in self.named if "mastered" in n.lower())
            extra = f"Perfect catches: {self.perfects}/{self.catches} ({self.perfects / self.catches:.0%})"
            if mastered:
                extra += f"   Mastered: {mastered}/{len(self.named)} read"
            lines = text.split("\n")
            lines.insert(1, extra)
            text = "\n".join(lines)
        return text

    def pause(self, why):
        self.active.clear()
        self.release()
        self.set("Paused", why)
        log.info("paused: %s", why)

    def stop(self):
        self.active.clear()
        self.quit.set()
        self.release()

    def release(self):
        if self.holding:
            mouse_up()
            self.holding = False

    def hold(self, on):
        self.last_input = time.time()
        if on != self.holding:
            (mouse_down if on else mouse_up)()
            self.holding = on

    def failsafe(self):
        if self.cfg["corner_failsafe"]:
            x, y = mouse_pos()
            if x <= 2 and y <= 2:
                self.pause("corner failsafe")
                self.user_paused = True
                return True
        return False

    def wait(self, secs):
        end = time.time() + secs
        while time.time() < end:
            if not self.active.is_set() or self.quit.is_set() or self.failsafe():
                return False
            time.sleep(max(0.0, min(0.02, end - time.time())))
        return self.active.is_set()

    def set(self, state, detail=""):
        self.state, self.detail = state, detail

    def note_frame(self, rgb):
        t = thumb(rgb)
        if self.last_thumb is None or self.last_thumb.shape != t.shape or \
                np.abs(t - self.last_thumb).mean() > 0.8:
            self.last_change = time.time()
        self.last_thumb = t

    def _watch_loop(self):
        """The AI watches in the background the whole time the macro runs: every
        ai_watch_secs it looks at the latest screenshot. It never slows the fishing down;
        if it spots a problem the fix is carried out between catches."""
        while not self.quit.is_set():
            time.sleep(2)
            secs = self.cfg["ai_watch_secs"]
            now = time.time()
            healthy = now - (self.last_catch or self.started_at or now) < secs
            if (not secs or not self.active.is_set() or self.last_full is None
                    or now - getattr(self, "_last_watch", 0) < secs
                    or not self.brain.can_call() or self.ai_pending is not None
                    or healthy                      # catching fine: leave the GPU to Roblox
                    or self.state == "Reeling"):
                continue
            self._last_watch = time.time()
            ctx = (f"Routine check while the macro fishes. State: {self.state}. "
                   f"Catches: {self.catches}, lost: {self.lost}, casts without bite: "
                   f"{self.fail_streak}. Rod hotbar slot: {self.cfg['rod_key']}. "
                   "The reel minigame (a bar near the bottom) is normal fishing.")
            try:
                with self.ai_lock:
                    res = self.brain.ask(self.last_full, ctx)
            except Exception:
                log.exception("AI watch")
                continue
            if res and res[0]["situation"] not in ("fishing_normal", "loading") \
                    and res[0]["action"] not in ("none_needed", "wait"):
                log.info("AI watch spotted: %s -> %s", res[0]["situation"], res[0]["action"])
                self.ai_pending = res

    def click_xy(self, win):
        """Where the macro points the mouse: a spot that isn't over anything clickable
        (a boat wheel, an NPC...). Moves on if clicks there don't reach the game."""
        spots = self.cfg["click_spots"]
        fx, fy = spots[self.spot % len(spots)]
        return win["left"] + win["width"] * fx, win["top"] + win["height"] * fy

    def tap(self, name):
        self.last_input = time.time()
        key_tap(KEYCODES[name])

    def _anti_idle_loop(self):
        """Roblox kicks you after 20 min without input. Whenever the macro hasn't pressed
        anything for a while (paused by the AI/an error, waiting, etc.) give Roblox a
        harmless right-click. If YOU paused it (F6) it only does this while Roblox is in
        front, so it never steals focus from what you're doing."""
        while not self.quit.is_set():
            time.sleep(5)
            secs = self.cfg["anti_idle_secs"]
            if not secs or time.time() - self.last_input < secs or self.holding:
                continue
            if self.state == "Reeling" or not find_roblox_window():
                continue
            if self.user_paused and not self.active.is_set() and not roblox_is_front():
                continue
            try:
                if not roblox_is_front():
                    focus_roblox()
                    time.sleep(0.3)
                right_click()
                log.info("anti-idle nudge")
            except Exception:
                log.exception("anti-idle")
            self.last_input = time.time()

    def find_reel_shift(self, full, win):
        """The reel UI can move up/down (menus, effects). Search for it and return the new
        offset (fraction of window height), or None."""
        x0, y0, x1, y1 = self.cfg["reel_rect"]
        H, W = full.shape[:2]
        top = int(H * 0.6)                    # the reel UI always lives in the bottom part
        strip = full[top:int(H * 0.98), int(W * x0):int(W * x1)]

        px0, py0, px1, py1 = self.cfg["progress_rect"]
        gap = ((py0 + py1) / 2 - (y0 + y1) / 2) * H          # progress bar sits this far below
        ph = max(int((py1 - py0) * H), 2)

        def has_progress_bar(c):
            yc = int(top + c + gap)
            prog = full[yc - ph // 2:yc - ph // 2 + ph, int(W * px0):int(W * px1)]
            if prog.shape[0] < 2:
                return False
            a = prog.astype(np.int16)
            filled = reel_green.progress_pixels(a).mean(axis=0) >= 0.5
            if reel_green.STYLE == "darkheart" and filled.any():
                filled = filled[min(int(np.argmax(filled)), 6):]    # its bar has a thin left border
            k = int(filled.sum())
            # a progress bar fills from the left: a solid run at the start, empty after
            return 2 <= k and filled[:k].mean() >= 0.85

        def valid(band, c=None):
            if reel_green.presence(band, self.cfg) < 0.5:
                return False
            r = reel_green.read_band(band, self.cfg)
            return r is not None and r.fish is not None and 0.15 <= r.bar_r - r.bar_l <= 0.6
        c = reel_green.find_track_y(strip, self.cfg, valid, has_progress_bar)
        if c is None:
            return None
        return (top + c) / H - (y0 + y1) / 2

    def olymp_rect(self, win):
        x0, y0, x1, y1 = self.cfg["olymp_rect"]
        return {"left": win["left"] + int(win["width"] * x0), "top": win["top"] + int(win["height"] * y0),
                "width": max(int(win["width"] * (x1 - x0)), 10), "height": max(int(win["height"] * (y1 - y0)), 4)}

    def green_rect(self, win):
        """A tall strip covering everywhere the reel can be (it slides in, bounces during
        effects, gets pushed up by the hotbar). The track is found inside it by shape."""
        x0, y0, x1, y1 = self.cfg["reel_rect"]
        a, b = self.cfg["reel_search"]
        return {"left": win["left"] + int(win["width"] * x0),
                "top": win["top"] + int(win["height"] * (y0 - a)),
                "width": max(int(win["width"] * (x1 - x0)), 10),
                "height": max(int(win["height"] * ((y1 - y0) + a + b)), 4)}

    def _cfgs(self):
        """Normal track colours first; then a 'light track' variant for spots where bright
        water/sky shows through the see-through track."""
        if getattr(self, "_light_cfg", None) is None or self._light_src is not self.cfg:
            self._light_src = self.cfg
            self._light_cfg = dict(self.cfg, track_max=self.cfg["track_max"] + self.cfg["light_track_extra"])
        return (self.cfg, self._light_cfg)

    @staticmethod
    def _solid_bar(band, r):
        """A real bar is a solid block of green (or dimmed olive/brown) pixels; green
        text (e.g. the rod's 'stab fish' tooltip) is thin strokes with gaps."""
        if reel_green.STYLE in ("castbound", "darkheart"):
            return True                  # its reader already checks the bar against the track
        w = band.shape[1]
        seg = band[:, int(r.bar_l * w):max(int(r.bar_r * w), int(r.bar_l * w) + 1)].astype(np.int16)
        gb = seg[..., 1] - seg[..., 2]
        rb = seg[..., 0] - seg[..., 2]
        filled = (gb >= 12) | ((rb >= 22) & (gb >= 5))
        if reel_green.STYLE != "green":
            filled = filled | reel_green.bar_pixels(seg)
        return filled.mean() >= 0.6

    @staticmethod
    def _track_ok(band, r):
        """The real track is dark wherever the bar isn't (Ruinous Oath style). A strip of
        scenery that happens to hold a bar-coloured patch and a dark streak is not - this
        stops the reader locking onto ground/dirt next to the track."""
        if reel_green.STYLE != "bright":
            return True
        w = band.shape[1]
        lum2 = band.astype(np.int16).mean(axis=2)
        lum = lum2.mean(axis=0)
        l, rr = int(r.bar_l * w), int(r.bar_r * w)
        # the track is dark - or, over snow/sand, see-through grey but perfectly smooth
        # top to bottom (ground texture isn't)
        hh = lum2.shape[0]
        mid = lum2[hh // 4:max(hh - hh // 4, hh // 4 + 2)]
        smooth = (mid.max(axis=0) - mid.min(axis=0)) <= 8
        tracky = (lum < 60) | ((lum < 100) & smooth)
        outside = np.concatenate([tracky[:max(l - 3, 0)], tracky[min(rr + 3, w):]])
        # the bar is one flat colour top to bottom (white/pink/red, or dimmed olive/brown);
        # textured ground (dirt, rocks) is not
        # (robust: per row, how far a TYPICAL pixel is from the row's usual colour - slash
        # marks, the fish line and arrow icons only touch a minority of pixels)
        h = band.shape[0]
        seg = band[h // 4:max(h - h // 4, h // 4 + 2), l:max(rr, l + 1)].astype(np.int16).mean(axis=2)
        if seg.shape[1] >= 6:
            mad = np.median(np.abs(seg - np.median(seg, axis=1, keepdims=True)), axis=1)
            if float(np.median(mad)) > 6:
                return False
        if outside.size < w * 0.05:
            return True                          # bar fills the track: nothing to judge
        return float(outside.mean()) >= 0.6

    def present(self, rgb):
        return self.read(rgb) is not None

    def crop_track(self, rgb, cfg=None):
        """Cut the tall grab down to the rows where the track actually is this frame.
        First by shape (straight top/bottom edges, any background), then by colour."""
        if cfg is None or cfg is self.cfg:
            x0, y0, x1, y1 = self.cfg["reel_rect"]
            eh = (y1 - y0) * (self.win["height"] if self.win else 922)
            rr = reel_green.track_rows_edges(rgb, eh)
            if rr is not None and rr[1] - rr[0] > 6:
                return rgb[rr[0] + 1:rr[1] - 1]
        rr = reel_green.track_rows(rgb, cfg or self.cfg)
        if rr is None:
            return None
        r0, r1 = rr
        return rgb[r0 + 1:r1 - 1] if r1 - r0 > 4 else rgb[r0:r1]

    def progress_rect(self, win):
        """The progress bar sits a fixed distance below the track: follow the track."""
        x0, y0, x1, y1 = self.cfg["progress_rect"]
        tx0, ty0, tx1, ty1 = self.cfg["reel_rect"]
        shift = 0.0
        if self.track_y is not None:
            shift = self.track_y - (ty0 + ty1) / 2
        return {"left": win["left"] + int(win["width"] * x0),
                "top": win["top"] + int(win["height"] * (y0 + shift)),
                "width": max(int(win["width"] * (x1 - x0)), 10),
                "height": max(int(win["height"] * (y1 - y0)), 2)}

    def home_y(self):
        """Where reels usually sit (window fraction); a learned spot far from the set-up
        one is not trusted."""
        x0, y0, x1, y1 = self.cfg["reel_rect"]
        h = self.track_home
        return (y0 + y1) / 2 if h is None or abs(h - (y0 + y1) / 2) > 0.05 else h

    def bf_walls(self):
        """Black Fairy's track ends inside the strip (the grey reel's bar travels less far
        than the normal one). Starts from the videos' measurement, then learned from your
        reels. The red 'Executioner' skin uses the whole track."""
        key = "bf_walls_red" if getattr(self, "_bf_skin", "grey") == "red" else "bf_walls"
        w = self.learned.get(key)
        if isinstance(w, list) and len(w) == 2:
            return w[0], w[1]
        return (0.0, 1.0) if key == "bf_walls_red" else (0.075, 1.0)

    def _read_bf(self, rgb):
        """Black Fairy has its own reel (grey by default, red with its mastery skin): read
        whichever look worked last first, and switch after the other one reads 3 times."""
        skin = getattr(self, "_bf_skin", "grey")
        readers = {"grey": reel_green.read_blackfairy, "red": reel_green.read_executioner}
        r = readers[skin](rgb)
        if r is None or r.fish is None:
            other = "red" if skin == "grey" else "grey"
            r2 = readers[other](rgb)
            if r2 is not None and r2.fish is not None:
                self._bf_other = getattr(self, "_bf_other", 0) + 1
                if self._bf_other >= 3:
                    self._bf_skin, self._bf_other = other, 0
                    self._bf_ext = [[], []]
                    log.info("Black Fairy reel look: %s", other)
                return None
        else:
            self._bf_other = 0
        if r is None or r.fish is None or r.bar_l is None:
            return None                     # fish hidden (burst, popup): unreadable
        ext = getattr(self, "_bf_ext", None)
        if ext is not None and 0.15 < r.bar_r - r.bar_l < 0.9 and len(ext[0]) < 20000:
            ext[0].append(r.bar_l); ext[1].append(r.bar_r)
        lo, hi = self.bf_walls()
        span = max(hi - lo, 0.3)
        f = lambda v: min(1.0, max(0.0, (v - lo) / span))
        return reel_green.GreenReading(f(r.fish), f(r.bar_l), f(r.bar_r))

    def _bf_reel_start(self):
        """Fold the last reel's bar extremes into the learned track ends."""
        ext = getattr(self, "_bf_ext", None)
        if ext is not None and len(ext[0]) >= 30:      # robust ends of where the bar went
            red = getattr(self, "_bf_skin", "grey") == "red"
            hist = self.learned.setdefault("bf_ext_hist_red" if red else "bf_ext_hist", [])
            hist.append([round(float(np.percentile(ext[0], 1)), 4),
                         round(float(np.percentile(ext[1], 99)), 4)])
            del hist[:-15]
            if len(hist) >= 5:                         # 2nd most extreme of the last reels
                lo = sorted(h[0] for h in hist)[1]
                hi = sorted(h[1] for h in hist)[-2]
                if hi - lo > 0.5:
                    self.learned["bf_walls_red" if red else "bf_walls"] = [round(lo, 4), round(hi, 4)]
        self._bf_ext = [[], []]
        if self.cfg.get("bf_special") and getattr(self, "bf_sa", None) is None:
            import bf_special
            key = self.cfg.get("bf_special_key", "shift")
            self.bf_sa = bf_special.SpecialAction(
                press=lambda: threading.Thread(target=self.tap, args=(key,), daemon=True).start(),
                lat=self.cfg.get("bf_special_lat", 0.045), log=log)
        if getattr(self, "bf_sa", None) is not None:
            self.bf_sa.reset()

    def read(self, rgb, strict=False):
        r = self._read_main(rgb, strict)
        if r is not None and r.fish is not None and not strict and self._boss_time():
            # boss fights: the normal finders often land on bar / beam edges there; the boss
            # finder's grey fish stick is rarely wrong, so it wins when it sees the fish
            try:
                t, b = self.track_tb
                if t >= 32 and b + 8 <= rgb.shape[0]:
                    f, _, _ = reel_green.read_oath_boss(rgb, t, b, self.cur_w)
                    if f is not None and abs(f - r.fish) > 0.02:
                        r.fish = f
            except Exception:
                log.exception("boss fish check")
        elif (r is not None and r.fish is not None and r.bar_l is not None and not strict
              and _STICK_IN_BAR and "Oath" in (self.rod or "")
              and getattr(self, "track_tb", None) is not None and getattr(self, "reel_t0", None)):
            # regular Oath reels: over pale/snowy scenery the finders sometimes pick a scenery
            # line while the fish (grey stick) is inside the bar. Look for the stick INSIDE the
            # bar only (scenery poles elsewhere can't fool it); if it's there, it wins.
            # Recorded reels 19 Dec: misread frames 318 -> 220, no reel made worse.
            try:
                t, b = self.track_tb
                W = rgb.shape[1]
                x0, x1 = max(int(r.bar_l * W) - 8, 0), min(int(r.bar_r * W) + 8, W)
                if x1 - x0 > 20 and t >= 32 and b + 8 <= rgb.shape[0]:
                    f, _, _ = reel_green.read_oath_boss(rgb[:, x0:x1], t, b, None)
                    if f is not None:
                        f = (x0 + f * (x1 - x0)) / W
                        if abs(f - r.fish) > 0.02:
                            r.fish = f
            except Exception:
                log.exception("stick check")
        return r

    def _boss_time(self):
        return ("Oath" in (self.rod or "") and getattr(self, "track_tb", None) is not None
                and reel_green.STYLE in ("bright", "auto")
                and getattr(self, "reel_t0", None) is not None
                and (time.time() - self.reel_t0 >= 15 or self._boss_fish()))

    def _boss_fish(self):
        """The 'Progress Speed' line says boss: the Olympus bosses are locked at -80..-93%."""
        if not getattr(self, "_dif_fresh", False):
            return False
        dif = getattr(self, "_difficulty", None)
        v = getattr(dif, "value", None)
        return v is not None and v <= -75

    def _read_main(self, rgb, strict=False):
        """Read the reel from the tall strip. Tries the best few track positions (found by
        their straight edges) and keeps the first that reads as a real reel: a solid bar
        of your rod's width + a fish line. strict=True (used before STARTING a reel) also
        needs the progress bar right underneath, so look-alikes (catch messages) don't
        start a reel."""
        if self.cfg["reel_mode"] != "green":
            return read_reel(rgb, self.cfg)
        if getattr(self, "olymp", False):
            return reel_green.read_olympian(rgb)
        if reel_green.STYLE == "blackfairy":
            return self._read_bf(rgb)
        H = self.win["height"] if self.win else 922
        W = self.win["width"] if self.win else 1470
        x0, y0, x1, y1 = self.cfg["reel_rect"]
        eh = (y1 - y0) * H
        # FAST PATH (most frames, ~1 ms): mid-reel the track rarely moves, so read exactly
        # where it was a moment ago; accept only a clean, consistent reading (same bar
        # width give or take, recent) - anything odd falls through to the full search
        tb = getattr(self, "track_tb", None)
        if (not strict and tb is not None and self.cur_w and self.track_row is not None
                and time.time() - self.track_t < 0.25):
            t, b = tb
            if 0 <= t and b <= rgb.shape[0]:
                band = rgb[t + 1:b - 1] if b - t > 6 else rgb[t:b]
                r = reel_green.read_band(band, self.cfg, self.cur_w)
                cb = reel_green.checked_band(band)
                if (r is not None and r.fish is not None
                        and self._w_err(r.bar_r - r.bar_l)[0] <= 0.12 * self.cur_w + 0.01
                        and self._checks_ok(band, cb, r)):
                    self._w_follow(r.bar_r - r.bar_l)
                    self.track_t = time.time()
                    if not strict:
                        reel_green.DECOR.note(band, r, time.time())      # learn fixed decorations
                        reel_green.SCENERY.note(band, r, time.time())    # ...and scenery lines
                    return r
        # the bar's size changes per fish (and shrinks after the first ~2.5 s of a reel),
        # so accept any sensible width and follow THIS reel's bar from frame to frame
        best = None
        cands = list(reel_green.track_rows_edges(rgb, eh, n=6))
        # over a dark background the track's edges are faint and other stripes (ground,
        # hotbar) can outscore it: also always try where the track just was / usually sits
        known = []
        if self.track_row is not None:
            known.append(self.track_row)
        a = self.cfg["reel_search"][0]
        home_row = (self.home_y() - (y0 - a)) * H
        known.append(home_row)
        for c in known:
            for dy in (0, -4, 4):
                t, b = int(c - eh / 2 + dy), int(c + eh / 2 + dy)
                if 0 <= t and b <= rgb.shape[0] and all(abs(t - t2) > 2 for t2, _ in cands):
                    cands.append((t, b))
        for t, b in cands:
            band = rgb[t + 1:b - 1] if b - t > 6 else rgb[t:b]
            r = reel_green.read_band(band, self.cfg, self.cur_w)
            cb = reel_green.checked_band(band)
            if r is None or r.fish is None or not self._checks_ok(band, cb, r):
                continue
            width = r.bar_r - r.bar_l
            if not 0.06 <= width <= 0.75:
                continue
            if strict and not self._progress_under(rgb, (t + b) / 2, H, W):
                continue
            if strict:                       # a new reel sits where reels always sit
                home = self.home_y()
                ty = (y0 - self.cfg["reel_search"][0]) + ((t + b) / 2) / H
                # after missed casts be generous (window resized?); after 3, drop the rule
                # (no catch message can be on screen then, so no look-alikes to fear)
                tol = (self.cfg["home_tol"] if self.track_home is not None
                       and self.fail_streak == 0 else 0.06 if self.fail_streak < 3 else 1.0)
                if abs(ty - home) > tol:
                    continue
            if not strict and self.track_row is not None:
                since = time.time() - self.track_t
                allow = self.cfg["track_jump_px"] + 300 * since
                if since < 0.5 and abs((t + b) / 2 - self.track_row) > allow:
                    continue                               # the track can't teleport mid-reel
            score = 0.0 if self.cur_w is None else self._w_err(width)[0]
            if self.track_row is not None:                 # prefer where the track just was
                score += 0.002 * abs((t + b) / 2 - self.track_row)
            elif _HOME_PREF:                               # ...else where reels usually sit
                score += 0.002 * abs((t + b) / 2 - home_row)
            if best is None or score < best[0]:
                best = (score, r, t, b)
            if self.cur_w is None:
                break                                      # no history: strongest edges win
        if best is not None:
            _, r, t, b = best
            width = r.bar_r - r.bar_l
            self._w_follow(width)
            a = self.cfg["reel_search"][0]
            self.track_y = (y0 - a) + ((t + b) / 2) / H
            self.track_row = (t + b) / 2
            self.track_tb = (t, b)
            self.track_t = time.time()
            if not strict:
                self.reel_ys.append(self.track_y)
                bb = rgb[t + 1:b - 1] if b - t > 6 else rgb[t:b]
                reel_green.DECOR.note(bb, r, time.time())
                reel_green.SCENERY.note(bb, r, time.time())
            return r
        return self._boss_read(rgb, strict)

    def _checks_ok(self, band, cb, r):
        """The solid-bar and track checks. A dim picture can fail them only because it's dark:
        then they're tried once more on its brightness-corrected copy (RG_CHECKNORM)."""
        if self._solid_bar(cb, r) and self._track_ok(cb, r):
            return True
        if not _CHECK_NORM or cb is not band:
            return False
        nb = reel_green._normalised(band)
        return nb is not None and self._solid_bar(nb, r) and self._track_ok(nb, r)

    def _w_err(self, width):
        """How far a read bar width is from this reel's bar. Ruinous Oath's bar widens ~1.5x
        (and turns see-through dark red) while the fish is out of it, then shrinks back: both
        sizes are the same bar. Returns (error, factor the read width is of the base width)."""
        e = abs(width - self.cur_w)
        if _OATH_WIDE and "oath" in (self.rod or "").lower():
            for f in (1.5, 1 / 1.5):
                e2 = abs(width - f * self.cur_w) + 0.01
                if e2 < e:
                    return e2, f
        return e, 1.0

    def _w_follow(self, width):
        """Follow this reel's bar width (in its base size)."""
        if self.cur_w is None:
            self.cur_w = width
            return
        _, f = self._w_err(width)
        self.cur_w = 0.7 * self.cur_w + 0.3 * (width / f)

    def _boss_read(self, rgb, strict):
        """Backup reader for boss / hunt fights with the Oath (Wrath of Olympus): beams,
        flashes, recoloured bars. Only on long reels (> 15 s - normal Oath catches take
        6-10 s), only where the track already was, only when the normal reader failed."""
        if strict or not self._boss_time():
            return None
        t, b = self.track_tb
        if t < 32 or b + 8 > rgb.shape[0]:
            return None
        try:
            fish, l, r = reel_green.read_oath_boss(rgb, t, b, self.cur_w)
        except Exception:
            log.exception("boss reader")
            return None
        if l is None or not 0.04 <= r - l <= 0.75:
            return None
        if not getattr(self, "_boss_said", False):
            self._boss_said = True
            log.info("long reel: using the boss-fight reader as a backup")
        return reel_green.GreenReading(fish, l, r)

    def progress_from_strip(self, rgb):
        """The progress bar is inside the same tall strip, just below the track: read it
        from there (no extra screen grab)."""
        if getattr(self, "olymp", False):
            return None
        if getattr(self, "track_row", None) is None:
            return None
        H = self.win["height"] if self.win else 922
        x0, y0, x1, y1 = self.cfg["reel_rect"]
        px0, py0, px1, py1 = self.cfg["progress_rect"]
        gap = ((py0 + py1) / 2 - (y0 + y1) / 2) * H
        ph = max(int((py1 - py0) * H), 2)
        w = rgb.shape[1]
        c0, c1 = max(int((px0 - x0) / (x1 - x0) * w), 0), int((px1 - x0) / (x1 - x0) * w)

        def top(dy):
            return int(self.track_row + gap + dy) - ph // 2

        def strip(dy):
            yc = int(self.track_row + gap + dy)
            return rgb[max(yc - ph // 2, 0):yc - ph // 2 + ph, c0:c1]

        def ok(dy):
            s = strip(dy)
            if s.shape[0] < 1 or s.shape[1] < 10:
                return 0.0
            sc = reel_green.progress_score(s)
            if sc < 0.8:
                return 0.0
            if not _PROG_FIX:
                return sc
            # it must also stand out from the rows around it (a plain dark strip scores 1.0 above)
            ct = reel_green.progress_contrast(rgb, top(dy), ph, c0, c1)
            return sc * min(1.0, ct / 25.0) if ct >= reel_green.PROG_CONTRAST else 0.0
        # the bar sits a few px higher/lower with some rods: find it, then stick to it
        dy = getattr(self, "prog_dy", None)
        if dy is None or ok(dy) <= 0:
            best = max(_PROG_DYS, key=ok)
            if ok(best) <= 0 and _PROG_DYS_UP:
                best = max(_PROG_DYS_UP, key=ok)
            if ok(best) > 0:
                self.prog_dy = dy = best
            elif _PROG_FIX:
                return None                    # can't see the progress bar right now: unknown, not 0
            elif dy is None:
                dy = 0
        prog = strip(dy)
        if prog.shape[0] < 1 or prog.shape[1] < 10:
            return None
        return reel_green.read_progress(prog)

    def _progress_under(self, rgb, centre_row, H, W):
        x0, y0, x1, y1 = self.cfg["reel_rect"]
        px0, py0, px1, py1 = self.cfg["progress_rect"]
        gap = ((py0 + py1) / 2 - (y0 + y1) / 2) * H
        ph = max(int((py1 - py0) * H), 2)
        w = rgb.shape[1]
        c0 = int((px0 - x0) / (x1 - x0) * w)
        c1 = int((px1 - x0) / (x1 - x0) * w)
        best = False
        for dy in (-2, 0, 2, 4, 6):                             # slack (rods differ a bit)
            yc = int(centre_row + gap + dy)
            prog = rgb[max(yc - ph // 2, 0):yc - ph // 2 + ph, max(c0, 0):c1]
            if prog.shape[0] < 2 or prog.shape[1] < 10:
                continue
            a = prog.astype(np.int16)
            filled = reel_green.progress_pixels(a).mean(axis=0) >= 0.5
            if reel_green.STYLE == "darkheart" and filled.any():
                filled = filled[min(int(np.argmax(filled)), 6):]    # its bar has a thin left border
            k = int(filled.sum())
            if 2 <= k and filled[:k].mean() >= 0.85:
                best = True
        return best

    def nav(self, on):
        if self.cfg["shake_mode"] == "navigation" and on != self.nav_on:
            self.tap("backslash")
            self.nav_on = on

    # -- main loop
    def check_rod(self, full):
        """Read which rod is equipped (background thread); on a change, switch to that
        rod's own learned settings."""
        self.rod_checked = time.time()

        def work():
            try:
                name = rods.equipped(full, self.cfg["rod_key"])
            except Exception:
                return
            if name and name != self.rod:
                self.switch_rod(name)
        threading.Thread(target=work, daemon=True).start()

    def switch_rod(self, name):
        per = self.learned.setdefault("rods", {})
        if self.rod:                                   # keep what was learned for the old rod
            per[self.rod] = {"bar_width": round(self.bar_width, 3),
                             "bar_width_n": min(self.bar_width_n, 1000),
                             "bite_times": [round(x, 2) for x in self.bite_times]}
        elif self.learned.get("rod") and per.get(self.learned["rod"]) is None and self.bar_width_n:
            # what was learned before rods were tracked belongs to the last rod used
            per[self.learned["rod"]] = {"bar_width": round(self.bar_width, 3),
                         "bar_width_n": min(self.bar_width_n, 1000),
                         "bite_times": [round(x, 2) for x in self.bite_times]}
        prof = rods.profile(name)
        mine = per.get(name)
        if mine:
            self.bar_width = mine["bar_width"]
            self.bar_width_n = mine["bar_width_n"]
            self.bite_times = deque(mine.get("bite_times", []), maxlen=20)
        else:
            self.bar_width = prof["bar_width"] if prof else 0.35
            self.bar_width_n = 0
            self.bite_times = deque(maxlen=20)
        old, self.rod, self.rod_profile = self.rod, name, prof
        reel_green.STYLE = self.audit.style_for(name, (prof or {}).get("stats", {}).get("bar_style", "auto"))
        if reel_green.STYLE != (prof or {}).get("stats", {}).get("bar_style", "auto"):
            log.info("reader for %s: '%s' (picked by the reader check)", name, reel_green.STYLE)
        if hasattr(self, "ctrl"):
            self.ctrl = self._make_ctrl()
            log.info("reel controller: %s", type(self.ctrl).__name__)
        self.quick_results.clear()
        log.info("rod: %s%s", rods.describe(prof) if prof else name,
                 f"  (was {old})" if old else "")
        self.learned["rod"] = name
        save_json(LEARNED_PATH, self.learned)

    def watch_system(self):
        """Safeguard: pause if the Mac sleeps (lid shut), the screen locks or turns off, or
        the battery is nearly flat. It stays paused afterwards until you press F6, so it
        never starts clicking while you're logging back in."""
        last, last_m = time.time(), time.monotonic()
        while not self.quit.is_set():
            time.sleep(1.0)
            now, now_m = time.time(), time.monotonic()
            # the monotonic clock stops while the Mac sleeps, the wall clock doesn't; a busy
            # CPU delays this thread but moves both alike, so that alone isn't "asleep"
            gap, slept = now - last, (now - last) - (now_m - last_m)
            why = "Mac was asleep" if gap > 20 and slept > 10 else None
            if gap > 20 and why is None:
                log.info("the Mac was very busy for %.0f s (not asleep) - carrying on", gap)
            last, last_m = now, now_m
            if why is None:
                try:
                    why = system_away()
                except Exception:
                    why = None
            if why and self.active.is_set():
                self.pause(f"safeguard: {why} - F6 to resume")
                self.user_paused = True
                if self.catches or self.lost:
                    self.show_summary = self.summary_text()

    def run(self):
        threading.Thread(target=self.watch_system, daemon=True).start()
        win = find_roblox_window()
        if win:
            try:
                method, res = Screen.pick(self.green_rect(win))
                log.info("screen capture: using %s (%s)", method,
                         ", ".join(f"{k} {v * 1000:.1f} ms" for k, v in res.items()))
            except Exception:
                log.exception("capture benchmark")
        screen = Screen()
        while not self.quit.is_set():
            if not self.active.wait(0.2):
                continue
            hrs = self.cfg["max_hours"]
            if hrs and self.started_at and time.time() - self.started_at > hrs * 3600:
                self.pause(f"max_hours ({hrs}) reached")
                continue
            try:
                self.tick(screen)
                self.errors = 0
            except Exception as e:
                self.release()
                self.errors += 1
                self.set("Error", str(e)[:40])
                log.exception("tick error")
                if self.errors in (3, 10, 30):
                    self.consult(f"the macro hit {self.errors} errors in a row: {e!r}")
                time.sleep(1)

    def tick(self, screen):
        cfg = self.cfg
        win = find_roblox_window()
        if not win:
            self.no_window_since = self.no_window_since or time.time()
            gone = time.time() - self.no_window_since
            self.set("Waiting", f"no Roblox window {int(gone)}s")
            if (cfg["rejoin"] or cfg["ai_can_rejoin"]) and gone > 45:
                self.rejoin("Roblox window gone")
            else:
                self.wait(1.0)
            return
        self.no_window_since = None
        if win != self.win:
            self.reel_region = None
        self.win = win

        if time.time() - self.last_change > cfg["frozen_secs"]:
            log.warning("screen unchanged for %ss", cfg["frozen_secs"])
            self.last_change = time.time()
            if not self.consult("the game picture has not changed for a long time"):
                if cfg["rejoin"]:
                    self.rejoin("screen frozen")
            return

        # ---- look: is the reel minigame up?
        reg = None
        full = None
        now = time.time()
        if now - getattr(self, "_last_full_t", 0) > 1.0 or cfg["shake_mode"] == "click":
            full, scale = screen.grab(win)
            self._last_full_t = now
            self.last_full = full
            self.note_frame(full)
        if cfg["reel_mode"] == "green":
            rect = self.green_rect(win)
            band = screen.grab(rect)[0]
            self.track_row = None                       # fresh: a new reel may look different
            self.cur_w = self.rod_profile["bar_width"] if self.rod_profile else None
            self.olymp = False
            bf = reel_green.STYLE == "blackfairy"
            got = self.read(band, strict=True) is not None
            self._bf_hits = (getattr(self, "_bf_hits", 0) + 1) if (got and bf) else 0
            if got and (not bf or self._bf_hits >= 2):      # Black Fairy: twice in a row
                self._bf_hits = 0
                reg = rect
                self.reel_ys = []
            elif got:
                pass
            elif cfg.get("olymp_reels") and now - getattr(self, "_olymp_t", 0) > 0.2:
                self._olymp_t = now
                orect = self.olymp_rect(win)
                r = reel_green.read_olympian(screen.grab(orect)[0])
                ok = r is not None and r.fish is not None and r.bar_l is not None
                self._olymp_hits = getattr(self, "_olymp_hits", 0) + 1 if ok else 0
                if self._olymp_hits >= 2:            # seen twice in a row: a god fight reel
                    self._olymp_hits = 0
                    self.olymp = True
                    reg = orect
                    log.info("Olympian god-fight reel - reading its special bar")
        else:
            if self.reel_region:
                rgb, _ = screen.grab(self.reel_region)
                if read_reel(rgb, cfg) is not None:
                    reg = self.reel_region
            if reg is None:
                if full is None:
                    full, scale = screen.grab(win)
                self.ignored = [x for x in self.ignored if x[2] > now]
                reg = locate_reel(full, cfg, scale, win, [(a, b) for a, b, _ in self.ignored])
                if reg:
                    self.snapshot(full, scale, reg, "reel")
        if reg:
            self.nav(False)
            self.reel(screen, reg)
            return

        # ---- no reel: cast if idle / timed out, otherwise shake
        now = time.time()
        if self.ai_pending is not None and self.state != "Reeling":
            res, self.ai_pending = self.ai_pending, None
            if self.apply_ai(*res):
                return
        if self.cast_at is None or now - self.cast_at > self.bite_timeout():
            if self.cast_at is not None:
                self.nav(False)
                self.fail_streak += 1
                log.info("no bite (miss streak %d)", self.fail_streak)
                if self.last_cast_quick and self.quick_recast:
                    self.quick_results.append(False)
                    if list(self.quick_results)[-10:].count(False) >= 2:
                        self.quick_recast = False
                        self.quick_off_at = self.catches
                        log.info("quick recasts keep missing - using the slower pause for a while")
                self.last_cast_quick = False
                if not self.recover_from_misses():
                    return
            self.cast(win)
            return
        if full is not None and now - self.rod_checked > (10 if self.rod is None else 120):
            self.check_rod(full)
        elif full is not None and _ROD_WATCH:
            # the rod slot's picture changed (rod swapped in the inventory?): re-read it now,
            # not up to 2 minutes later (meanwhile the wrong rod's reader and learning are used)
            sig = rods.slot_signature(full, cfg["rod_key"])
            old = getattr(self, "_slot_sig", None)
            if sig is not None and old is not None and sig.shape == old.shape \
                    and float(np.abs(sig - old).mean()) > 0.12 and now - self.rod_checked > 3:
                self.check_rod(full)
            if sig is not None:
                self._slot_sig = sig
        if cfg["shake_mode"] == "none":
            self.set("Waiting", f"for bite {now - self.cast_at:4.1f}s")
            # waiting unusually long: keep a picture so a missed reel can be diagnosed
            if (now - self.cast_at > 5 and full is not None and self.wait_pics < 20
                    and now - getattr(self, "_last_wait_pic", 0) > 4):
                self._last_wait_pic = now
                self.wait_pics += 1
                try:
                    from PIL import Image
                    os.makedirs(DEBUG_DIR, exist_ok=True)
                    Image.fromarray(np.ascontiguousarray(full)).convert("RGB").save(
                        os.path.join(DEBUG_DIR, time.strftime("waiting_%H%M%S.jpg")), quality=70)
                except Exception:
                    pass
            self.wait(0.02)                     # just watch closely for the reel
            return
        self.set("Shaking", f"{now - self.cast_at:4.1f}s since cast")
        if cfg["shake_mode"] == "navigation":
            self.nav(True)
            self.tap("enter")
        elif full is not None:
            pt = find_shake_button(full, cfg, scale, win)
            if pt:
                click(*pt)
        self.wait(cfg["shake_interval"])

    def bite_timeout(self):
        """How long to wait for a bite before recasting: learned from your rod's real
        bite times (fast-lure rods recast quickly), capped by shake_timeout."""
        if len(self.bite_times) < 3:
            if self.rod_profile:
                return min(max(2 * self.rod_profile["bite_s"] + 5, 6.0),
                           self.cfg["shake_timeout"])
            return self.cfg["shake_timeout"]
        med = float(np.median(self.bite_times))
        return min(max(4 * med + 2, 6.0), self.cfg["shake_timeout"])

    def _cycle_note(self, bite):
        """Where the time between two reels goes (a log line every 25 reels): the old reel
        lingering on screen, reel end -> cast, and cast -> the next reel (bite + shake)."""
        linger, to_cast = getattr(self, "_cyc_linger", None), getattr(self, "_cyc_cast", None)
        self._cyc_linger = self._cyc_cast = None
        if linger is None or to_cast is None:
            return
        c = self.__dict__.setdefault("_cyc", [])
        c.append((linger, to_cast, bite))
        if len(c) >= 25:
            a = np.median(np.array(c), axis=0)
            log.info("between reels (median of %d): old reel gone after %.2fs, cast %.2fs after "
                     "the reel, bite + shake %.2fs", len(c), a[0], a[1], a[2])
            c.clear()

    def cast_hold_now(self):
        """Cast click length; grows after misses in case the game didn't register the cast."""
        base = self.cfg["cast_hold"]
        return min(base * (1.5 ** min(self.fail_streak, 4)), 1.5)

    def cast(self, win):
        if getattr(self, "_t_reel_end", None) is not None:
            self._cyc_cast = time.time() - self._t_reel_end
            self._t_reel_end = None
        self.last_input = time.time()
        self.set("Casting")
        self.nav(False)
        focus_roblox()
        mouse_move(*self.click_xy(win))
        if not self.wait(0.1):
            return
        self.hold(True)
        ok = self.wait(self.cast_hold_now())
        self.hold(False)
        self.cast_at = time.time() if ok else None

    def recover_from_misses(self):
        """Escalating recovery after casts with no bite. Returns False if the tick should end."""
        cfg, n = self.cfg, self.fail_streak
        if n >= cfg["ai_after_fails"] and (n - cfg["ai_after_fails"]) % 3 == 0:
            if self.consult(f"{n} casts in a row got no bite / no reel minigame"):
                return False
        if cfg["rejoin"] and n >= cfg["rejoin_after_fails"]:
            self.rejoin(f"{n} casts with no bite")
            return False
        if n >= cfg["reequip_after_fails"]:
            log.info("pressing rod key %s", cfg["rod_key"])
            focus_roblox()
            self.tap(cfg["rod_key"])
            return self.wait(0.8)
        return True

    # -- reeling
    # -- self-tuning (self_tune.py): click delay, easy-fish experiments
    def tuner_for(self):
        """This rod's settings tuner (planner only), made on first use."""
        if not self.cfg.get("self_tune", True) or getattr(self, "olymp", False):
            return None
        if not isinstance(self.ctrl, OathMPC):
            return None
        import self_tune
        tuners = self.__dict__.setdefault("_tuners", {})
        rod = self.rod or "?"
        if rod not in tuners:
            fresh = OathMPC({}, self._ctrl_cfg())          # this rod's settings before tuning
            base = {k: float(getattr(fresh, k)) for k in self_tune.KNOBS}
            tuners[rod] = self_tune.Tuner(self.learned, rod, base, log=log)
            md = self.learned.get("machine_delay")
            if md is not None:
                tuners[rod].hint("delay", md - base["delay"])
        return tuners[rod]

    def _tune_apply(self, settings):
        for k, v in settings.items():
            setattr(self.ctrl, k, v)

    def _tune_reel_start(self):
        tu = self.tuner_for()
        if tu is None:
            return None
        import self_tune
        self._tune_apply(tu.settings())             # what it has learned so far
        if not hasattr(self, "_difficulty"):
            self._difficulty = self_tune.Difficulty(catchlog.text_lines, self.learned)
        self._difficulty.reset()
        self._dif_fresh = True                     # this reel's own reading
        return {"tuner": tu, "started": False, "rec": [], "reads_at": [0.15, 0.45, 0.8]}

    def _tune_look(self, tune, el, rgb, r):
        tu, dif = tune["tuner"], self._difficulty
        if tune["reads_at"] and el >= tune["reads_at"][0] and self.can_read_names:
            tune["reads_at"].pop(0)
            dif.feed(rgb)                         # reads the 'Progress Speed' line in a thread
        if not tune["started"]:
            easy = dif.easy()
            if easy is not None or el > 1.3:
                tune["started"] = True
                tune["easy"] = bool(easy)
                self._tune_apply(tu.start(bool(easy), el))
            return
        s = tu.look(el, r.fish, r.bar_l, r.bar_r)
        if s:
            self._tune_apply(s)

    def _tune_reel_end(self, tune):
        import self_tune
        tu = tune["tuner"]
        self._tune_apply(tu.settings())
        if tune.get("started"):
            msg = tu.finish()
            if msg:
                log.info(msg)
        dif = getattr(self, "_difficulty", None)
        if dif is not None and dif.value is not None:
            dif.remember(self.rod)
            log.info("   fish difficulty: %+d%% progress speed%s", dif.value,
                     " (easy: settings test reel)" if tune.get("easy") else "")
        # the click delay on this computer, from this reel's clicks and bar positions
        meter = self_tune.DelayMeter(self.learned, log)
        new = meter.add_reel(tune["rec"], float(self.ctrl.A), float(self.ctrl.k), float(self.ctrl.sign))
        if new is not None:
            tu.hint("delay", new - tu.settings()["delay"])
        save_json(LEARNED_PATH, self.learned)

    def reel(self, screen, reg):
        cfg = self.cfg
        self.set("Reeling")
        if self.cast_at:
            self.bite_times.append(time.time() - self.cast_at)
            self._cycle_note(time.time() - self.cast_at)
        self.ctrl.cfg = self._ctrl_cfg()
        self.ctrl.reset()
        reel_green.DECOR.reset()
        reel_green.SCENERY.reset()
        reel_green.SCENERY.on = "Oath" in (self.rod or "")     # checked on Oath reels only
        self.reel_region = reg
        win = self.win
        bf_big = None                  # Black Fairy: one taller grab = reel strip + its popup
        if reel_green.STYLE == "blackfairy" and not getattr(self, "olymp", False):
            self._bf_reel_start()
            if getattr(self, "bf_sa", None) is not None and win:
                import bf_special
                px0, py0, px1, py1 = bf_special.POPUP_RECT
                top = win["top"] + int(win["height"] * py0)
                if top < reg["top"] and win["left"] + win["width"] * px0 >= reg["left"]:
                    bf_big = {"left": reg["left"], "top": top, "width": reg["width"],
                              "height": reg["top"] + reg["height"] - top}
                    bf_cols = (win["left"] + win["width"] * px0 - reg["left"],
                               win["left"] + win["width"] * px1 - reg["left"])
                    bf_rows = win["height"] * (py1 - py0)
        mouse_move(*self.click_xy(win))
        t0 = last_seen = time.time()
        frame, fixes, saw_bar = 0, 0, False
        unread, diag, last_read = 0, 0, time.time()
        progress, last_fish, odd_t = None, None, None
        jump_to, jump_t = None, 0.0
        prog_hist = deque(maxlen=4000)            # pruned by time where used (2.5 s)
        prog_max = 0.0
        full_t = None          # progress strip suddenly read empty at a high progress: caught?
        cap_s = 0.0
        out_s, out_last = 0.0, None             # time the fish spent outside the bar
        # Ruinous Oath shows its perfect catch: the bar shrinks while it lasts and snaps back
        # to full size when it's lost (the game's own verdict, not our fish reading)
        oath = {"on": self.rod == "Ruinous Oath" and _OATH_TRUTH, "min": 1.0, "shrunk": False,
                "big": 0, "big_t": 0.0, "lost": None, "ws": deque(maxlen=5)}

        prog_reg = self.progress_rect(win) if cfg["reel_mode"] == "green" else None
        rec = self._rec_start()
        self.reel_t0 = t0
        self._dif_fresh = False
        boss_on, boss_broken, dodges, dodging = False, False, 0, False
        fish_seen = 0.0
        n_fish = 0                                 # looks where the fish was read
        fish_first = None
        self._boss_said = False
        tune = self._tune_reel_start()
        self.audit.start(self.rod, cfg.get("reader_audit", True) and cfg["reel_mode"] == "green"
                         and not getattr(self, "olymp", False))
        colors = {"fish_color": [], "bar_color": []}
        hist = deque()                # (time, fish, bar centre) over the last ~1.2 s
        still_t0 = None               # since when nothing has moved (fake-reel check)
        while self.active.is_set():
            ts = time.time()
            if ts - t0 > cfg["reel_timeout"] or self.failsafe():
                break
            tg = time.time()
            if bf_big is not None:
                big, sc = screen.grab(bf_big)
                sh = int(round(reg["height"] * sc))
                rgb = big[-sh:] if big.shape[0] > sh else big
                try:
                    pop = big[:int(bf_rows * sc), int(bf_cols[0] * sc):int(bf_cols[1] * sc)]
                    self.bf_sa.update(pop, tg, hw=win["height"] * sc)
                except Exception:
                    log.exception("Black Fairy special action")
                    bf_big = None
                    pop = None
                # flight recorder: the popup while it's up (and just after a press), at half of
                # normal size, so the file shows where the marker was at each press
                try:
                    if pop is not None and rec is not None and len(rec["pops"]) < 400 and (
                            self.bf_sa.first is not None
                            or (self.bf_sa.press_log and tg - self.bf_sa.press_log[-1][0] < 0.5)):
                        k = max(1, int(round(2 * sc)))
                        rec["pops"].append((round(tg - t0, 4), np.ascontiguousarray(pop[::k, ::k]).copy()))
                        rec["pop_hw"] = win["height"] * sc / k
                except Exception:
                    pass                               # recording must never stop the presses
            else:
                rgb, _ = screen.grab(reg)
            cap_s += time.time() - tg
            r = self.read(rgb)
            now = time.time()
            if r is not None and r.fish is not None and self.audit.on and not boss_on:
                try:                                   # other readers, a few times a second
                    tb_ = self.track_tb
                    if tb_ is not None and tb_[1] - tb_[0] > 6 and tb_[0] >= 0:
                        self.audit.sample(now, rgb[tb_[0] + 1:tb_[1] - 1], cfg, self.cur_w)
                except Exception:
                    self.audit.on = False
            if rec is not None:
                rec["rows"].append((round(now - t0, 4), int(self.holding),
                                    None if r is None or r.fish is None else round(r.fish, 4),
                                    None if r is None or r.bar_l is None else round(r.bar_l, 4),
                                    None if r is None or r.bar_r is None else round(r.bar_r, 4),
                                    None if progress is None else round(progress, 3)))
                if rec.get("god"):
                    if now - t0 >= rec["next_img"] and len(rec["imgs"]) < 360:
                        rec["next_img"] = now - t0 + 0.5
                        rec["imgs"].append((round(now - t0, 4), np.ascontiguousarray(rgb[::2, ::2]).copy()))
                elif now - t0 >= rec["next_img"] and len(rec["imgs"]) < 400:
                    # a picture every ~40 ms (= every 2nd look at 50 looks/s), any screen speed
                    rec["next_img"] = now - t0 + 0.036
                    rec["imgs"].append((round(now - t0, 4), np.ascontiguousarray(rgb).copy()))
                elif len(rec["imgs"]) >= 400 and now - t0 >= rec["next_img"] + 0.56 and len(rec["imgs"]) < 760:
                    rec["next_img"] = now - t0
                    # long reels (bosses, hunts): keep watching, about twice a second
                    rec["imgs"].append((round(now - t0, 4), np.ascontiguousarray(rgb).copy()))
            if cfg["reel_mode"] == "green":
                if r is None:
                    unread += 1
                    if unread % 10 == 1 and diag < 30:
                        diag += 1
                        self._save_band(rgb, "unreadable")
                    if (hasattr(self.ctrl, "coast") and last_fish is not None
                            and now - last_read < cfg["blind_coast"]):
                        # hidden by a popup/effect: steer on the bar model (see OathMPC.coast)
                        self.hold(self.ctrl.coast(now, last_fish))
                    elif now - last_read > cfg["blind_keep"]:
                        self.hold(False)          # blind for a while: stop pushing
                    if full_t is not None and now - last_read > 0.2:
                        prog_max = 1.0            # strip emptied, then the reel went: caught
                        break
                    if now - last_read > cfg["reel_end_grace"]:
                        break                     # reel gone (caught / lost)
                    time.sleep(0.003)
                    continue                      # brief glitch: keep the last input
                last_read = last_seen = self.last_change = now
                pr = self.progress_from_strip(rgb)
                if pr is not None and progress is not None and progress >= 0.6 and pr <= 0.15:
                    # filled up between two looks (caught) - or a misread: the strip covered for
                    # a moment by an effect or a message (19 Dec: 19 of 81 "catches" that ended
                    # at 75-90% were the same fish carrying on, unsteered). Near full it is a
                    # catch; lower down it only counts once the reel (or its fish) goes: the strip
                    # can read empty for seconds on a same-colour background (Glorp's lime fill
                    # over lime grass) while the reel goes on. (A still fish/bar is no sign: both
                    # sit still for 0.4 s on 14% of live looks.)
                    if progress >= 0.9:
                        prog_max = 1.0
                        break
                    full_t = full_t or now
                    pr = None                      # (don't take the empty reading as progress)
                elif pr is not None:
                    full_t = None
                if pr is not None:
                    progress = pr
                    if hasattr(self.ctrl, "progress"):
                        self.ctrl.progress = pr        # some rods flip controls at a progress
                    prog_hist.append((now, progress))
                    prog_max = max(prog_max, pr)
                    if pr >= 0.99:
                        break                      # full bar = caught: stop right away
                # ignore short fish jumps (e.g. the rod's stab effect line)
                # a jump counts once it's seen twice in a row (misreads last one frame), so
                # real teleports cost ~1 frame instead of 4
                if r.fish is None:
                    pass                           # fish hidden this frame (god fights): no jump test
                elif last_fish is not None and abs(r.fish - last_fish) > 0.15:
                    # (in TIME, not frames, so it works the same at 30 or 300+ looks/s:
                    #  confirm after ~12 ms at the new place, never hold an old one > 80 ms)
                    if jump_to is not None and abs(r.fish - jump_to) < 0.05 and now - jump_t >= 0.012:
                        jump_to = None             # confirmed: the fish really moved
                    elif odd_t is None or now - odd_t < 0.08:
                        if odd_t is None:
                            odd_t = now
                        if jump_to is None or abs(r.fish - jump_to) >= 0.05:
                            jump_to, jump_t = r.fish, now
                        r.fish = last_fish
                    else:
                        jump_to = None
                else:
                    odd_t = None
                    jump_to = None
                if r.fish is not None:
                    last_fish = r.fish
            self.frame_time = 0.9 * self.frame_time + 0.1 * (now - ts)
            if self.debug and frame % 15 == 0:
                self._save_debug(rgb, frame)
            frame += 1
            if r is None:
                if now - last_seen > cfg["reel_end_grace"]:
                    break
                self.hold(False)
                time.sleep(0.005)
                continue
            last_seen = self.last_change = now
            if r.bar_l is None or r.fish is None:
                if (boss_on and r.bar_l is not None and last_fish is not None
                        and now - fish_seen < 0.6):
                    # boss fights: fish hidden under an effect but the bar is seen - keep
                    # steering the real bar toward where the fish just was
                    self.hold(self.ctrl.update(now, last_fish, r.bar_l, r.bar_r))
                if full_t is not None and now - max(fish_seen, full_t) > 0.3:
                    prog_max = 1.0                 # strip emptied, then the fish went: caught
                    break
                time.sleep(0.003)
                continue  # bar/fish momentarily hidden: keep the previous input
            fish_seen = now
            fish_first = fish_first or now
            n_fish += 1
            hist.append((now, r.fish, (r.bar_l + r.bar_r) / 2))
            while now - hist[0][0] > 2.5:
                hist.popleft()
            fish_range = max(h[1] for h in hist) - min(h[1] for h in hist)
            bar_range = max(h[2] for h in hist) - min(h[2] for h in hist)
            recent_prog = [p for t_, p in prog_hist if now - t_ < 2.5]
            progressing = len(recent_prog) >= 2 and max(recent_prog) - min(recent_prog) > 0.01
            still = (now - hist[0][0] > 2.4 and fish_range < 0.003 and bar_range < 0.003
                     and not progressing)          # progress moving = it's real, keep going
            if not still:
                still_t0 = None
            elif still_t0 is None:
                still_t0 = hist[0][0]
            # the game itself freezes a real bar at the start of a reel (median 2.3-2.5 s, up to
            # 6.3 s in 1,330 recorded reels): only a longer stillness can mean a fake reel
            if still and now - still_t0 > _FAKE_STILL:
                # nothing has moved for a long time: probe by pressing the mouse briefly.
                # A real catch bar moves; look-alike pixels don't.
                fake = self.probe_is_fake(screen, reg, hist[-1][2], at_right=r.bar_r > 0.97)
                if (fake and cfg["reel_mode"] == "green"
                        and r.bar_l < 0.03 and fixes < len(cfg["click_spots"])):
                    # a real reel whose bar ignores us: the clicks aren't landing
                    fixes += 1
                    self.release()
                    self.spot = (self.spot + 1) % len(cfg["click_spots"])
                    log.warning("bar not responding – the mouse may be over something clickable; "
                                "moving it to spot %s", cfg["click_spots"][self.spot])
                    focus_roblox()
                    mouse_move(*self.click_xy(win))
                    self.ctrl.reset()
                    hist.clear()
                    continue
                if fake:
                    log.warning("fake reel at y=%d – ignoring that spot for 3 min", reg["top"])
                    self.ignored.append((reg["top"], reg["top"] + reg["height"], now + 180))
                    try:
                        full, scale = screen.grab(win)
                        self.snapshot(full, scale, reg, "FAKE")
                    except Exception:
                        pass
                    self.reel_region = None
                    saw_bar = False
                    break
                hist.clear()
                continue
            saw_bar = True
            if oath["on"] and oath["lost"] is None and not boss_on:
                w_ = r.bar_r - r.bar_l
                oath["ws"].append(w_)
                # the smallest width so far, from the median of the last 5 looks: one too-narrow
                # misread would otherwise make the normal width look "snapped back" (tested
                # 2026-12-20 in game_sim: 7 of 60 perfect Oath catches were called lost)
                oath["min"] = min(oath["min"], float(np.median(oath["ws"])) if _OATH_MED else w_)
                if oath["min"] < 0.355:
                    oath["shrunk"] = True
                if oath["shrunk"] and w_ > oath["min"] + 0.06:
                    oath["big"] += 1               # 3 looks in a row: not a one-frame misread
                    if oath["big"] == 1:
                        oath["big_t"] = now
                    # ...and over >= 30 ms, so fast capture on a 120-240 Hz screen (several looks
                    # of the same game frame) can't make one bad frame count 3 times
                    if oath["big"] >= 3 and now - oath["big_t"] >= 0.03:
                        oath["lost"] = now - t0
                else:
                    oath["big"] = 0
            if out_last is not None and not (r.bar_l <= r.fish <= r.bar_r):
                out_s += min(now - out_last, 0.1)
            out_last = now
            if tune is not None:
                try:
                    self._tune_look(tune, now - t0, rgb, r)
                except Exception:
                    log.exception("self-tune")
                    tune = None
                    self._tune_apply(self.tuner_for().settings() if self.tuner_for() else {})
            aim = r.fish
            if boss_on and getattr(self, "track_tb", None) is not None:
                # boss fights: attacks drop down a column ~1 s after a warning - step the bar aside
                try:
                    zones = reel_green.HAZARDS.update(rgb, self.track_tb[0], self.track_tb[1], now)
                    bv = 0.0                        # bar speed over the last ~0.1 s
                    for th, _, bc in reversed(hist):
                        if now - th >= 0.08:
                            bv = ((r.bar_l + r.bar_r) / 2 - bc) / max(now - th, 1e-3)
                            break
                    aim = reel_green.dodge_target(r.fish, r.bar_l, r.bar_r, zones, bar_v=bv,
                                                  acc=getattr(self.ctrl, "A", 1.2),
                                                  delay=getattr(self.ctrl, "delay", 0.135))
                except Exception:
                    log.exception("dodge")
                    boss_on, boss_broken = False, True
                if aim != r.fish and not dodging:
                    dodges += 1
                    if dodges == 1:
                        log.info("boss attack warning: dodging")
                dodging = aim != r.fish
            elif (not boss_on and not boss_broken and "Oath" in (self.rod or "")
                  and (now - t0 > 15 or self._boss_fish())):
                boss_on = True                     # long reel = boss / hunt fight: watch for attacks
                reel_green.HAZARDS.reset()
            self.hold(self.ctrl.update(now, aim, r.bar_l, r.bar_r))
            if tune is not None:
                tune["rec"].append((now - t0, bool(self.holding), r.fish, r.bar_l, r.bar_r))
            if frame % 5 == 0 and r.fish_rgb is not None:
                colors["fish_color"].append(r.fish_rgb)
                colors["bar_color"].append(r.bar_rgb)
            if frame % 5 == 0:
                self.detail = (f"progress {progress:4.0%}  fish {r.fish:.2f}" if progress is not None
                               else f"fish {r.fish:.2f} bar {(r.bar_l + r.bar_r) / 2:.2f}")
            # holding isn't moving the bar -> our input isn't reaching the game
            if self.ctrl.unresponsive() and fixes < len(cfg["click_spots"]) and not progressing:
                fixes += 1
                self.release()
                self.spot = (self.spot + 1) % len(cfg["click_spots"])
                log.warning("bar not responding – the mouse may be over something clickable; "
                            "moving it to spot %s", cfg["click_spots"][self.spot])
                if cfg["shake_mode"] == "navigation":
                    log.warning("bar not responding – toggling UI navigation (fix %d)", fixes)
                    self.tap("backslash")
                    self.nav_on = not self.nav_on
                else:
                    log.warning("bar not responding – refocusing Roblox (fix %d)", fixes)
                focus_roblox()
                mouse_move(*self.click_xy(win))
                self.ctrl.reset()
        self.hold(False)
        if not self.active.is_set():
            return
        if unread:
            log.info("reel: %d frames where the bar couldn't be read (pictures in debug/)", unread)
        if frame > 10:
            el = max(time.time() - t0, 1e-3)
            speed = frame / el
            log.info("reel speed: %.0f looks/s (screen grab %.0f ms, rest %.0f ms per look)",
                     speed, 1000 * cap_s / frame, 1000 * (el - cap_s) / frame)
            self.slow_reels = self.slow_reels + 1 if speed < 35 else 0
            # still slow after the capture re-check (e.g. a 4K screen: 4x the pixels to grab):
            # tell the player, perfects drop below ~35 looks/s
            self.slow_streak = self.slow_streak + 1 if speed < 35 else 0
            if self.slow_streak >= 6:
                if not self.slow_note:
                    log.warning("reels keep being read slowly (%.0f looks/s) - a lower screen "
                                "resolution or closing busy apps would help", speed)
                self.slow_note = f"Screen read slowly ({speed:.0f}/s): lower resolution"
            elif speed >= 40:
                self.slow_note = ""
            if self.slow_reels >= 2:              # capture got slow: re-check which way is fastest
                self.slow_reels = 0
                try:
                    m, res = Screen.pick(reg)
                    log.info("reels were slow - screen capture re-checked: using %s %s", m,
                             {k: f"{v * 1000:.1f} ms" for k, v in res.items()})
                except Exception as ex:
                    log.info("capture re-check failed: %s", ex)
        # the progress bar fades out a moment before the track when a fish is caught,
        # so judge by the best reading in the reel's last second
        if prog_hist:
            end_t = prog_hist[-1][0]
            progress = max(p for t, p in prog_hist if t >= end_t - 1.0)
            if prog_max >= 0.97:
                progress = 1.0                 # it reached full: caught (UI lingers after)
        outcome = ("caught" if progress is None or progress >= 0.6 else "lost")
        # the last reel's picture fades out slowly and can be taken for a new reel: a "reel"
        # that starts right after the last one went and never shows the fish is that, not a
        # lost fish (19 Dec 20:03:58: logged as lost while "You caught a Salmon" was showing)
        gone_at = getattr(self, "_last_reel_gone", None)
        if (saw_bar and gone_at is not None and t0 - gone_at < 2.0
                and (n_fish < 10 or fish_seen - (fish_first or fish_seen) < 0.25)
                and time.time() - t0 < 3.0 and not boss_on):
            log.info("old reel still fading out (taken for a new one) - not counted")
            outcome = "phantom"
        self.reel_t0 = None                # boss helpers only inside a reel
        try:
            new_style = self.audit.finish(prog_hist) if not dodges else None
            if new_style:
                reel_green.STYLE = new_style
                save_json(LEARNED_PATH, self.learned)
        except Exception:
            log.exception("reader check")
        if dodges:
            log.info("   boss fight: stepped aside %d times for attack warnings", dodges)
        try:
            if rec is not None and getattr(self, "bf_sa", None) is not None:
                rec["presses"] = [(round(t - t0, 4), w) for t, w in self.bf_sa.press_log if t >= t0 - 0.1]
        except Exception:
            pass
        self._rec_save(rec, outcome)
        if tune is not None:
            try:
                self._tune_reel_end(tune)
            except Exception:
                log.exception("self-tune")
        dur = time.time() - t0
        if outcome == "lost" and dur < 4 and (progress or 0) < 0.1:
            self.quick_losses += 1
            if self.quick_losses >= 3:
                log.warning("%d reels in a row vanished at once – re-finding the reel", self.quick_losses)
                self.reel_dy = 0.0
                if self.quick_losses % 3 == 0:
                    self.consult("the reel minigame keeps disappearing within a second of appearing; "
                                 "a menu, inventory or popup may be covering the screen")
        elif outcome == "caught":
            self.quick_losses = 0
        if saw_bar and time.time() - t0 > 1.5 and outcome != "phantom":
            try:
                self._rod_learning(outcome)
            except Exception:
                log.exception("rod learning")
        if saw_bar and time.time() - t0 > 1.5 and outcome == "lost":
            self.lost += 1
            log.info("fish LOST (progress ran out at %.0f%%)  (learned: %s)", (progress or 0) * 100,
                     self.ctrl.learned())
            self._history("lost", None)
            why = why_lost(time.time() - t0, out_s, prog_max, boss_on or dodges > 0)
            log.info("   why: %s", why)
            self.set("Lost", why)
            self.learned.update(self.ctrl.learned())
            save_json(LEARNED_PATH, self.learned)
        elif outcome == "phantom":
            self._wait_gone(screen, reg)
        elif saw_bar and time.time() - t0 > 1.5:
            self.catches += 1
            self.fail_streak = 0
            self.last_catch = time.time()
            self.unresponsive_reels = self.unresponsive_reels + 1 if fixes >= 2 else 0
            perfect = out_s < 0.02
            verdict = "PERFECT" if perfect else f"not perfect: fish out of bar {out_s:.2f}s"
            if oath["on"] and not boss_on and (oath["shrunk"] or time.time() - t0 > 3.0):
                perfect = oath["shrunk"] and oath["lost"] is None
                verdict = ("PERFECT" if perfect else
                           f"not perfect: lost at {oath['lost']:.1f}s" if oath["lost"] is not None
                           else "not perfect: lost in the first 2s")
                verdict += f" (Oath bar; fish read out {out_s:.2f}s)"
            self.perfects += perfect
            log.info("CAUGHT #%d in %.1fs (final progress %s) %s", self.catches,
                     time.time() - t0, "?" if progress is None else f"{progress:.0%}", verdict)
            self._history("caught", perfect)
            self.set("Caught", "Perfect!" if perfect else why_not_perfect(oath, out_s, time.time() - t0))
            if self.can_read_names and self.win:
                threading.Thread(target=self._read_catch, args=(dict(self.win),),
                                 daemon=True).start()
            self.learned.update(self.ctrl.learned())
            self.learned["click_spot"] = self.spot
            # the reel slides in at the start and the catch message can be misread at the
            # end: the middle value over the whole reel is where it really sits
            ys, self.reel_ys = self.reel_ys, []
            sy = float(np.median(ys)) if len(ys) >= 10 else None
            if sy is not None:
                h = self.track_home if self.track_home is not None else sy
                self.track_home = round(h + 0.2 * (sy - h), 4)
                self.learned["track_home"] = self.track_home
            self.learned["bar_width"] = round(self.bar_width, 3)
            self.learned["bar_width_n"] = min(self.bar_width_n, 1000)
            self.adapt_colors(colors)
            save_json(LEARNED_PATH, self.learned)
            if self.unresponsive_reels >= 2:
                self.consult("during the last reels, holding the mouse did not move the catch bar")
            self._wait_gone(screen, reg)
        else:
            self.reel_region = None
        if self.last_cast_quick and saw_bar:
            self.quick_results.append(True)          # the quick cast got a bite
        if not self.quick_recast and self.catches - self.quick_off_at >= 50:
            self.quick_recast = True                 # try the fast pace again
            self.quick_results.clear()
        self.cast_at = None
        # after a catch, recast quickly (the old reel is already gone); if quick casts ever
        # stop getting bites, fall back to the slow pause for the rest of the session
        quick = outcome in ("caught", "phantom") and self.quick_recast   # (a phantom follows a catch)
        self.last_cast_quick = quick
        self.wait(cfg["after_catch_delay"] if quick else cfg["loop_delay"])

    def probe_is_fake(self, screen, reg, centre_before, at_right=False):
        """Push the bar and see if it moves. Pushed the way it CAN move: a bar held against the
        right wall can't go further right (19 Dec 20:07:30: a real 32 s Glorp fish, bar pinned
        right with the fish inside it, was thrown away as fake), so there let go instead."""
        self.hold(not at_right)
        time.sleep(0.4 if at_right else 0.2)
        r = self.read(screen.grab(reg)[0])
        self.hold(False)
        if r is None or r.bar_l is None:
            return False                      # it vanished: a real reel that just ended
        return abs((r.bar_l + r.bar_r) / 2 - centre_before) < 0.003

    # -- flight recorder: frame-by-frame log of each reel (for tuning)
    def _rec_start(self):
        if not self.cfg.get("flight_recorder", True):
            return None
        rod = re.sub(r"[^A-Za-z0-9]+", "-", self.rod or "rod")
        god = bool(getattr(self, "olymp", False))
        if god:
            # god fights (Wrath of Olympus) last minutes: keep a half-size picture every 0.5 s
            # for up to 3 min, filed apart so the picture clean-up keeps them
            rod += "-GODFIGHT"
        self._rec_n = getattr(self, "_rec_n", 0) + 1
        return {"rows": [], "imgs": [], "start": time.strftime("%Y%m%d_%H%M%S") + "_" + rod, "n": self._rec_n,
                "god": god, "next_img": 0.0, "pops": [], "t0": time.time()}

    def _wait_gone(self, screen, reg, most=3.0, need=0.0):
        """The finished reel lingers a moment (fading out): wait until it's gone, so it isn't
        taken for a new reel (and casting now would be wasted). Gone = not readable for `need`
        seconds in a row. (0: the first unreadable look. Waiting 0.12 s would cost ~180 s per
        1,500 fish to save the ~3 s two phantom reels wasted; the phantom rule in reel() keeps
        them from being counted anyway.)"""
        t_start = time.time()
        end, since = t_start + most, None
        while time.time() < end and self.active.is_set():
            now = time.time()
            if self.read(screen.grab(reg)[0]) is None:
                since = since or now
                if now - since >= need:
                    break
            else:
                since = None
            time.sleep(0.03)
        self._cyc_linger = time.time() - t_start
        self._t_reel_end = self._last_reel_gone = time.time()

    def _rec_save(self, rec, outcome):
        if rec is None or len(rec["rows"]) < 10:
            return
        if rec["rows"][-1][0] > 60 and "-LONG" not in rec["start"] and "-GODFIGHT" not in rec["start"]:
            rec["start"] += "-LONG"          # boss / hunt reels: filed apart, so the clean-up keeps them
        def work():
            try:
                from PIL import Image
                base = os.path.join(DEBUG_DIR, "reels")
                d = os.path.join(base, f"{rec['start']}_{outcome}")
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, "frames.csv"), "w") as f:
                    f.write("t,hold,fish,bar_l,bar_r,progress\n")
                    for row in rec["rows"]:
                        f.write(",".join("" if v is None else str(v) for v in row) + "\n")
                # stack the band pictures into a few tall strips
                imgs = rec["imgs"]
                with open(os.path.join(d, "bands.csv"), "w") as f:     # time of each band picture
                    f.write("k,t\n" + "".join(f"{k},{t}\n" for k, (t, _) in enumerate(imgs)))
                for k in range(0, len(imgs), 40):
                    chunk = [im for _, im in imgs[k:k + 40]]
                    Image.fromarray(np.vstack(chunk)).save(os.path.join(d, f"bands_{k // 40:02d}.png"))
                # Black Fairy: its Special Action popup pictures and the presses
                pops = [p for p in rec.get("pops", []) if p[1].shape == rec["pops"][0][1].shape]
                if pops:
                    with open(os.path.join(d, "popup.csv"), "w") as f:
                        f.write(f"k,t,hw={rec.get('pop_hw', 0):.1f}\n"
                                + "".join(f"{k},{t}\n" for k, (t, _) in enumerate(pops)))
                    for k in range(0, len(pops), 40):
                        Image.fromarray(np.vstack([im for _, im in pops[k:k + 40]])).save(
                            os.path.join(d, f"popup_{k // 40:02d}.png"))
                if rec.get("presses"):
                    with open(os.path.join(d, "special.csv"), "w") as f:
                        f.write("t,why\n" + "".join(f"{t},{w.replace(',', ' ')}\n" for t, w in rec["presses"]))
                # small frame logs are kept long-term (newest 20000): they let the bar physics be
                # measured for every rod you use, long after the pictures are gone
                arch = os.path.join(DEBUG_DIR, "reels_csv")
                os.makedirs(arch, exist_ok=True)
                import shutil
                shutil.copyfile(os.path.join(d, "frames.csv"),
                                os.path.join(arch, f"{rec['start']}_{outcome}.csv"))
                old_csv = sorted(os.listdir(arch))
                for old in old_csv[:-20000]:
                    os.remove(os.path.join(arch, old))
                # long-term sample (developer setting, off unless config.json sets it): every
                # Nth reel's pictures are copied to a folder of its own, newest K kept, so tests
                # can later cover every fishing spot, not just the latest session
                every, keep_n = int(self.cfg.get("sample_reels_every", 0)), int(self.cfg.get("sample_reels_keep", 100))
                sdir = self.cfg.get("sample_reels_dir")
                if every > 0 and sdir and rec.get("n", 0) % every == 0 and len(rec["imgs"]) >= 40:
                    sdir = os.path.expanduser(sdir)
                    os.makedirs(sdir, exist_ok=True)
                    shutil.copytree(d, os.path.join(sdir, os.path.basename(d)), dirs_exist_ok=True)
                    for old in sorted(os.listdir(sdir))[:-keep_n]:
                        shutil.rmtree(os.path.join(sdir, old), ignore_errors=True)
                # pictures: keep the newest 200 reels, but never fewer than 40 of any one rod
                runs = sorted(os.listdir(base))
                rod_of = lambda n: n.split("_", 2)[2].rsplit("_", 1)[0] if n.count("_") >= 3 else ""
                for old in runs[:-200]:
                    same = [r for r in runs if rod_of(r) == rod_of(old)]
                    if old in same[-40:]:
                        continue
                    shutil.rmtree(os.path.join(base, old), ignore_errors=True)
            except Exception as e:
                log.info("flight recorder save failed: %s", e)
        threading.Thread(target=work, daemon=True).start()

    def _save_band(self, rgb, tag):
        try:
            from PIL import Image
            os.makedirs(DEBUG_DIR, exist_ok=True)
            Image.fromarray(np.ascontiguousarray(rgb)).save(
                os.path.join(DEBUG_DIR, f"{time.strftime('%H%M%S')}_{int(time.time()*1000)%1000:03d}_{tag}.png"))
        except Exception:
            pass

    def snapshot(self, full, scale, reg, tag):
        """Save the frame with the detected reel band outlined (for troubleshooting)."""
        if not self.cfg["snapshots"]:
            return
        try:
            from PIL import Image, ImageDraw
            os.makedirs(DEBUG_DIR, exist_ok=True)
            img = Image.fromarray(np.ascontiguousarray(full))
            y0 = (reg["top"] - self.win["top"]) * scale
            y1 = y0 + reg["height"] * scale
            ImageDraw.Draw(img).rectangle([0, y0, img.width - 1, y1], outline=(255, 0, 0), width=3)
            img.thumbnail((1280, 1280))
            img.save(os.path.join(DEBUG_DIR, f"{time.strftime('%H%M%S')}_{tag}.jpg"), quality=80)
            files = sorted(f for f in os.listdir(DEBUG_DIR) if f.endswith(".jpg"))
            for f in files[:-30]:
                os.remove(os.path.join(DEBUG_DIR, f))
        except Exception as e:
            log.info("snapshot failed: %s", e)

    def adapt_colors(self, colors):
        if not self.cfg["adapt_colors"]:
            return
        for key, samples in colors.items():
            if len(samples) < 5:
                continue
            seen = np.median(np.array(samples), axis=0)
            cur = np.array(self.cfg[key], float)
            new = 0.8 * cur + 0.2 * seen
            base = np.array(self.base_colors[key], float)
            new = np.clip(new, base - 30, base + 30)  # never drift far from the real colour
            self.cfg[key] = [int(round(x)) for x in new]
            self.learned[key] = self.cfg[key]

    # -- recovery
    def consult(self, problem):
        """Ask the AI supervisor what to do. Returns True if it took an action."""
        if not self.brain.can_call() or not self.win:
            return False
        win = self.win
        try:
            full, _ = Screen().grab(win)
        except Exception:
            full = self.last_full
        if full is None:
            return False
        self.set("Thinking", "asking AI…")
        self.release()
        self.nav(False)
        context = (f"Problem: {problem}\nRod hotbar slot: {self.cfg['rod_key']}\n"
                   f"Catches this session: {self.catches}, casts in a row without a bite: "
                   f"{self.fail_streak}, rejoins: {self.rejoins}")
        try:
            from PIL import Image
            os.makedirs(DEBUG_DIR, exist_ok=True)
            Image.fromarray(np.ascontiguousarray(full)).convert("RGB").save(
                os.path.join(DEBUG_DIR, time.strftime("ai_%H%M%S.jpg")), quality=70)
        except Exception:
            pass
        with self.ai_lock:
            res = self.brain.ask(full, context)
        if not res:
            return False
        return self.apply_ai(*res)

    def apply_ai(self, d, iw, ih):
        """Carry out an AI decision. Returns True if it did something."""
        win = self.win
        act = d["action"]
        self.set("AI", f"{d['situation']} → {act}")
        if act == "press_key" and d["key"] in ("escape", "backslash"):
            log.info("AI wanted to press %s - skipped (opens Roblox menus)", d["key"])
            self.wait(15)
        elif act == "press_key" and d["key"] in KEYCODES:
            focus_roblox()
            self.tap(d["key"])
        elif act == "click" and 0 <= d["x"] <= iw and 0 <= d["y"] <= ih:
            focus_roblox()
            click(win["left"] + d["x"] * win["width"] / iw, win["top"] + d["y"] * win["height"] / ih)
        elif act == "rejoin" and (self.cfg["rejoin"] or self.cfg["ai_can_rejoin"]):
            self.rejoin("AI: " + d["situation"])
        elif act == "wait":
            self.wait(15)
        elif act == "pause" and self.cfg["ai_can_pause"]:
            self.pause("AI: needs you – " + d["explanation"][:60])
            return True
        elif act == "pause":
            # never give up while you're away: re-equip the rod and keep trying
            log.warning("AI is unsure (%s) – re-equipping and retrying instead of pausing",
                        d["situation"])
            self.set("Retrying", d["situation"][:30])
            focus_roblox()
            self.tap(self.cfg["rod_key"])
            self.wait(1.0)
        else:
            return False
        self.cast_at = None
        self.wait(1.0)
        return True

    def rejoin(self, why):
        cfg = self.cfg
        self.rejoins += 1
        log.warning("rejoining (#%d): %s", self.rejoins, why)
        self.set("Rejoining", why[:30])
        self.release()
        platform_io.quit_roblox()
        if not self.wait(3):
            return
        platform_io.launch_place(cfg["place_id"])
        self.set("Rejoining", "loading game…")
        if not self.wait(cfg["rejoin_load_secs"]):
            return
        focus_roblox()
        win = find_roblox_window()
        if win:
            click(win["left"] + win["width"] / 2, win["top"] + win["height"] / 2)
        self.wait(1)
        self.tap(cfg["rod_key"])
        self.wait(1)
        self.reel_region = None
        self.cast_at = None
        self.nav_on = False
        self.fail_streak = 0
        self.last_change = time.time()
        self.no_window_since = None

    def _save_debug(self, rgb, frame):
        try:
            from PIL import Image
        except ImportError:
            return
        os.makedirs(DEBUG_DIR, exist_ok=True)
        Image.fromarray(np.ascontiguousarray(rgb)).save(
            os.path.join(DEBUG_DIR, f"reel_{int(time.time())}_{frame}.png"))


# ----------------------------------------------------------------------------- hotkeys
def start_hotkeys(macro):
    def on_key(name):
        if name == "F6":
            macro.toggle()
        elif name == "F7":
            macro.stop()
        elif name == "F8":
            macro.toggle_teach()

    def on_click(down):
        if macro.teaching.is_set():
            macro.teach_clicks.append((time.time(), int(down)))

    if not platform_io.start_input_listener(on_key, on_click):
        macro.hotkeys_ok = False
        log.warning("hotkeys unavailable – %s; use the overlay buttons meanwhile",
                    platform_io.HOTKEY_HELP)


# ----------------------------------------------------------------------------- overlay
STATE_COLORS = {
    "Paused": "#8a8f98", "Waiting": "#e0b341", "Casting": "#4aa8ff", "Shaking": "#c77dff",
    "Reeling": "#3ddc84", "Caught": "#ffd166", "Error": "#ff5c5c", "Rejoining": "#ff8c42",
    "Thinking": "#5ce1e6", "AI": "#5ce1e6", "Teaching": "#ff4fa3", "Lost": "#ff8c42",
}
BG = "#15171c"
SANS = "Helvetica" if sys.platform == "darwin" else "DejaVu Sans"
MONO = "Menlo" if sys.platform == "darwin" else "DejaVu Sans Mono"


def fmt_dur(secs):
    secs = int(secs)
    return f"{secs // 3600}:{secs // 60 % 60:02}:{secs % 60:02}"


class Overlay:
    def __init__(self, macro):
        self.m = macro
        r = self.root = tk.Tk()
        r.title("Fisch Macro")
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-alpha", 0.9)
        r.configure(bg=BG)
        r.geometry("+16+40")
        f = tk.Frame(r, bg=BG, padx=10, pady=8)
        f.pack()
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x")
        self.dot = tk.Canvas(top, width=12, height=12, bg=BG, highlightthickness=0)
        self.dot_id = self.dot.create_oval(1, 1, 11, 11, fill="#8a8f98", outline="")
        self.dot.pack(side="left", padx=(0, 6))
        self.state = tk.Label(top, text="Paused", fg="white", bg=BG, font=(SANS, 13, "bold"))
        self.state.pack(side="left")
        tk.Label(top, text="  🎣 Fisch", fg="#6c7280", bg=BG, font=(SANS, 11)).pack(side="right")
        mono = (MONO, 10)
        self.lines = []
        for color in ("#b9bec8", "#b9bec8", "#7d8390", "#7d8390"):
            lab = tk.Label(f, fg=color, bg=BG, font=mono, anchor="w", width=32)
            lab.pack(fill="x")
            self.lines.append(lab)
        btns = tk.Frame(f, bg=BG)
        btns.pack(fill="x", pady=(6, 0))
        self.toggle_btn = tk.Button(btns, text="Start (F6)", command=self.m.toggle,
                                    highlightbackground=BG)
        self.toggle_btn.pack(side="left")
        tk.Button(btns, text="Teach (F8)", command=self.m.toggle_teach,
                  highlightbackground=BG).pack(side="left", padx=4)
        tk.Button(btns, text="Quit (F7)", command=self.m.stop,
                  highlightbackground=BG).pack(side="right")
        for w in [f, top, self.state] + self.lines:
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._drag)
        self.pulse = 0
        self.tick()

    def popup(self, text, final=False):
        """Small window with what was caught. final=True: closing it quits."""
        old = getattr(self, "pop", None)
        if old is not None:
            try:
                old.destroy()
            except tk.TclError:
                pass
        w = self.pop = tk.Toplevel(self.root)
        w.title("Fisch Macro – catches")
        w.attributes("-topmost", True)
        w.configure(bg=BG)
        x, y = self.root.winfo_x(), self.root.winfo_y() + self.root.winfo_height() + 8
        w.geometry(f"+{x}+{y}")
        tk.Label(w, text="Session finished" if final else "This session so far",
                 fg="white", bg=BG, font=(SANS, 13, "bold")).pack(anchor="w", padx=12,
                                                                         pady=(10, 4))
        lines = text.count("\n") + 1
        box = tk.Text(w, width=46, height=min(max(lines, 3), 22), bg=BG, fg="#d6dae2",
                      font=(MONO, 11), relief="flat", highlightthickness=0, wrap="none")
        box.insert("1.0", text)
        box.config(state="disabled")
        box.pack(padx=12)
        close = self.root.destroy if final else w.destroy
        tk.Button(w, text="Close" if not final else "Close & quit", command=close,
                  highlightbackground=BG).pack(anchor="e", padx=12, pady=10)
        w.protocol("WM_DELETE_WINDOW", close)
        if final:
            self.root.withdraw()

    def _start_drag(self, e):
        self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def _drag(self, e):
        self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def tick(self):
        m = self.m
        if m.quit.is_set():
            if (m.catches or m.lost) and not getattr(self, "final", False):
                self.final = True
                log.info("session summary:\n%s", m.summary_text())
                self.popup(m.summary_text(), final=True)   # closing it closes the macro
                return
            if not getattr(self, "final", False):
                self.root.destroy()
            return
        if m.show_summary:
            text, m.show_summary = m.show_summary, None
            self.popup(text)
        color = STATE_COLORS.get(m.state, "#ffffff")
        self.pulse = (self.pulse + 1) % 20
        if (m.active.is_set() or m.teaching.is_set()) and self.pulse >= 10:
            color = "#2a2d35"
        self.dot.itemconfig(self.dot_id, fill=color)
        self.state.config(text=m.state)
        up = time.time() - m.started_at if m.started_at else 0
        ago = f"{int((time.time() - m.last_catch) // 60)}m ago" if m.last_catch else "—"
        rate = f"{m.catches / (up / 3600):.0f}/h" if up > 300 else "—/h"
        p = m.ctrl.learned()
        ctl = (f"pro tap d{p.get('delay', 0):.2f}" if "acc_hold" not in p
               else f"bar +{p['acc_hold']:.1f}/{p['acc_release']:.1f}")
        texts = [
            (m.detail or "")[:32] if m.hotkeys_ok else "hotkeys off: use buttons",
            f"caught {m.catches:<4} lost {m.lost:<3} perfect {m.perfects / m.catches if m.catches else 0:.0%}",
            f"last {ago:<8} {rate:<6} miss {m.fail_streak} rj {m.rejoins}",
            f"{(m.rod or 'rod: reading...')[:18]:<18} AI {'off' if m.brain.status.startswith('off') else 'on'}",
        ]
        for lab, t in zip(self.lines, texts):
            lab.config(text=t)
        self.toggle_btn.config(text="Pause (F6)" if m.active.is_set() else "Start (F6)")
        self.root.after(50, self.tick)


# ----------------------------------------------------------------------------- tools
def pick_mode():
    import mss
    print("Hover over a colour; Ctrl+C to stop.")
    with mss.mss() as sct:
        while True:
            x, y = mouse_pos()
            img = np.asarray(sct.grab({"left": int(x), "top": int(y), "width": 1, "height": 1}))
            b, g, r = img[0, 0, :3]
            print(f"\r({int(x):5},{int(y):5})  RGB = [{r:3}, {g:3}, {b:3}]   ", end="", flush=True)
            time.sleep(0.15)


def calibrate():
    """Re-measure the reel track position from the newest teach-mode recording."""
    import glob
    from PIL import Image
    runs = sorted(glob.glob(os.path.join(HERE, "teach", "*")))
    if not runs:
        print("No teach recording found. Press F8 in the macro and catch 2-3 fish first.")
        return
    cfg = load_config()
    frames = [np.asarray(Image.open(f).convert("RGB"))
              for f in sorted(glob.glob(os.path.join(runs[-1], "*.png")))]
    rect = reel_green.calibrate(frames, cfg)
    if rect is None:
        print("Couldn't find the reel in", runs[-1], "- make sure you reeled in at least one fish.")
        return
    cfg["reel_rect"] = [round(v, 4) for v in rect]
    save_json(CONFIG_PATH, cfg)
    print("Saved reel position:", cfg["reel_rect"])


def doctor():
    """Self-test: checks every part on this computer and says what to fix."""
    import importlib
    import platform
    lines, bad = [], 0

    def say(ok, what, fix=""):
        nonlocal bad
        mark = "OK  " if ok else ("WARN" if ok is None else "FAIL")
        bad += ok is False
        lines.append(f"[{mark}] {what}" + (f"\n         -> {fix}" if fix and not ok else ""))
        print(lines[-1], flush=True)

    env = os.environ.get
    lines.append(f"Fisch macro self-test  {time.strftime('%Y-%m-%d %H:%M')}")
    lines.append(f"system: {platform.platform()} | python {platform.python_version()}")
    if sys.platform != "darwin":
        lines.append(f"session: {env('XDG_SESSION_TYPE', '?')} | desktop: "
                     f"{env('XDG_CURRENT_DESKTOP', '?')} | DISPLAY={env('DISPLAY', '-')} "
                     f"WAYLAND_DISPLAY={env('WAYLAND_DISPLAY', '-')}"
                     + (" | Hyprland" if env("HYPRLAND_INSTANCE_SIGNATURE") else "")
                     + (" | Sway" if env("SWAYSOCK") else ""))
    print("\n".join(lines), flush=True)
    linux = sys.platform != "darwin"
    mods = ["numpy", "mss", "PIL"] + (["evdev", "Xlib"] if linux else ["Quartz", "Vision"])
    for mname in mods:
        try:
            importlib.import_module(mname)
            say(True, f"python package {mname}")
        except Exception as ex:
            say(False, f"python package {mname}: {ex}",
                "Arch: sudo pacman -S python-evdev python-xlib, then delete the .venv folder "
                "and run ./run-linux.sh again" if linux else "delete .venv and start again")
    say(tk is not None, "status window (tkinter)", "Arch: sudo pacman -S tk")
    if linux and env("XDG_SESSION_TYPE") == "wayland" and not (
            env("HYPRLAND_INSTANCE_SIGNATURE") or env("SWAYSOCK")):
        say(False, "Wayland on GNOME/KDE: the macro can't see or find windows there",
            "log out and pick an X11 session at the login screen (KDE: 'Plasma (X11)', "
            "install it with: sudo pacman -S plasma-x11-session)")

    # game window
    cfg = load_config()
    if cfg.get("window_rect") and hasattr(platform_io, "set_window_override"):
        platform_io.set_window_override(cfg["window_rect"])
    win = None
    try:
        win = find_roblox_window()
    except Exception as ex:
        lines.append(f"         window search error: {ex}")
    say(win is not None, f"game window found: {win}",
        "open Roblox (Sober) with Fisch first. If it is open: set it by hand in config.json, "
        '"window_rect": [x, y, width, height]')
    if win is None and linux:
        try:
            names = [f"{n} [{c}]" for _, _, n, c in platform_io._xlib_windows()][:15]
            lines.append("         windows seen: " + "; ".join(names))
            print(lines[-1])
        except Exception:
            pass

    # screen capture
    region = win or {"left": 0, "top": 0, "width": 800, "height": 600}
    try:
        method, res = Screen.pick(region, n=5)
        img, _ = Screen().grab(region)
        from vision import looks_blank
        blank = looks_blank(img)
        os.makedirs(DEBUG_DIR, exist_ok=True)
        from PIL import Image
        pic = os.path.join(DEBUG_DIR, "doctor_view.png")
        Image.fromarray(np.ascontiguousarray(img)).save(pic)
        speed = {k: f"{v * 1000:.0f} ms" for k, v in res.items()}
        say(not blank and bool(res), f"screen capture: {method} {speed} (picture: {pic})",
            "the picture is black/empty: on Wayland use Hyprland/Sway with 'grim' installed "
            "(sudo pacman -S grim), or log in to an X11 session"
            if linux else "allow Terminal under Privacy & Security -> Screen Recording")
    except Exception as ex:
        say(False, f"screen capture failed: {ex}",
            "log in to an X11 session, or on Hyprland/Sway: sudo pacman -S grim"
            if linux else "allow Screen Recording for Terminal")

    # mouse control
    if linux:
        try:
            platform_io._dev()
            say(True, "virtual mouse (/dev/uinput)")
        except SystemExit as ex:
            say(False, f"virtual mouse: {ex}",
                "run the 'Permissions' commands in README-linux.md, then log out and back in")
        except Exception as ex:
            say(False, f"virtual mouse: {ex}", "see README-linux.md -> Permissions")
        if env("DISPLAY") and win:
            try:
                cx, cy = win["left"] + win["width"] // 2, win["top"] + win["height"] // 2
                mouse_move(cx, cy)
                time.sleep(0.4)
                px, py = mouse_pos()
                ok = abs(px - cx) < 25 and abs(py - cy) < 25
                say(ok, f"mouse lands where aimed: aimed ({cx},{cy}), got ({px:.0f},{py:.0f})",
                    "clicks miss: tell whoever sent you this (send doctor.txt)")
            except Exception as ex:
                say(None, f"couldn't check mouse position: {ex}")

    # hotkeys
    ok = platform_io.start_input_listener(lambda k: None, lambda d: None)
    say(ok, "F6/F7/F8 hotkeys", platform_io.HOTKEY_HELP + " (the window's buttons work anyway)")
    # fish names, AI
    say(catchlog.available() or None, "reading fish names / XP",
        "optional: sudo pacman -S tesseract tesseract-data-eng" if linux else "")
    try:
        import urllib.request
        urllib.request.urlopen(cfg["ollama_url"].rstrip("/") + "/api/tags", timeout=2)
        say(True, "Ollama AI helper")
    except Exception:
        say(None, "Ollama AI helper not running (optional, the macro works without it)")

    lines.append("")
    lines.append("All good - open Fisch, rod in slot 3, start the macro and press F6."
                 if not bad else f"{bad} problem(s) - fix the FAIL lines above (the -> tells how).")
    print(lines[-1])
    with open(os.path.join(HERE, "doctor.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("Saved to doctor.txt - send that file (and debug/doctor_view.png) if you need help.")


def _self_update():
    """At start-up, however the macro was started (app, Start command, run.sh, Linux): if a newer
    version is offered, install it (settings kept) and restart on it. Copies without an update
    address (a developer's own folder) skip this. Never stops the macro from starting."""
    try:
        import update
        if not (load_config().get("update_url") or "").startswith("https://"):
            return
        info = update.check(timeout=5)
        if not info:
            return
        name = info.get("name") or info.get("version")
        log.info("update available: %s (you have %s) - installing", name, update.version_name())
        ok, msg = update.install(info)
        log.info("update: %s", msg)
        update._notify(f"Updated to {name}. Your settings are kept." if ok else f"Couldn't update: {msg}")
        if ok:
            args = [a for a in sys.argv if a != "--no-update"] + ["--no-update"]
            os.execv(sys.executable, [sys.executable] + args)      # start again on the new files
    except Exception as ex:
        try:
            log.info("update check skipped: %s", ex)
        except Exception:
            pass


def main():
    global _LIVE
    _LIVE = True                      # the real app (history.csv is written only then)
    if "--doctor" in sys.argv:
        doctor()
        return
    if tk is None:
        print("The status window needs tkinter. Arch: sudo pacman -S tk   (macOS: reinstall "
              "Python from python.org)")
        return
    if "--calibrate" in sys.argv:
        calibrate()
        return
    if "--pick" in sys.argv:
        try:
            pick_mode()
        except KeyboardInterrupt:
            print()
        return
    setup_logging()
    if "--no-update" not in sys.argv:
        _self_update()
    cfg = load_config()
    if cfg.get("window_rect") and hasattr(platform_io, "set_window_override"):
        platform_io.set_window_override(cfg["window_rect"])
    caf = platform_io.keep_awake(os.getpid())
    macro = Macro(cfg, debug="--debug" in sys.argv)
    try:
        import ui as ui_v2                  # the newer status card (ui.py); old one as a fallback
        ui = ui_v2.Overlay(macro)
    except Exception:
        log.exception("new status window failed - using the classic one")
        ui = Overlay(macro)
    start_hotkeys(macro)
    try:                                  # the window is up: a fresh update works on this Mac
        import update
        ui.root.after(3000, update.trial_ok)
    except Exception:
        pass
    threading.Thread(target=macro.run, daemon=True).start()
    log.info("ready – AI supervisor: %s – press F6 to start", macro.brain.status)
    if "--start" in sys.argv:            # restart without anyone at the keyboard
        def autostart():
            time.sleep(3)
            if not macro.active.is_set():
                log.info("starting by itself (--start)")
                macro.toggle()
        threading.Thread(target=autostart, daemon=True).start()
    try:
        ui.root.mainloop()
    finally:
        macro.stop()
        if caf:
            caf.terminate()
        log.info("quit – %d catches", macro.catches)


if __name__ == "__main__":
    main()
