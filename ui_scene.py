"""A small cosy fishing scene for the status window.

A stick figure in a bucket hat fishes from a little dock with a cat and a bucket. The sky follows
the real clock (dawn, day, golden evening, starry night), the dock lantern glows after dark,
fireflies come out at night and leaves drift down. The scene follows the macro: it casts, the
bobber shakes on a bite, a fish is hooked and reeled in, then jumps into the figure's hands and
goes in the bucket (a GOLD fish with sparkles for a perfect catch). On a lost fish the line snaps
and the fish swims off.

It only LOOKS at macro.state / catches / perfects / lost and never touches fishing. It's cheap:
about 60 canvas items moved 25 times a second; the sky colours change once every 20 s.

    Scene(parent, macro, bg=...).frame.pack(...)
    python ui_scene.py [hour]     demo with a pretend macro (hour = 0-24 to see that sky)
"""
import math
import random
import time
import tkinter as tk

GOLD = "#ffd36b"
CREAM = "#f6ead8"
FISH_COLS = ("#f39a6b", "#86d3c4", "#e49ad7", "#f2cf72", "#9ab8f0")
ROUND = "Arial Rounded MT Bold"

# sky keyframes: hour -> (top colour, horizon colour)
SKY = [(0.0, "#0d1330", "#1f2550"), (5.0, "#131a3c", "#3b3562"), (6.5, "#45437a", "#f2a88c"),
       (8.0, "#79aee0", "#d6ebf5"), (12.0, "#64a1dc", "#c6e3f2"), (16.5, "#7aa3d2", "#f5d3a4"),
       (18.5, "#54447e", "#f39a6b"), (20.0, "#2a2352", "#7a4f7d"), (21.5, "#121739", "#2b2c58"),
       (24.0, "#0d1330", "#1f2550")]


def _hex(c):
    return [int(c[i:i + 2], 16) for i in (1, 3, 5)]


def _mix(a, b, k):
    k = min(max(k, 0.0), 1.0)
    a, b = _hex(a), _hex(b)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * k) for x, y in zip(a, b))


def sky_at(hour):
    for (h0, t0, b0), (h1, t1, b1) in zip(SKY, SKY[1:]):
        if h0 <= hour <= h1:
            k = (hour - h0) / (h1 - h0)
            return _mix(t0, t1, k), _mix(b0, b1, k)
    return SKY[0][1], SKY[0][2]


def night_at(hour):
    """0 in full day, 1 in full night."""
    if 7.5 <= hour <= 17.5:
        return 0.0
    if 5.0 <= hour < 7.5:
        return (7.5 - hour) / 2.5
    if 17.5 < hour < 21.0:
        return (hour - 17.5) / 3.5
    return 1.0


