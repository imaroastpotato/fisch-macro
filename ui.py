"""Fisch Macro status window (v2): a small always-on-top card.

Same job as the old Overlay in fisch_macro.py (which stays as a fallback): shows what the macro
is doing, the session's numbers, and has Start/Pause, Teach, Settings and Quit. Drag it anywhere;
the "–" button folds it down to one line. Only tkinter, nothing to install."""
import os
import sys
import time
import tkinter as tk

BG = "#121418"          # card
PANEL = "#1b1e24"       # inner panels
LINE = "#262a32"
FG = "#e8eaee"
DIM = "#8b919c"
FAINT = "#5d636e"
ACCENT = "#3ddc84"
WARN = "#ffb347"
BAD = "#ff6b6b"
SANS = "Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans"
MONO = "Menlo" if sys.platform == "darwin" else "DejaVu Sans Mono"

STATE_COLORS = {
    "Paused": "#8a8f98", "Waiting": "#e0b341", "Casting": "#4aa8ff", "Shaking": "#c77dff",
    "Reeling": "#3ddc84", "Caught": "#ffd166", "Error": "#ff5c5c", "Rejoining": "#ff8c42",
    "Thinking": "#5ce1e6", "AI": "#5ce1e6", "Teaching": "#ff4fa3", "Lost": "#ff8c42",
}


def fmt_dur(secs):
    secs = int(max(secs, 0))
    h, m, s = secs // 3600, secs // 60 % 60, secs % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def ago(t):
    if not t:
        return "—"
    s = time.time() - t
    return "just now" if s < 10 else f"{int(s)}s ago" if s < 60 else f"{int(s // 60)}m ago"


class FlatButton(tk.Label):
    """A coloured button that looks the same everywhere (macOS ignores tk.Button colours)."""

    def __init__(self, parent, text, command, bg=PANEL, fg=FG, hover=None, bold=False, **kw):
        super().__init__(parent, text=text, bg=bg, fg=fg, cursor="hand2", padx=10, pady=5,
                         font=(SANS, 12, "bold" if bold else "normal"), **kw)
        self._bg, self._hover, self._cmd = bg, hover or _lighter(bg), command
        self.bind("<Enter>", lambda e: self.config(bg=self._hover))
        self.bind("<Leave>", lambda e: self.config(bg=self._bg))
        self.bind("<ButtonRelease-1>", lambda e: self._cmd())

    def set_colors(self, bg, fg=None):
        self._bg, self._hover = bg, _lighter(bg)
        self.config(bg=bg, fg=fg or self.cget("fg"))


def _lighter(hexcol, f=1.18):
    c = hexcol.lstrip("#")
    r, g, b = (min(255, int(int(c[i:i + 2], 16) * f + 8)) for i in (0, 2, 4))
    return f"#{r:02x}{g:02x}{b:02x}"


