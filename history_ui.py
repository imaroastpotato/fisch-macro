"""The History window: fish caught per day (bars) and perfect % (gold dots) for the last two
weeks, with a rod filter. Hover a day for its numbers. Reads history.csv (history.py)."""
import time
import tkinter as tk

import history
import ui

W, H = 440, 210           # chart size
PAD_L, PAD_R, PAD_T, PAD_B = 34, 36, 14, 30


class HistoryWindow:
    def __init__(self, root, macro=None, days=14):
        self.days = days
        self.rows = history.load()
        w = self.win = tk.Toplevel(root)
        w.title("Fisch Macro – history")
        w.configure(bg=ui.BG)
        w.attributes("-topmost", True)
        w.resizable(False, False)
        try:
            w.geometry(f"+{root.winfo_x() + root.winfo_width() + 10}+{root.winfo_y()}")
        except tk.TclError:
            pass
        box = tk.Frame(w, bg=ui.BG, padx=16, pady=14)
        box.pack()
        tk.Label(box, text="Your fishing", fg=ui.FG, bg=ui.BG, font=(ui.ROUND, 16)).pack(anchor="w")
        self.sub = tk.Label(box, text="", fg=ui.DIM, bg=ui.BG, font=(ui.SANS, 11), anchor="w", justify="left")
        self.sub.pack(anchor="w", pady=(2, 10))
        # rod filter pills
        rods = sorted(history.totals(self.rows)["rods"].items(), key=lambda kv: -kv[1])[:3]
        pills = tk.Frame(box, bg=ui.BG)
        pills.pack(anchor="w", pady=(0, 8))
        self.rod = None
        self.pill = {}
        for name in [None] + [r for r, _ in rods]:
            b = ui.RoundButton(pills, name or "All rods", lambda n=name: self.set_rod(n),
                               width=max(64, 7 * len(name or "All rods") + 20), height=24,
                               font=(ui.SANS, 11, "bold"))
            b.pack(side="left", padx=(0, 6))
            self.pill[name] = b
        self.c = tk.Canvas(box, width=W, height=H, bg=ui.BG, highlightthickness=0)
        self.c.pack()
        self.info = tk.Label(box, text="Point at a day to see its numbers", fg=ui.FAINT, bg=ui.BG,
                             font=(ui.SANS, 11))
        self.info.pack(anchor="w", pady=(8, 0))
        key = tk.Frame(box, bg=ui.BG)
        key.pack(anchor="w", pady=(4, 0))
        for col, txt in ((ui.ACCENT, "fish caught"), (ui.GOLD, "perfect %")):
            cv = tk.Canvas(key, width=12, height=12, bg=ui.BG, highlightthickness=0)
            cv.create_oval(2, 2, 10, 10, fill=col, outline="")
            cv.pack(side="left")
            tk.Label(key, text=txt, fg=ui.FAINT, bg=ui.BG, font=(ui.SANS, 10)).pack(side="left", padx=(3, 12))
        ui.RoundButton(box, "Close", w.destroy, width=80, height=28).pack(anchor="e", pady=(10, 0))
        self.set_rod(None)

    def set_rod(self, rod):
        self.rod = rod
        for n, b in self.pill.items():
            b.set_colors("#5f9e6a" if n == rod else ui.PANEL, "#1d2a1f" if n == rod else ui.FG)
        rows = [r for r in self.rows if not rod or r.get("rod") == rod]
        t = history.totals(rows)
        bits = [f"{t['caught']:,} fish caught"]
        if t["perfect_rate"] is not None:
            # when most catches have no known verdict (old Oath days), say what it's based on
            few = t.get("judged", t["caught"]) < 0.5 * t["caught"]
            bits.append(f"{t['perfect_rate']:.0%} perfect" + (f" (of {t['judged']:,})" if few else ""))
        if t["best_day"]:
            d, n = t["best_day"]
            bits.append(f"best day {time.strftime('%a %-d %b', time.strptime(d, '%Y-%m-%d'))} ({n:,})")
        self.sub.config(text="  ·  ".join(bits) if t["caught"] else "No fishing recorded yet – it fills in as you fish.")
        self.data = history.per_day(rows, self.days)
        self.draw()

    def draw(self):
        c = self.c
        c.delete("all")
        x0, x1, y0, y1 = PAD_L, W - PAD_R, PAD_T, H - PAD_B
        ui._rrect(c, 0, 0, W, H, 14, fill=ui.PANEL, outline="")
        top = max([v["caught"] for _, v in self.data] + [10])
        top = _nice(top)
        for k in range(5):                                       # soft grid + left axis
            y = y1 - (y1 - y0) * k / 4
            c.create_line(x0, y, x1, y, fill=ui.LINE)
            c.create_text(x0 - 6, y, text=_short(top * k / 4), fill=ui.FAINT, anchor="e", font=(ui.SANS, 9))
            c.create_text(x1 + 6, y, text=f"{25 * k}%", fill=ui.FAINT, anchor="w", font=(ui.SANS, 9))
        n = len(self.data)
        step = (x1 - x0) / n
        pts = []
        self.hit = []
        for i, (day, v) in enumerate(self.data):
            cx = x0 + step * (i + 0.5)
            bw = step * 0.62
            h = (y1 - y0) * v["caught"] / top
            if v["caught"]:
                ui._rrect(c, cx - bw / 2, y1 - max(h, 4), cx + bw / 2, y1, min(5, bw / 2), fill=ui.ACCENT, outline="")
            tm = time.strptime(day, "%Y-%m-%d")
            today = day == time.strftime("%Y-%m-%d")
            c.create_text(cx, y1 + 10, text="today" if today else time.strftime("%a", tm)[:2],
                          fill=ui.FG if today else ui.FAINT, font=(ui.SANS, 9))
            c.create_text(cx, y1 + 21, text=str(tm.tm_mday), fill=ui.FAINT, font=(ui.SANS, 8))
            if v["judged"]:
                pts.append((i, cx, y1 - (y1 - y0) * v["perfect"] / v["judged"]))
            self.hit.append((cx - step / 2, cx + step / 2, day, v))
        for (i0, xa, ya), (i1, xb, yb) in zip(pts, pts[1:]):
            if i1 == i0 + 1:                                     # only join days next to each other
                c.create_line(xa, ya, xb, yb, fill=ui.GOLD, width=2)
        for _, x, y in pts:
            c.create_oval(x - 3.5, y - 3.5, x + 3.5, y + 3.5, fill=ui.GOLD, outline=ui.PANEL, width=2)
        self.hl = c.create_rectangle(0, 0, 0, 0, outline="", fill="")
        c.bind("<Motion>", self._hover)
        c.bind("<Leave>", lambda e: self.info.config(text="Point at a day to see its numbers", fg=ui.FAINT))

    def _hover(self, e):
        for a, b, day, v in self.hit:
            if a <= e.x < b:
                tm = time.strptime(day, "%Y-%m-%d")
                bits = [f"{time.strftime('%A %-d %B', tm)}:", f"{v['caught']:,} caught"]
                if v["judged"]:
                    bits.append(f"{v['perfect'] / v['judged']:.0%} perfect")
                if v["lost"]:
                    bits.append(f"{v['lost']} got away")
                if not v["caught"] and not v["lost"]:
                    bits.append("no fishing")
                self.info.config(text="  ".join(bits[:1]) + " " + ", ".join(bits[1:]), fg=ui.FG)
                return


def _nice(v):
    for step in (10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000):
        if v <= step * 4:
            return step * 4
    return v


def _short(v):
    return f"{v / 1000:.0f}k" if v >= 1000 and v % 1000 == 0 else f"{v / 1000:.1f}k" if v >= 1000 else f"{v:.0f}"


if __name__ == "__main__":
    r = tk.Tk()
    r.withdraw()
    hw = HistoryWindow(r)
    hw.win.protocol("WM_DELETE_WINDOW", r.destroy)
    r.mainloop()
