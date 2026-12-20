"""A tiny animated fishing scene for the status card: a stick figure on a dock casts, a bobber
bobs, fish swim, one gets hooked while the macro reels, and jumps into the figure's hands on a
catch (gold sparkles for a perfect one). It only LOOKS at the macro's state; it never touches
fishing. Cheap on purpose: a few canvas items moved ~25 times a second.

    Scene(parent, macro).frame.pack(...)      # follows macro.state / catches / perfects / lost
"""
import math
import random
import time
import tkinter as tk

SKY_TOP, SKY_BOT = "#1a2233", "#121418"
WATER, WATER_DEEP, WAVE = "#163a55", "#0f2a40", "#2f6f96"
DOCK, POST = "#6b4a2b", "#4a321d"
INK = "#e8eaee"
FISH_COLS = ("#f0a35e", "#7fd1c7", "#d98bd8", "#f2d16b")
GOLD = "#ffd86b"


class Scene:
    W, H = 276, 84
    WATER_Y = 50                          # water surface
    FPS = 25

    def __init__(self, parent, macro, bg="#121418"):
        self.m = macro
        self.frame = tk.Frame(parent, bg=bg)
        c = self.c = tk.Canvas(self.frame, width=self.W, height=self.H, bg=bg, highlightthickness=0, bd=0)
        c.pack()
        W, H, wy = self.W, self.H, self.WATER_Y
        # sky (a few bands) and a moon
        for i in range(5):
            y0, y1 = i * wy / 5, (i + 1) * wy / 5
            c.create_rectangle(0, y0, W, y1 + 1, fill=_mix(SKY_TOP, SKY_BOT, i / 4), outline="")
        c.create_oval(W - 34, 8, W - 22, 20, fill="#e9e4c8", outline="")
        c.create_oval(W - 30, 7, W - 19, 18, fill=_mix(SKY_TOP, SKY_BOT, 0.1), outline="")
        self.stars = [c.create_text(random.randint(60, W - 50), random.randint(4, 30), text="·",
                                    fill="#8b919c", font=("Helvetica", 9)) for _ in range(6)]
        # water
        c.create_rectangle(0, wy, W, H, fill=WATER, outline="")
        c.create_rectangle(0, H - 12, W, H, fill=WATER_DEEP, outline="")
        self.wave = c.create_line(0, wy, W, wy, fill=WAVE, width=2, smooth=True)
        # dock + posts
        c.create_rectangle(0, wy - 6, 50, wy - 2, fill=DOCK, outline="")
        for x in (8, 40):
            c.create_rectangle(x, wy - 2, x + 4, wy + 14, fill=POST, outline="")
        # stick figure (feet on the dock)
        self.fx, self.fy = 30, wy - 6
        self.head = c.create_oval(0, 0, 0, 0, outline=INK, width=2)
        self.body = c.create_line(0, 0, 0, 0, fill=INK, width=2)
        self.legs = c.create_line(0, 0, 0, 0, 0, 0, fill=INK, width=2)
        self.arm_back = c.create_line(0, 0, 0, 0, fill=INK, width=2)
        self.arm_rod = c.create_line(0, 0, 0, 0, fill=INK, width=2)
        self.rod = c.create_line(0, 0, 0, 0, fill="#c9a36b", width=2)
        self.line = c.create_line(0, 0, 0, 0, fill="#c7ccd4", width=1, smooth=True)
        self.hook_line = c.create_line(0, 0, 0, 0, fill="#c7ccd4", width=1)
        self.hook = c.create_arc(0, 0, 0, 0, start=180, extent=180, style="arc", outline="#c7ccd4", width=1)
        self.bob_top = c.create_arc(0, 0, 0, 0, start=0, extent=180, fill="#e34b4b", outline="")
        self.bob_bot = c.create_arc(0, 0, 0, 0, start=180, extent=180, fill="#f4f4f4", outline="")
        self.mark = c.create_text(0, 0, text="", fill=GOLD, font=("Helvetica", 11, "bold"))
        self.ripple = c.create_oval(0, 0, 0, 0, outline=WAVE)
        self.held = None                                   # fish in the figure's hands
        # fish: a few swimmers; one can be the hooked one
        self.fish = [self._new_fish(i) for i in range(3)]
        self.fx_items = []                                 # sparkles / "+1" floating up
        self.bubbles = []
        # state
        self.t0 = time.time()
        self.state, self.state_t = None, time.time()
        self.bobber_x = 190.0
        self.hooked = None
        self.anim = None                                   # ("caught"|"lost", start time, data)
        self.seen = (getattr(macro, "catches", 0), getattr(macro, "lost", 0), getattr(macro, "perfects", 0))
        self.alive = True
        self.paused = False                                # hidden: draw nothing
        self._loop()

    # ------------------------------------------------------------------ pieces
    def _new_fish(self, i):
        col = FISH_COLS[i % len(FISH_COLS)]
        body = self.c.create_oval(0, 0, 0, 0, fill=col, outline="")
        tail = self.c.create_polygon(0, 0, 0, 0, 0, 0, fill=col, outline="")
        eye = self.c.create_oval(0, 0, 0, 0, fill="#121418", outline="")
        return {"body": body, "tail": tail, "eye": eye, "x": random.uniform(70, self.W - 20),
                "y": random.uniform(self.WATER_Y + 12, self.H - 8), "dir": random.choice((-1, 1)),
                "speed": random.uniform(12, 22), "phase": random.uniform(0, 6), "size": random.uniform(0.8, 1.15),
                "col": col}

    def _draw_fish(self, f, x, y, d, wiggle=0.0, size=1.0, tilt=0.0):
        c = self.c
        L, Hh = 9 * size, 4 * size
        c.coords(f["body"], x - L, y - Hh, x + L, y + Hh)
        tx = x - d * L
        sw = math.sin(wiggle) * 2.5 * size
        c.coords(f["tail"], tx, y, tx - d * 6 * size, y - 4 * size + sw + tilt, tx - d * 6 * size, y + 4 * size + sw + tilt)
        ex = x + d * L * 0.55
        c.coords(f["eye"], ex - 1.2, y - 1.8, ex + 1.2, y + 0.6)

    def _figure(self, rod_angle, arm_up=0.0, holding=False):
        """rod_angle: degrees above the horizontal, pointing right."""
        c = self.c
        x, y = self.fx, self.fy
        hip, neck = y - 12, y - 24
        c.coords(self.head, x - 5, neck - 10, x + 5, neck)
        c.coords(self.body, x, neck, x, hip)
        c.coords(self.legs, x - 5, y, x, hip, x + 5, y)
        hand = (x + 7, neck + 5 - arm_up)
        c.coords(self.arm_rod, x, neck + 3, *hand)
        if holding:
            c.coords(self.arm_back, x, neck + 3, x + 8, neck + 2)
        else:
            c.coords(self.arm_back, x, neck + 3, x - 6, hip + 2)
        a = math.radians(rod_angle)
        tip = (hand[0] + 30 * math.cos(a), hand[1] - 30 * math.sin(a))
        c.coords(self.rod, *hand, *tip)
        return tip

    def _bobber(self, x, y, show=True):
        c = self.c
        if not show:
            for it in (self.bob_top, self.bob_bot):
                c.coords(it, 0, 0, 0, 0)
            return
        c.coords(self.bob_top, x - 3.5, y - 3.5, x + 3.5, y + 3.5)
        c.coords(self.bob_bot, x - 3.5, y - 3.5, x + 3.5, y + 3.5)

    def _hook_at(self, x, y, show=True):
        c = self.c
        if not show:
            c.coords(self.hook, 0, 0, 0, 0)
            c.coords(self.hook_line, 0, 0, 0, 0)
            return
        c.coords(self.hook, x - 2.5, y - 2.5, x + 2.5, y + 2.5)

    def _sparkle(self, x, y, gold=False, text=None):
        col = GOLD if gold else "#ffffff"
        if text:
            it = self.c.create_text(x, y, text=text, fill=ACCENT_TXT if not gold else GOLD,
                                    font=("Helvetica", 10, "bold"))
            self.fx_items.append({"it": it, "t": time.time(), "vx": 0, "vy": -14, "life": 1.4})
        for _ in range(7 if gold else 4):
            it = self.c.create_text(x, y, text="✦" if gold else "·", fill=col, font=("Helvetica", 8 if gold else 12))
            ang = random.uniform(0, 2 * math.pi)
            sp = random.uniform(12, 30)
            self.fx_items.append({"it": it, "t": time.time(), "vx": math.cos(ang) * sp,
                                  "vy": math.sin(ang) * sp - 10, "life": random.uniform(0.6, 1.1)})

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
        T = now - self.t0
        st = getattr(m, "state", "Paused") or "Paused"
        if st != self.state:
            self.state, self.state_t = st, now
            if st == "Casting":
                self.bobber_x = random.uniform(150, 215)
        ts = now - self.state_t
        # catches / losses since last frame start a one-shot animation
        seen = (getattr(m, "catches", 0), getattr(m, "lost", 0), getattr(m, "perfects", 0))
        if seen[0] > self.seen[0]:
            self.anim = ("caught", now, {"perfect": seen[2] > self.seen[2]})
        elif seen[1] > self.seen[1]:
            self.anim = ("lost", now, {})
        self.seen = seen
        wy = self.WATER_Y
        # water wave + stars
        pts = []
        for i in range(0, self.W + 12, 12):
            pts += [i, wy + math.sin(T * 1.6 + i * 0.09) * 1.4]
        c.coords(self.wave, *pts)
        for k, s in enumerate(self.stars):
            c.itemconfig(s, fill="#8b919c" if math.sin(T * 1.3 + k * 1.7) > -0.3 else "#3a3f48")
        # what the figure + line do
        bob_y = wy + math.sin(T * 2.2) * 1.2
        show_line, show_bob, rod_angle, arm_up, bend = True, True, 35.0, 0.0, 0.0
        mark = ""
        bx = self.bobber_x
        anim = self.anim
        if anim and now - anim[1] > 1.6:
            self.anim = anim = None
            self.held = None
        if anim:
            kind, t_a, data = anim
            ta = now - t_a
            if kind == "caught":
                rod_angle, arm_up, show_bob = 60.0, 4.0, False
                show_line = ta < 0.7
                if ta < 0.05 and not data.get("done"):
                    data["done"] = True
                    self._sparkle(self.fx + 72, self.fy - 30, gold=data.get("perfect"),
                                  text="+1 perfect!" if data.get("perfect") else "+1")
            else:                                  # lost: line snaps, fish darts off
                rod_angle, show_bob = 50.0 - min(ta, 0.3) * 40, False
                show_line = False
                mark = "×" if ta < 1.0 else ""
        elif st == "Casting":
            # wind up (0-0.35 s), swing forward (0.35-0.6), line flies out (0.6-1.1)
            if ts < 0.35:
                rod_angle = 35 + ts / 0.35 * 75         # back over the shoulder
                show_line = show_bob = False
            elif ts < 0.6:
                rod_angle = 110 - (ts - 0.35) / 0.25 * 85
                show_line = show_bob = False
            else:
                rod_angle = 25
                f = min((ts - 0.6) / 0.5, 1.0)
                bx = self.fx + 40 + f * (self.bobber_x - self.fx - 40)
                bob_y = wy - math.sin(f * math.pi) * 26
                if f >= 1.0 and ts < 1.6:
                    r = (ts - 1.1) * 18
                    c.coords(self.ripple, bx - r, wy - r / 4, bx + r, wy + r / 4)
        elif st in ("Shaking",):
            bob_y = wy + 2 + math.sin(T * 25) * 2.2
            mark = "!"
        elif st == "Reeling":
            bend = 8 + math.sin(T * 9) * 2
            rod_angle = 28 - bend
            prog = min(ts / 8.0, 1.0)              # drawn in over ~8 s
            bx = self.bobber_x - prog * (self.bobber_x - self.fx - 55)
            bob_y = wy + 3 + math.sin(T * 12) * 1.5
        elif st in ("Paused", "Teaching"):
            rod_angle, show_line, show_bob = 58.0, False, False
        elif st in ("Error", "Rejoining", "Retrying", "Thinking", "AI"):
            rod_angle, show_line, show_bob = 55.0, False, False
            mark = "?"
        if st != "Casting" or ts > 1.6:
            c.coords(self.ripple, 0, 0, 0, 0)
        holding = bool(anim and anim[0] == "caught" and now - anim[1] > 0.7)
        tip = self._figure(rod_angle, arm_up, holding=holding)
        # line from the rod tip to the bobber (sags while waiting, taut while reeling)
        if show_line:
            sag = 2 if st == "Reeling" else 10
            mx, my = (tip[0] + bx) / 2, max(tip[1], bob_y) + sag - 6
            c.coords(self.line, tip[0], tip[1], mx, my, bx, bob_y - 3)
        else:
            c.coords(self.line, 0, 0, 0, 0)
        self._bobber(bx, bob_y, show_bob and (st != "Casting" or ts > 0.6))
        # the hook hangs under the bobber when it's in the water
        hook_y = wy + 22
        in_water = show_bob and show_line and not (st == "Casting" and ts < 1.1)
        if in_water:
            hx = bx + (math.sin(T * 1.5) * 1.5 if st != "Reeling" else 0)
            c.coords(self.hook_line, bx, bob_y + 3, hx, hook_y - 2)
            self._hook_at(hx, hook_y)
        else:
            self._hook_at(0, 0, False)
        c.coords(self.mark, bx if mark == "!" else self.fx + 14, (bob_y - 12) if mark == "!" else self.fy - 36)
        c.itemconfig(self.mark, text=mark, fill=GOLD if mark == "!" else "#ff7a7a" if mark == "×" else "#8b919c")
        # fish
        dt = 1.0 / self.FPS
        hooked = self.fish[0]
        for i, f in enumerate(self.fish):
            f["phase"] += dt * 9
            if anim and anim[0] == "caught" and i == 0:
                ta = now - anim[1]
                if ta < 0.7:                       # leaps out of the water into the hands
                    k = ta / 0.7
                    sx, sy = f["x"], f["y"]
                    ex, ey = self.fx + 15, self.fy - 19
                    x = sx + (ex - sx) * k
                    y = sy + (ey - sy) * k - math.sin(k * math.pi) * 22
                    self._draw_fish(f, x, y, -1, f["phase"] * 2, f["size"])
                    if ta > 0.66:
                        f["held_at"] = (ex, ey)
                else:
                    ex, ey = f.get("held_at", (self.fx + 15, self.fy - 19))
                    self._draw_fish(f, ex, ey, -1, f["phase"], f["size"])
                continue
            if i == 0 and st == "Reeling" and not anim:
                # on the hook: wiggles under the bobber, pulled toward the dock
                f["x"] += (bx - f["x"]) * 0.25
                f["y"] += (hook_y + 2 - f["y"]) * 0.25
                f["dir"] = 1 if math.sin(T * 3) > 0 else -1
                self._draw_fish(f, f["x"] + math.sin(T * 14) * 1.5, f["y"] + math.cos(T * 11) * 1.2,
                                f["dir"], f["phase"] * 2.5, f["size"])
                if random.random() < 0.08:
                    self._bubble(f["x"], f["y"] - 4)
                continue
            if i == 0 and anim and anim[0] == "lost":
                f["dir"] = 1
                f["x"] += 120 * dt
                if f["x"] > self.W + 20:
                    f["x"] = -15
                self._draw_fish(f, f["x"], f["y"], 1, f["phase"] * 3, f["size"])
                continue
            if i == 0 and st in ("Waiting", "Shaking") and not anim:
                # curious: circles near the hook
                tx = bx + math.sin(T * 0.9) * 22
                f["dir"] = 1 if tx > f["x"] else -1
                f["x"] += (tx - f["x"]) * 0.04
                f["y"] += (hook_y + 6 + math.sin(T * 1.7) * 3 - f["y"]) * 0.05
                self._draw_fish(f, f["x"], f["y"], f["dir"], f["phase"], f["size"])
                continue
            # free swimming, turning at the edges
            f["x"] += f["dir"] * f["speed"] * dt
            f["y"] += math.sin(f["phase"] * 0.15) * 0.15
            if f["x"] > self.W - 12 or f["x"] < 62:
                f["dir"] *= -1
                f["x"] = min(max(f["x"], 62), self.W - 12)
            f["y"] = min(max(f["y"], wy + 10), self.H - 7)
            self._draw_fish(f, f["x"], f["y"], f["dir"], f["phase"], f["size"])
            if random.random() < 0.01:
                self._bubble(f["x"] + f["dir"] * 9, f["y"] - 3)
        # bubbles + floating sparkles
        for b in list(self.bubbles):
            b["y"] -= 18 * dt
            c.coords(b["it"], b["x"] - 1.5, b["y"] - 1.5, b["x"] + 1.5, b["y"] + 1.5)
            if b["y"] < wy + 1:
                c.delete(b["it"]); self.bubbles.remove(b)
        for s in list(self.fx_items):
            age = now - s["t"]
            if age > s["life"]:
                c.delete(s["it"]); self.fx_items.remove(s)
                continue
            c.move(s["it"], s["vx"] * dt, s["vy"] * dt)

    def _bubble(self, x, y):
        if len(self.bubbles) < 8:
            it = self.c.create_oval(x - 1.5, y - 1.5, x + 1.5, y + 1.5, outline="#7fb6d6")
            self.bubbles.append({"it": it, "x": x, "y": y})