class Overlay:
    W = 300

    def __init__(self, macro):
        self.m = macro
        r = self.root = tk.Tk()
        r.title("Fisch Macro")
        r.protocol("WM_DELETE_WINDOW", self.m.stop)   # the red close button quits the macro
        r.resizable(False, False)
        r.attributes("-topmost", True)
        try:
            r.attributes("-alpha", 0.95)
        except tk.TclError:
            pass
        r.configure(bg=LINE)
        r.geometry("+16+40")
        self.compact = False
        self.pulse = 0
        self.card = tk.Frame(r, bg=BG, padx=12, pady=10)
        self.card.pack(padx=1, pady=1)              # 1 px border in LINE colour

        # header: status dot + state, then small buttons
        top = tk.Frame(self.card, bg=BG)
        top.pack(fill="x")
        self.dot = tk.Canvas(top, width=12, height=12, bg=BG, highlightthickness=0)
        self.dot_id = self.dot.create_oval(1, 1, 11, 11, fill="#8a8f98", outline="")
        self.dot.pack(side="left", padx=(0, 7))
        self.state = tk.Label(top, text="Paused", fg=FG, bg=BG, font=(SANS, 15, "bold"))
        self.state.pack(side="left")
        self.timer = tk.Label(top, text="", fg=FAINT, bg=BG, font=(MONO, 11))
        self.timer.pack(side="left", padx=(8, 0))
        self.fold_btn = FlatButton(top, "–", self.toggle_compact, bg=BG, fg=DIM)
        self.fold_btn.pack(side="right")
        FlatButton(top, "⚙", self.open_settings, bg=BG, fg=DIM).pack(side="right")
        FlatButton(top, "📖", self.open_guide, bg=BG, fg=DIM).pack(side="right")

        self.detail = tk.Label(self.card, text="", fg=DIM, bg=BG, font=(SANS, 11), anchor="w",
                               width=34)
        self.detail.pack(fill="x", pady=(2, 8))

        # body (hidden in compact mode)
        self.body = tk.Frame(self.card, bg=BG)
        self.body.pack(fill="x")
        stats = tk.Frame(self.body, bg=BG)
        stats.pack(fill="x")
        self.big = {}
        for i, (key, cap) in enumerate((("caught", "caught"), ("perfect", "perfect"),
                                        ("rate", "per hour"))):
            cell = tk.Frame(stats, bg=PANEL, padx=8, pady=6)
            cell.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            stats.grid_columnconfigure(i, weight=1, uniform="s")
            v = tk.Label(cell, text="0", fg=FG, bg=PANEL, font=(SANS, 20, "bold"))
            v.pack()
            tk.Label(cell, text=cap, fg=FAINT, bg=PANEL, font=(SANS, 10)).pack()
            self.big[key] = v
        # perfect-rate bar
        self.bar = tk.Canvas(self.body, height=4, bg=PANEL, highlightthickness=0, width=self.W - 24)
        self.bar.pack(fill="x", pady=(8, 8))
        self.bar_id = self.bar.create_rectangle(0, 0, 0, 4, fill=ACCENT, outline="")

        info = tk.Frame(self.body, bg=BG)
        info.pack(fill="x")
        self.info = {}
        for key, cap in (("last", "Last fish"), ("rod", "Rod"), ("status", "Status")):
            row = tk.Frame(info, bg=BG)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=cap, fg=FAINT, bg=BG, font=(SANS, 11), width=8, anchor="w").pack(side="left")
            lab = tk.Label(row, text="—", fg=FG, bg=BG, font=(SANS, 11), anchor="w")
            lab.pack(side="left", fill="x")
            self.info[key] = lab

        btns = tk.Frame(self.body, bg=BG)
        btns.pack(fill="x", pady=(10, 0))
        self.toggle_btn = FlatButton(btns, "▶  Start", self.m.toggle, bg="#1f6f45", bold=True)
        self.toggle_btn.pack(side="left", fill="x", expand=True)
        FlatButton(btns, "Teach", self.m.toggle_teach).pack(side="left", padx=(6, 0))
        # the session window: catches so far + "Make tuning file"
        FlatButton(btns, "Session", lambda: self.popup(self.m.summary_text())).pack(side="left", padx=(6, 0))
        try:
            import update
            ver = "v" + update.version_name()
        except Exception:
            ver = ""
        self.hint = tk.Label(self.body, text="F6 start / pause   ·   F7 quit   ·   F8 teach",
                             fg=FAINT, bg=BG, font=(SANS, 10))
        if ver:                                      # version, right under the keys
            tk.Label(self.body, text=ver, fg=FAINT, bg=BG, font=(SANS, 9)).pack(side="bottom", pady=(2, 0))
        self.hint.pack(pady=(8, 0))

        # the little animated fishing scene (Settings: ui_scene false turns it off)
        self.scene = None
        try:
            import ui_scene
            self.scene = ui_scene.Scene(self.body, self.m, bg=BG)
            self.scene.frame.pack(fill="x", pady=(10, 0))
            self.scene_shown = True
            self._scene_check()
        except Exception:
            self.scene = None                        # never let a drawing break the macro

        for w in (self.card, top, self.state, self.detail, self.timer):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._drag)
        self.tick()

    # ------------------------------------------------------------------ actions
    def toggle_compact(self):
        self.compact = not self.compact
        if self.compact:
            self.body.pack_forget()
            self.fold_btn.config(text="+")
        else:
            self.body.pack(fill="x")
            self.fold_btn.config(text="–")

    def open_settings(self):
        try:
            import settings_ui
            settings_ui.SettingsWindow(self.root, self.m)
        except Exception as ex:                       # never let the settings break fishing
            self.popup(f"Settings couldn't open:\n{ex}")

    def open_guide(self):
        try:
            import guide_ui
            guide_ui.GuideWindow(self.root, self.m)
        except Exception as ex:                       # never let the guide break fishing
            self.popup(f"The guide couldn't open:\n{ex}")

    def popup(self, text, final=False):
        """Window with what was caught. final=True: closing it quits."""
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
                 fg=FG, bg=BG, font=(SANS, 14, "bold")).pack(anchor="w", padx=14, pady=(12, 6))
        lines = text.count("\n") + 1
        box = tk.Text(w, width=48, height=min(max(lines, 3), 22), bg=PANEL, fg="#d6dae2",
                      font=(MONO, 11), relief="flat", highlightthickness=0, wrap="none",
                      padx=8, pady=6)
        box.insert("1.0", text)
        box.config(state="disabled")
        box.pack(padx=14)
        close = self.root.destroy if final else w.destroy
        note = tk.Label(w, text="", fg=DIM, bg=BG, font=(SANS, 11), justify="left", wraplength=420)
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=12)
        FlatButton(row, "Close & quit" if final else "Close", close).pack(side="right")
        FlatButton(row, "Make tuning file", lambda: self._make_pack(note)).pack(side="left")
        note.pack(anchor="w", padx=14, pady=(0, 12))
        w.protocol("WM_DELETE_WINDOW", close)
        if final:
            self.root.withdraw()

    def _make_pack(self, note):
        """The session's reels as one small file on the Desktop, to send to whoever tunes the
        macro (reel_pack.py)."""
        if getattr(self, "_packing", False):
            return
        self._packing = True
        note.config(text="Making the file…", fg=DIM)
        m = self.m
        try:
            summary = m.summary_text()
        except Exception:
            summary = ""
        try:
            import update
            version = f"{update.version_name()} (build {update.local_version()})"
        except Exception:
            version = ""

        box = {}

        def work():                       # background thread: no tk calls in here
            try:
                import reel_pack
                # this session, or the last 12 hours (people often reopen the macro to press it)
                since = min(getattr(m, "session_t0", time.time()), time.time() - 12 * 3600)
                box["res"] = reel_pack.make_pack(since, summary, version)
            except Exception as ex:
                box["res"] = (None, f"couldn't make it: {ex}")

        def check():                      # main thread: show the result when it's there
            if "res" not in box:
                try:
                    self.root.after(200, check)
                except tk.TclError:
                    self._packing = False
                return
            self._packing = False
            path, msg = box["res"]
            try:
                if path:
                    note.config(fg=FG, text=f"Saved on your Desktop: {os.path.basename(path)}\n{msg}.\n"
                                            f"Send this file to the friend who tunes your macro "
                                            f"(Discord, AirDrop or email).")
                    try:
                        import subprocess
                        subprocess.Popen(["open", "-R", path])     # show it in Finder (macOS)
                    except Exception:
                        pass
                else:
                    note.config(fg=FG, text="No file: " + msg)
            except tk.TclError:
                pass
        import threading
        threading.Thread(target=work, daemon=True).start()
        self.root.after(200, check)

    def _start_drag(self, e):
        self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def _drag(self, e):
        self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    # ------------------------------------------------------------------ refresh
    def _scene_check(self):
        """Settings > Look > Fishing animation: hide / show it without a restart."""
        want = bool(self.m.cfg.get("ui_scene", True))
        if self.scene and want != self.scene_shown:
            if want:
                self.scene.frame.pack(fill="x", pady=(10, 0), after=self.hint)
            else:
                self.scene.frame.pack_forget()
            self.scene.paused = not want
            self.scene_shown = want

    def tick(self):
        m = self.m
        if m.quit.is_set():
            if (m.catches or m.lost) and not getattr(self, "final", False):
                self.final = True
                import logging
                logging.getLogger("fisch").info("session summary:\n%s", m.summary_text())
                self.popup(m.summary_text(), final=True)
                return
            if not getattr(self, "final", False):
                self.root.destroy()
            return
        if m.show_summary:
            text, m.show_summary = m.show_summary, None
            self.popup(text)
        try:
            self._refresh()
            self._scene_check()
        except Exception:
            pass                                       # a display hiccup must never stop fishing
        self.root.after(100, self.tick)

    def _refresh(self):
        m = self.m
        running = m.active.is_set() or m.teaching.is_set()
        color = STATE_COLORS.get(m.state, "#ffffff")
        self.pulse = (self.pulse + 1) % 10
        self.dot.itemconfig(self.dot_id, fill=color if not (running and self.pulse >= 5) else BG)
        self.state.config(text=m.state)
        up = time.time() - m.started_at if m.started_at else 0
        self.timer.config(text=fmt_dur(up) if up else "")
        self.detail.config(text=((m.detail or "")[:44] if m.hotkeys_ok
                                 else "Hotkeys are off – use the buttons"),
                           fg=DIM if m.hotkeys_ok else WARN)
        caught = m.catches
        perfect = m.perfects / caught if caught else 0.0
        self.big["caught"].config(text=str(caught))
        self.big["perfect"].config(text=f"{perfect:.0%}" if caught else "—",
                                   fg=ACCENT if perfect >= 0.8 else WARN if perfect >= 0.5 or not caught else BAD)
        self.big["rate"].config(text=f"{caught / (up / 3600):.0f}" if up > 300 else "—")
        wbar = max(self.bar.winfo_width(), 1)
        self.bar.coords(self.bar_id, 0, 0, int(wbar * perfect), 4)
        self.bar.itemconfig(self.bar_id, fill=ACCENT if perfect >= 0.8 else WARN)
        named = getattr(m, "named", None) or []
        last = named[-1][0] if named else None
        self.info["last"].config(text=f"{last[:24]}  ·  {ago(m.last_catch)}" if last else ago(m.last_catch))
        self.info["rod"].config(text=(m.rod or "reading the hotbar…")[:30])
        bits = []
        if m.lost:
            bits.append(f"{m.lost} lost")
        if m.fail_streak:
            bits.append(f"{m.fail_streak} misses in a row")
        if m.rejoins:
            bits.append(f"{m.rejoins} rejoins")
        ai_on = not m.brain.status.startswith("off")
        bits.append("AI helper on" if ai_on else "AI helper off")
        self.info["status"].config(text="  ·  ".join(bits), fg=WARN if m.fail_streak >= 3 else FG)
        if m.active.is_set():
            self.toggle_btn.config(text="❚❚  Pause")
            self.toggle_btn.set_colors("#3a3f4a")
        else:
            self.toggle_btn.config(text="▶  Start")
            self.toggle_btn.set_colors("#1f6f45")