class Scene:
    W, H = 316, 132
    WY = 90                      # water surface
    FPS = 25

    def __init__(self, parent, macro, bg="#241c1a", hour=None):
        self.m, self.bg, self.hour_fixed = macro, bg, hour
        self.frame = tk.Frame(parent, bg=bg)
        c = self.c = tk.Canvas(self.frame, width=self.W, height=self.H, bg=bg, highlightthickness=0, bd=0)
        c.pack()
        W, H, wy = self.W, self.H, self.WY
        rnd = self.rnd = random.Random(7)
        # --- sky, sun / moon, stars, clouds
        self.sky = [c.create_rectangle(0, i * wy / 30, W, (i + 1) * wy / 30 + 1, outline="") for i in range(30)]
        self.stars = [(c.create_text(rnd.uniform(8, W - 8), rnd.uniform(4, wy * 0.55), text="·",
                                     font=("Helvetica", rnd.choice((9, 11, 13)))), rnd.uniform(0, 6))
                      for _ in range(16)]
        self.sun_glow = c.create_oval(0, 0, 0, 0, outline="")
        self.sun = c.create_oval(0, 0, 0, 0, outline="")
        self.moon_cut = c.create_oval(0, 0, 0, 0, outline="")
        self.clouds = []
        for _ in range(3):
            parts = [c.create_oval(0, 0, 0, 0, outline="") for _ in range(3)]
            self.clouds.append({"parts": parts, "x": rnd.uniform(0, W), "y": rnd.uniform(10, 34),
                                "s": rnd.uniform(0.8, 1.3), "v": rnd.uniform(2, 5)})
        # --- far hills + pine trees on the right
        self.hill1 = c.create_polygon(self._hill(wy, 18, 0.018, 1.3), outline="", smooth=True)
        self.hill2 = c.create_polygon(self._hill(wy, 11, 0.031, 4.1), outline="", smooth=True)
        self.trees = []
        for x, h in ((W - 58, 26), (W - 44, 34), (W - 30, 29), (W - 16, 38), (W - 4, 31)):
            self.trees.append(c.create_polygon(x, wy - h, x - 9, wy + 1, x + 9, wy + 1, outline=""))
        # --- water, shimmer, sun glints
        self.water = c.create_rectangle(0, wy, W, H, outline="")
        self.water2 = c.create_rectangle(0, H - 16, W, H, outline="")
        self.wave = c.create_line(0, wy, W, wy, width=2, smooth=True)
        self.shimmer = [c.create_line(0, 0, 0, 0, width=1) for _ in range(6)]
        self.glints = [c.create_line(0, 0, 0, 0, width=2, capstyle="round") for _ in range(4)]
        # --- lantern glow (behind the dock)
        self.lx, self.ly = 86, wy - 30
        self.glow = [c.create_oval(0, 0, 0, 0, outline="") for _ in range(4)]
        self.glow.reverse()                       # biggest first, so the small bright one is on top
        # --- dock, posts, lantern
        c.create_rectangle(0, wy - 7, 92, wy - 2, fill="#7a5433", outline="")
        c.create_line(0, wy - 7, 92, wy - 7, fill="#9b6d44")
        for x in (6, 40, 76):
            c.create_rectangle(x, wy - 2, x + 5, wy + 16, fill="#4f3520", outline="")
        c.create_rectangle(self.lx - 1, self.ly + 6, self.lx + 1, wy - 7, fill="#4f3520", outline="")
        c.create_line(self.lx - 1, self.ly + 6, self.lx + 5, self.ly + 6, fill="#4f3520", width=2)
        self.lamp = c.create_rectangle(self.lx + 1, self.ly + 6, self.lx + 9, self.ly + 16, outline="#3a2a1c")
        c.create_line(self.lx, self.ly + 5, self.lx + 10, self.ly + 5, fill="#3a2a1c", width=2)
        # --- cat (sits at the dock's left end)
        self.cat_x, self.cat_y = 15, wy - 7
        self.cat_tail = c.create_line(0, 0, 0, 0, 0, 0, 0, 0, width=3, smooth=True, capstyle="round")
        self.cat_body = c.create_oval(0, 0, 0, 0, outline="")
        self.cat_head = c.create_oval(0, 0, 0, 0, outline="")
        self.cat_ears = c.create_polygon(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, outline="")
        self.cat_eyes = [c.create_oval(0, 0, 0, 0, outline="", fill="#f6d36b") for _ in range(2)]
        # --- bucket (caught fish go in here)
        self.bx0 = 58
        self.bucket_fish = [c.create_polygon(0, 0, 0, 0, 0, 0, outline="", fill=FISH_COLS[i]) for i in range(3)]
        c.create_polygon(self.bx0, wy - 19, self.bx0 + 13, wy - 19, self.bx0 + 11, wy - 7,
                         self.bx0 + 2, wy - 7, fill="#8fa3b5", outline="#5d6f80")
        c.create_line(self.bx0, wy - 19, self.bx0 + 13, wy - 19, fill="#c3d2de", width=2)
        # --- the angler
        self.fx, self.fy = 38, wy - 7
        self.ink_items = []

        def mk(*a, **k):
            self.ink_items.append(c.create_line(*a, **k))
            return self.ink_items[-1]
        self.legs = mk(0, 0, 0, 0, 0, 0, width=2, capstyle="round")
        self.body = mk(0, 0, 0, 0, width=2, capstyle="round")
        self.arm_back = mk(0, 0, 0, 0, width=2, capstyle="round")
        self.arm_rod = mk(0, 0, 0, 0, width=2, capstyle="round")
        self.head = c.create_oval(0, 0, 0, 0, width=2)
        self.hat = c.create_polygon(0, 0, 0, 0, 0, 0, 0, 0, fill="#d9774f", outline="")
        self.hat_brim = c.create_line(0, 0, 0, 0, fill="#b85f3c", width=2, capstyle="round")
        self.rod = c.create_line(0, 0, 0, 0, fill="#c99a5e", width=2, capstyle="round")
        self.line = c.create_line(0, 0, 0, 0, fill="#d9dde3", width=1, smooth=True)
        self.hook_line = c.create_line(0, 0, 0, 0, fill="#d9dde3", width=1)
        self.hook = c.create_arc(0, 0, 0, 0, start=180, extent=200, style="arc", outline="#d9dde3", width=1)
        self.bob_top = c.create_arc(0, 0, 0, 0, start=0, extent=180, fill="#e85b4f", outline="")
        self.bob_bot = c.create_arc(0, 0, 0, 0, start=180, extent=180, fill="#fbf6ee", outline="")
        self.ripple = c.create_oval(0, 0, 0, 0)
        self.mark = c.create_text(0, 0, text="", font=(ROUND, 12))
        # --- fish, bubbles, sparkles, fireflies, leaves
        self.fish = [self._new_fish(i) for i in range(4)]
        self.bubbles, self.fx_items, self.leaves = [], [], []
        self.flies = [{"it": c.create_oval(0, 0, 0, 0, outline="", fill="#fbf2a8"),
                       "x": rnd.uniform(10, W - 20), "y": rnd.uniform(wy - 40, wy - 8),
                       "p": rnd.uniform(0, 6), "v": rnd.uniform(0.6, 1.4)} for _ in range(6)]
        self.next_leaf = time.time() + 3
        self._corners = self._round_corners(10)    # drawn last, kept on top
        # state
        self.t0 = time.time()
        self.state, self.state_t = None, time.time()
        self.bobber_x = 210.0
        self.anim = None
        self.seen = (getattr(macro, "catches", 0), getattr(macro, "lost", 0), getattr(macro, "perfects", 0))
        self.in_bucket = min(self.seen[0], 3)
        self.sky_t = 0
        self.night = 0.0
        self.alive, self.paused = True, False
        self._sky()
        self._loop()

    # ------------------------------------------------------------------ building bits
    def _hill(self, wy, h, f, ph):
        pts = [0, wy + 1]
        for x in range(0, self.W + 20, 20):
            pts += [x, wy - h * (0.55 + 0.45 * math.sin(x * f + ph))]
        return pts + [self.W, wy + 1]

    def _round_corners(self, r):
        c, W, H, bg = self.c, self.W, self.H, self.bg
        out = []
        for cx, cy, sx, sy in ((0, 0, 1, 1), (W, 0, -1, 1), (0, H, 1, -1), (W, H, -1, -1)):
            pts = [cx, cy]
            for k in range(0, 91, 10):
                a = math.radians(k)
                pts += [cx + sx * (r - r * math.cos(a)), cy + sy * (r - r * math.sin(a))]
            out.append(c.create_polygon(pts + [cx, cy], fill=bg, outline=""))
        return out

    def _new_fish(self, i):
        c = self.c
        col = FISH_COLS[i % len(FISH_COLS)]
        return {"body": c.create_oval(0, 0, 0, 0, fill=col, outline=""),
                "tail": c.create_polygon(0, 0, 0, 0, 0, 0, fill=col, outline=""),
                "fin": c.create_polygon(0, 0, 0, 0, 0, 0, fill=_mix(col, "#000000", 0.2), outline=""),
                "eye": c.create_oval(0, 0, 0, 0, fill="#1e1a22", outline=""),
                "col": col, "x": self.rnd.uniform(100, self.W - 20), "y": self.rnd.uniform(self.WY + 14, self.H - 9),
                "dir": self.rnd.choice((-1, 1)), "speed": self.rnd.uniform(10, 20), "phase": self.rnd.uniform(0, 6),
                "size": self.rnd.uniform(0.85, 1.15)}

    def _color_fish(self, f, col):
        for k in ("body", "tail"):
            self.c.itemconfig(f[k], fill=col)
        self.c.itemconfig(f["fin"], fill=_mix(col, "#000000", 0.2))

    def _draw_fish(self, f, x, y, d, wig=0.0, s=1.0):
        c = self.c
        L, h = 10 * s, 4.6 * s
        c.coords(f["body"], x - L, y - h, x + L, y + h)
        tx, sw = x - d * L, math.sin(wig) * 2.6 * s
        c.coords(f["tail"], tx + d, y, tx - d * 6.5 * s, y - 4.5 * s + sw, tx - d * 6.5 * s, y + 4.5 * s + sw)
        c.coords(f["fin"], x - d, y - h + 1, x - d * 5 * s, y - h - 3 * s, x + d * 3, y - h + 1)
        ex = x + d * L * 0.55
        c.coords(f["eye"], ex - 1.3, y - 2, ex + 1.3, y + 0.6)

    # ------------------------------------------------------------------ sky (every 20 s)
    def hour(self):
        if self.hour_fixed is not None:
            return self.hour_fixed
        t = time.localtime()
        return t.tm_hour + t.tm_min / 60

    def _sky(self):
        c, W, wy = self.c, self.W, self.WY
        hr = self.hour()
        top, bot = sky_at(hr)
        n = self.night = night_at(hr)
        for i, it in enumerate(self.sky):
            c.itemconfig(it, fill=_mix(top, bot, (i / 29) ** 1.3))
        self.sky_cols = (top, bot)
        c.itemconfig(self.hill1, fill=_mix(bot, "#2a2340", 0.55 + 0.25 * n))
        c.itemconfig(self.hill2, fill=_mix(bot, "#1f1a2e", 0.7 + 0.2 * n))
        for t in self.trees:
            c.itemconfig(t, fill=_mix("#2f4a3a", "#141a22", n))
        water = _mix(_mix(top, bot, 0.6), _mix("#2d6f96", "#0f2440", n), 0.6)
        c.itemconfig(self.water, fill=water)
        c.itemconfig(self.water2, fill=_mix(water, "#0a1a28", 0.45))
        c.itemconfig(self.wave, fill=_mix(water, "#ffffff", 0.22))
        for s in self.shimmer:
            c.itemconfig(s, fill=_mix(water, "#ffffff", 0.12))
        self.water_col = water
        # sun by day, moon by night, on an arc across the sky
        if n < 0.6:
            k = min(max((hr - 6.0) / 13.0, 0.0), 1.0)
            col, is_sun, r = _mix("#fff2c2", "#ff9e5e", abs(k - 0.5) * 2), True, 8
        else:
            k = ((hr - 19.0) % 24) / 11.0
            col, is_sun, r = "#efe8cf", False, 7
        k = min(max(k, 0.0), 1.0)
        sx = 125 + k * (W - 200)
        sy = wy * 0.62 - math.sin(k * math.pi) * wy * 0.45
        c.coords(self.sun, sx - r, sy - r, sx + r, sy + r)
        c.itemconfig(self.sun, fill=col)
        if is_sun:
            g = r + 7
            c.coords(self.sun_glow, sx - g, sy - g, sx + g, sy + g)
            c.itemconfig(self.sun_glow, fill=_mix(col, _mix(top, bot, sy / wy), 0.6))
            c.coords(self.moon_cut, 0, 0, 0, 0)
        else:
            c.coords(self.sun_glow, 0, 0, 0, 0)
            c.coords(self.moon_cut, sx - r + 4, sy - r - 2, sx + r + 3, sy + r - 3)
            c.itemconfig(self.moon_cut, fill=_mix(top, bot, (sy / wy) ** 1.3))
        self.sun_xy = (sx, sy, col)
        for k, g in enumerate(self.glints):
            c.itemconfig(g, fill=_mix(col, water, 0.45 + k * 0.12))
        # lantern
        on = n > 0.25
        c.itemconfig(self.lamp, fill="#ffcf73" if on else "#6b5a45")
        behind = _mix(top, bot, 0.75)
        for i, g in enumerate(self.glow):                     # i = 0: smallest, drawn on top
            rr = 6 + i * 4.5 if on else 0
            c.coords(g, self.lx + 5 - rr, self.ly + 11 - rr, self.lx + 5 + rr, self.ly + 11 + rr)
            c.itemconfig(g, fill=_mix("#ffcf73", behind, 0.55 + i * 0.12))
        # the figure + cat colours (dark by day, cream by night)
        ink = _mix("#3a2c26", CREAM, min(1.0, n * 1.4))
        for it in self.ink_items:
            c.itemconfig(it, fill=ink)
        c.itemconfig(self.head, outline=ink, fill=_mix("#f3d3b5", "#c9a88e", n))
        cat = _mix("#e6904f", "#2b2230", n * 0.5)
        for it in (self.cat_body, self.cat_head, self.cat_ears):
            c.itemconfig(it, fill=cat)
        c.itemconfig(self.cat_tail, fill=cat)
        c.itemconfig(self.ripple, outline=_mix(water, "#ffffff", 0.35))
        for it, _ in self.stars:
            c.itemconfig(it, fill=_mix(top, "#ffffff", n * 0.85), state="normal" if n > 0.3 else "hidden")
        pink = min(1.0, abs(hr - 13) / 6) if 6 < hr < 21 else 0.0
        for cl in self.clouds:
            for p in cl["parts"]:
                c.itemconfig(p, fill=_mix(_mix("#ffffff", "#f6b9a0", pink), top, 0.25 + 0.6 * n),
                             state="hidden" if n > 0.85 else "normal")

    # ------------------------------------------------------------------ pieces
    def _figure(self, rod_angle, arm_up=0.0, holding=False, lean=0.0):
        c = self.c
        x, y = self.fx + lean, self.fy
        hip, neck = y - 12, y - 24
        c.coords(self.head, x - 5, neck - 10, x + 5, neck)
        c.coords(self.hat, x - 6, neck - 6, x - 4, neck - 12, x + 4, neck - 12, x + 6, neck - 6)
        c.coords(self.hat_brim, x - 8, neck - 6, x + 8, neck - 6)
        c.coords(self.body, x, neck, self.fx, hip)
        c.coords(self.legs, self.fx - 5, y, self.fx, hip, self.fx + 5, y)
        hand = (x + 8, neck + 5 - arm_up)
        c.coords(self.arm_rod, x, neck + 3, *hand)
        c.coords(self.arm_back, x, neck + 3, *((x + 9, neck + 2) if holding else (x - 6, hip + 2)))
        a = math.radians(rod_angle)
        tip = (hand[0] + 32 * math.cos(a), hand[1] - 32 * math.sin(a))
        c.coords(self.rod, *hand, *tip)
        return tip, hand

    def _cat(self, T, hop=0.0, alert=False):
        c, x, y = self.c, self.cat_x, self.cat_y - hop
        c.coords(self.cat_body, x - 7, y - 10, x + 6, y)
        hx, hy = x + 3, y - 13
        c.coords(self.cat_head, hx - 5, hy - 4, hx + 5, hy + 5)
        e = 2 if alert else 0
        c.coords(self.cat_ears, hx - 5, hy - 1, hx - 4, hy - 8 - e, hx - 1, hy - 3,
                 hx + 1, hy - 3, hx + 4, hy - 8 - e, hx + 5, hy - 1)
        blink = (T % 4.3) < 0.15
        eyes = "normal" if self.night > 0.4 else "hidden"
        for i, ex in enumerate((hx - 2.2, hx + 2.2)):
            c.coords(self.cat_eyes[i], ex - 1, hy, ex + 1, hy + (0.4 if blink else 2))
            c.itemconfig(self.cat_eyes[i], state=eyes)
        sw = math.sin(T * (4.0 if alert else 1.3)) * 4
        c.coords(self.cat_tail, x - 6, y - 2, x - 12, y - 4, x - 13 + sw * 0.5, y - 12, x - 10 + sw, y - 17)

    def _bucket(self, T):
        for i, it in enumerate(self.bucket_fish):
            if i < self.in_bucket:
                x, y = self.bx0 + 3 + i * 3.5, self.WY - 19
                w = math.sin(T * 3 + i) * 1.2
                self.c.coords(it, x, y + 1, x - 2 + w, y - 6, x + 2 + w, y - 6)
            else:
                self.c.coords(it, 0, 0, 0, 0, 0, 0)

    def _bobber(self, x, y, show):
        for it in (self.bob_top, self.bob_bot):
            self.c.coords(it, *((x - 4, y - 4, x + 4, y + 4) if show else (0, 0, 0, 0)))

    def _sparkle(self, x, y, gold, text=None):
        c = self.c
        if text:
            it = c.create_text(x, y, text=text, fill=GOLD if gold else CREAM, font=(ROUND, 11))
            self.fx_items.append({"it": it, "t": time.time(), "vx": 0, "vy": -12, "life": 1.6})
        for _ in range(8 if gold else 4):
            it = c.create_text(x, y, text="✦" if gold else "♥", fill=GOLD if gold else "#ff9db0",
                               font=("Helvetica", 8 if gold else 9))
            a = self.rnd.uniform(0, 2 * math.pi)
            sp = self.rnd.uniform(10, 28)
            self.fx_items.append({"it": it, "t": time.time(), "vx": math.cos(a) * sp,
                                  "vy": math.sin(a) * sp - 10, "life": self.rnd.uniform(0.7, 1.2)})

    def _bubble(self, x, y):
        if len(self.bubbles) < 8:
            it = self.c.create_oval(x - 1.5, y - 1.5, x + 1.5, y + 1.5, outline=_mix(self.water_col, "#ffffff", 0.45))
            self.bubbles.append({"it": it, "x": x, "y": y})

    def _leaf(self):
        col = self.rnd.choice(("#e08a3c", "#d9a441", "#c8643b", "#9fb35a"))
        it = self.c.create_polygon(0, 0, 0, 0, 0, 0, 0, 0, fill=col, outline="", smooth=True)
        self.leaves.append({"it": it, "x": self.W - self.rnd.uniform(5, 55), "y": self.WY - 36,
                            "p": self.rnd.uniform(0, 6), "on_water": False})

    # ------------------------------------------------------------------ loop
    def destroy(self):
        self.alive = False

    def _loop(self):
        if not self.alive:
            return
        try:
            if not self.paused:
                self._step()
        except tk.TclError:
            return
        except Exception:
            pass                                  # a drawing hiccup must never matter
        self.c.after(int(1000 / self.FPS), self._loop)

    def _step(self):
        m, c, now = self.m, self.c, time.time()
        T, dt, wy, W = now - self.t0, 1.0 / self.FPS, self.WY, self.W
        if now - self.sky_t > 20:
            self.sky_t = now
            self._sky()
        st = getattr(m, "state", "Paused") or "Paused"
        if st != self.state:
            self.state, self.state_t = st, now
            if st == "Casting":
                self.bobber_x = self.rnd.uniform(175, 235)
        ts = now - self.state_t
        seen = (getattr(m, "catches", 0), getattr(m, "lost", 0), getattr(m, "perfects", 0))
        if seen[0] > self.seen[0]:
            self.anim = ("caught", now, {"perfect": seen[2] > self.seen[2]})
        elif seen[1] > self.seen[1]:
            self.anim = ("lost", now, {})
        self.seen = seen

        # water, shimmer, sun glints, stars, clouds, fireflies, lantern, leaves
        pts = []
        for i in range(0, W + 12, 12):
            pts += [i, wy + math.sin(T * 1.5 + i * 0.08) * 1.3]
        c.coords(self.wave, *pts)
        for k, s in enumerate(self.shimmer):
            x = (k * 61 + T * (6 + k)) % (W + 40) - 20
            y = wy + 8 + (k * 7) % 26
            c.coords(s, x, y, x + 10 + (k % 3) * 4, y)
        sx, sy, scol = self.sun_xy
        for k, g in enumerate(self.glints):
            y = wy + 4 + k * 5
            half = (8 - k * 1.5) * (0.7 + 0.3 * math.sin(T * 2 + k))
            c.coords(g, sx - half, y, sx + half, y)
        self.frame_no = getattr(self, "frame_no", 0) + 1
        if self.frame_no % 5 == 0 and self.night > 0.3:                # stars twinkle slowly anyway
            for it, ph in self.stars:
                c.itemconfig(it, fill=_mix(self.sky_cols[0], "#ffffff",
                                           self.night * (0.5 + 0.45 * math.sin(T * 1.2 + ph))))
        for cl in self.clouds:
            cl["x"] += cl["v"] * dt
            if cl["x"] > W + 40:
                cl["x"], cl["y"] = -40, self.rnd.uniform(10, 34)
            x, y, s = cl["x"], cl["y"], cl["s"]
            for j, p in enumerate(cl["parts"]):
                ox, r = (-9, 6, 11)[j] * s, (6, 8, 5.5)[j] * s
                c.coords(p, x + ox - r * 1.4, y - r, x + ox + r * 1.4, y + r * 0.7)
        for f in self.flies:
            f["p"] += dt * f["v"]
            x = f["x"] + math.sin(f["p"] * 1.3) * 14
            y = f["y"] + math.sin(f["p"] * 0.9 + 1) * 6
            b = 0.5 + 0.5 * math.sin(f["p"] * 3.1)
            if self.night > 0.5 and b > 0.25:
                c.coords(f["it"], x - 1.3, y - 1.3, x + 1.3, y + 1.3)
                c.itemconfig(f["it"], fill=_mix(self.sky_cols[1], "#fbf2a8", b))
            else:
                c.coords(f["it"], 0, 0, 0, 0)
        if self.night > 0.25 and self.frame_no % 2 == 0:
            fl = 0.45 + 0.07 * math.sin(T * 7) + 0.04 * math.sin(T * 13)
            c.itemconfig(self.glow[0], fill=_mix("#ffcf73", _mix(*self.sky_cols, 0.75), fl + 0.1))
        if now > self.next_leaf and len(self.leaves) < 3:
            self.next_leaf = now + self.rnd.uniform(6, 14)
            self._leaf()
        for lf in list(self.leaves):
            lf["p"] += dt
            if not lf["on_water"]:
                lf["y"] += 9 * dt
                lf["x"] -= (5 + math.sin(lf["p"] * 2.2) * 14) * dt
                ang = math.sin(lf["p"] * 2.2) * 0.8
                if lf["y"] >= wy:
                    lf["on_water"], lf["y"] = True, wy
            else:
                lf["x"] -= 6 * dt
                lf["y"] = wy + math.sin(T * 1.5 + lf["x"] * 0.08) * 1.3 - 0.5
                ang = 0.2
            x, y = lf["x"], lf["y"]
            dx, dy = math.cos(ang) * 4, math.sin(ang) * 4
            c.coords(lf["it"], x - dx, y - dy, x - dy * 0.5, y + dx * 0.5, x + dx, y + dy, x + dy * 0.5, y - dx * 0.5)
            if (lf["on_water"] and x < 95) or x < -10:
                c.delete(lf["it"])
                self.leaves.remove(lf)

        # ---------------------------------------------------------- the angler
        bob_y = wy + math.sin(T * 2.0) * 1.2
        show_line = show_bob = True
        rod_angle, arm_up, mark, lean, hop, alert = 34.0, 0.0, "", 0.0, 0.0, False
        bx = self.bobber_x
        anim = self.anim
        if anim and now - anim[1] > 2.4:
            if anim[0] == "caught":
                self._color_fish(self.fish[0], self.fish[0]["col"])
            self.anim = anim = None
        if anim:
            kind, t_a, data = anim
            ta = now - t_a
            if kind == "caught":
                rod_angle, arm_up, show_bob = 62.0, 4.0, False
                show_line = ta < 0.7
                hop = max(0.0, math.sin(min(ta, 0.5) / 0.5 * math.pi)) * 5
                alert = True
                if not data.get("done"):
                    data["done"] = True
                    if data["perfect"]:
                        self._color_fish(self.fish[0], GOLD)
                    self._sparkle(self.fx + 128, self.fy - 46, data["perfect"],
                                  text="perfect!" if data["perfect"] else "+1")
                if ta > 1.75 and not data.get("binned"):
                    data["binned"] = True
                    self.in_bucket = min(self.in_bucket + 1, 3)
            else:
                rod_angle, show_bob, show_line = 48.0 - min(ta, 0.3) * 40, False, False
                mark = "…" if ta < 1.6 else ""
        elif st == "Casting":
            if ts < 0.35:
                rod_angle, lean = 34 + ts / 0.35 * 78, -2 * ts / 0.35
                show_line = show_bob = False
            elif ts < 0.6:
                rod_angle, lean = 112 - (ts - 0.35) / 0.25 * 88, 2.0
                show_line = show_bob = False
            else:
                rod_angle = 24
                f = min((ts - 0.6) / 0.55, 1.0)
                bx = self.fx + 45 + f * (self.bobber_x - self.fx - 45)
                bob_y = wy - math.sin(f * math.pi) * 34
                if f >= 1.0 and ts < 1.8:
                    r = (ts - 1.15) * 20
                    c.coords(self.ripple, bx - r, wy - r / 4, bx + r, wy + r / 4)
        elif st == "Shaking":
            bob_y = wy + 2 + math.sin(T * 25) * 2.3
            mark, alert = "!", True
        elif st == "Reeling":
            bend = 9 + math.sin(T * 9) * 2
            rod_angle, lean = 27 - bend, -1.5
            prog = min(ts / 8.0, 1.0)
            bx = self.bobber_x - prog * (self.bobber_x - self.fx - 62)
            bob_y = wy + 3 + math.sin(T * 12) * 1.5
            alert = True
        elif st in ("Paused", "Teaching"):
            rod_angle, show_line, show_bob = 58.0, False, False
        elif st in ("Error", "Rejoining", "Retrying", "Thinking", "AI"):
            rod_angle, show_line, show_bob = 55.0, False, False
            mark = "?"
        if st != "Casting" or ts > 1.8:
            c.coords(self.ripple, 0, 0, 0, 0)
        holding = bool(anim and anim[0] == "caught" and 0.7 < now - anim[1] < 1.75)
        tip, hand = self._figure(rod_angle, arm_up, holding, lean)
        self._cat(T, hop, alert)
        self._bucket(T)
        if show_line:
            sag = 2 if st == "Reeling" else 11
            mx, my = (tip[0] + bx) / 2, max(tip[1], bob_y) + sag - 6
            c.coords(self.line, tip[0], tip[1], mx, my, bx, bob_y - 3)
        else:
            c.coords(self.line, 0, 0, 0, 0)
        self._bobber(bx, bob_y, show_bob and (st != "Casting" or ts > 0.6))
        hook_y = wy + 24
        if show_bob and show_line and not (st == "Casting" and ts < 1.15):
            hx = bx + (math.sin(T * 1.5) * 1.5 if st != "Reeling" else 0)
            c.coords(self.hook_line, bx, bob_y + 4, hx, hook_y - 2)
            c.coords(self.hook, hx - 2.5, hook_y - 2.5, hx + 2.5, hook_y + 2.5)
        else:
            c.coords(self.hook_line, 0, 0, 0, 0)
            c.coords(self.hook, 0, 0, 0, 0)
        c.coords(self.mark, *((bx, bob_y - 13) if mark == "!" else (self.fx + 13, self.fy - 40)))
        c.itemconfig(self.mark, text=mark, fill=GOLD if mark == "!" else CREAM)

        # ---------------------------------------------------------- fish
        for i, f in enumerate(self.fish):
            f["phase"] += dt * 9
            if i == 0 and anim and anim[0] == "caught":
                ta = now - anim[1]
                hx, hy = hand[0] + 4, hand[1] + 3
                if ta < 0.7:                     # leaps into the hands
                    k = ta / 0.7
                    x = f["x"] + (hx - f["x"]) * k
                    y = f["y"] + (hy - f["y"]) * k - math.sin(k * math.pi) * 26
                    self._draw_fish(f, x, y, -1, f["phase"] * 2, f["size"])
                elif ta < 1.4:                   # held up proudly
                    self._draw_fish(f, hx, hy - (ta - 0.7) * 3, -1, f["phase"] * 1.5, f["size"])
                elif ta < 1.75:                  # into the bucket
                    k = (ta - 1.4) / 0.35
                    x = hx + (self.bx0 + 6 - hx) * k
                    y = hy + (wy - 18 - hy) * k - math.sin(k * math.pi) * 10
                    self._draw_fish(f, x, y, -1, f["phase"], f["size"] * (1 - 0.4 * k))
                else:                            # a new fish swims in from the right
                    if not anim[2].get("respawn"):
                        anim[2]["respawn"] = True
                        self._color_fish(f, f["col"])
                        f["x"], f["y"], f["dir"] = W + 15, self.rnd.uniform(wy + 14, self.H - 9), -1
                    f["x"] += f["dir"] * f["speed"] * dt
                    self._draw_fish(f, f["x"], f["y"], f["dir"], f["phase"], f["size"])
                continue
            if i == 0 and st == "Reeling" and not anim:
                f["x"] += (bx - f["x"]) * 0.25
                f["y"] += (hook_y + 3 - f["y"]) * 0.25
                f["dir"] = 1 if math.sin(T * 3) > 0 else -1
                self._draw_fish(f, f["x"] + math.sin(T * 14) * 1.6, f["y"] + math.cos(T * 11) * 1.2,
                                f["dir"], f["phase"] * 2.5, f["size"])
                if self.rnd.random() < 0.08:
                    self._bubble(f["x"], f["y"] - 5)
                continue
            if i == 0 and anim and anim[0] == "lost":
                f["dir"] = 1
                f["x"] = min(f["x"] + 130 * dt, W + 20)
                self._draw_fish(f, f["x"], f["y"], 1, f["phase"] * 3, f["size"])
                continue
            if i == 0 and st in ("Waiting", "Shaking") and not anim:
                tx = bx + math.sin(T * 0.9) * 22
                f["dir"] = 1 if tx > f["x"] else -1
                f["x"] += (tx - f["x"]) * 0.04
                f["y"] += (hook_y + 6 + math.sin(T * 1.7) * 3 - f["y"]) * 0.05
                self._draw_fish(f, f["x"], f["y"], f["dir"], f["phase"], f["size"])
                continue
            f["x"] += f["dir"] * f["speed"] * dt
            f["y"] += math.sin(f["phase"] * 0.15) * 0.15
            if f["x"] > W - 14 or f["x"] < 100:
                f["dir"] *= -1
                f["x"] = min(max(f["x"], 100), W - 14)
            f["y"] = min(max(f["y"], wy + 12), self.H - 8)
            self._draw_fish(f, f["x"], f["y"], f["dir"], f["phase"], f["size"])
            if self.rnd.random() < 0.01:
                self._bubble(f["x"] + f["dir"] * 10, f["y"] - 3)
        for b in list(self.bubbles):
            b["y"] -= 18 * dt
            c.coords(b["it"], b["x"] - 1.5, b["y"] - 1.5, b["x"] + 1.5, b["y"] + 1.5)
            if b["y"] < wy + 1:
                c.delete(b["it"])
                self.bubbles.remove(b)
        for s in list(self.fx_items):
            if now - s["t"] > s["life"]:
                c.delete(s["it"])
                self.fx_items.remove(s)
                continue
            c.move(s["it"], s["vx"] * dt, s["vy"] * dt)
        for it in self._corners:                  # new bubbles / leaves / sparkles go under them
            c.tag_raise(it)