ACCENT_TXT = "#3ddc84"


def _mix(a, b, k):
    a = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * k) for x, y in zip(a, b))


if __name__ == "__main__":
    # demo: cycles through the states with a fake macro (no fishing, no input)
    class Fake:
        state, catches, lost, perfects = "Paused", 0, 0, 0
    f = Fake()
    root = tk.Tk(); root.title("Fisch Macro scene demo"); root.configure(bg="#121418")
    s = Scene(root, f); s.frame.pack(padx=12, pady=12)
    plan = [("Paused", 2), ("Casting", 2), ("Waiting", 2.5), ("Shaking", 1.2), ("Reeling", 4),
            ("caught_perfect", 2), ("Casting", 2), ("Waiting", 1.5), ("Shaking", 1), ("Reeling", 3), ("lost", 2)]
    t, steps = 0, []
    for name, d in plan:
        steps.append((t, name)); t += d
    start = time.time()

    def drive():
        e = (time.time() - start) % t
        name = [n for at, n in steps if at <= e][-1]
        key = (name, int((time.time() - start) // t))
        if name == "caught_perfect":
            if getattr(drive, "last", None) != key:
                f.catches += 1; f.perfects += 1; f.state = "Caught"
        elif name == "lost":
            if getattr(drive, "last", None) != key:
                f.lost += 1; f.state = "Lost"
        else:
            f.state = name
        drive.last = key
        root.after(50, drive)
    drive()
    root.mainloop()