if __name__ == "__main__":
    import sys

    class Fake:
        state, catches, lost, perfects = "Paused", 0, 0, 0
    f = Fake()
    hour = float(sys.argv[1]) if len(sys.argv) > 1 else None
    root = tk.Tk()
    root.title("Fisch Macro scene demo")
    root.configure(bg="#241c1a")
    s = Scene(root, f, hour=hour)
    s.frame.pack(padx=12, pady=12)
    plan = [("Paused", 1.5), ("Casting", 2), ("Waiting", 2), ("Shaking", 1.2), ("Reeling", 3),
            ("caught_perfect", 2.6), ("Casting", 2), ("Waiting", 1.2), ("Shaking", 1), ("Reeling", 2.5),
            ("caught", 2.6), ("Casting", 2), ("Shaking", 1), ("Reeling", 2), ("lost", 2)]
    total, steps = 0, []
    for name, d in plan:
        steps.append((total, name))
        total += d
    start = time.time()

    def drive():
        e = (time.time() - start) % total
        name = [n for at, n in steps if at <= e][-1]
        if name.startswith("caught"):
            if f.state != "Caught":
                f.catches += 1
                f.perfects += name == "caught_perfect"
                f.state = "Caught"
        elif name == "lost":
            if f.state != "Lost":
                f.lost += 1
                f.state = "Lost"
        else:
            f.state = name
        root.after(50, drive)
    drive()
    root.mainloop()
