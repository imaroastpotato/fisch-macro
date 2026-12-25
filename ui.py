"""Fisch Macro status window (v2): a small always-on-top card.

Same job as the old Overlay in fisch_macro.py (which stays as a fallback): shows what the macro
is doing, the session's numbers, and has Start/Pause, Teach, Settings and Quit. Drag it anywhere;
the "–" button folds it down to one line. Only tkinter, nothing to install."""
import os
import sys
import time
import tkinter as tk

BG = "#231b19"          # card: warm cocoa
PANEL = "#30251f"       # inner panels
LINE = "#3d2f27"
FG = "#f6ead8"          # cream
DIM = "#c4ae99"
FAINT = "#8f7a69"
ACCENT = "#93d69a"      # soft sage green
WARN = "#f2b765"
BAD = "#ef8a7a"
GOLD = "#ffd36b"
SANS = "Avenir Next" if sys.platform == "darwin" else "DejaVu Sans"
ROUND = "Arial Rounded MT Bold" if sys.platform == "darwin" else "DejaVu Sans"
MONO = "Menlo" if sys.platform == "darwin" else "DejaVu Sans Mono"

# what the window says for each state: friendly words, not machine words
PHRASES = {
    "Paused": "Taking a break", "Waiting": "Waiting for a bite…", "Casting": "Casting out…",
    "Shaking": "A nibble!", "Reeling": "Reeling it in…", "Caught": "Got one!",
    "Lost": "It got away…", "Error": "Something's off", "Rejoining": "New server…",
    "Retrying": "Trying again…", "Thinking": "Having a think…", "AI": "Having a think…",
    "Teaching": "Watching you fish…",
}

STATE_COLORS = {
    "Paused": "#a39282", "Waiting": "#f2c46d", "Casting": "#8cc4f0", "Shaking": "#e3a5e6",
    "Reeling": "#93d69a", "Caught": "#ffd36b", "Error": "#ef8a7a", "Rejoining": "#f2a86d",
    "Thinking": "#9fdcd6", "AI": "#9fdcd6", "Teaching": "#f5a3c2", "Lost": "#f2a86d",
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


def mail_draft(path, subject="Fisch reels"):
    """Open a NEW Mail message with the file attached and the subject filled in. It is only a
    draft: the person types the address and presses Send themselves."""
    import subprocess
    if os.environ.get("FM_NO_MAIL") == "1":
        return "blocked"
    p = path.replace("\\", "\\\\").replace('"', '\\"')
    script = (f'tell application "Mail"\n'
              f'  set m to make new outgoing message with properties {{subject:"{subject}", visible:true}}\n'
              f'  tell content of m to make new attachment with properties {{file name:(POSIX file "{p}")}} '
              f'at after the last paragraph\n'
              f'  activate\n'
              f'end tell')
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, timeout=20)
        if r.returncode == 0:
            return "ok"
    except Exception:
        pass
    try:                                    # no permission for Mail: a plain new message with it
        subprocess.Popen(["open", "-a", "Mail", path])
        return "plain"
    except Exception:
        return "failed"


def changes_since(changelog, seen, now):
    """The CHANGELOG sections newer than version `seen` (all of `now`'s if seen is None).
    Sections start with '## x.y.z'; '-dev' and '(not released yet)' are ignored."""
    def key(v):
        try:
            return tuple(int(x) for x in v.replace("-dev", "").split("."))
        except ValueError:
            return None
    out, take = [], False
    cur, low = key(now), key(seen) if seen else None
    for line in changelog.split("\n"):
        if line.startswith("## "):
            v = key(line[3:].split()[0])
            take = v is not None and cur is not None and v <= cur and (low is None and v == cur or
                                                                      low is not None and v > low)
            if take:
                out.append("## " + line[3:].split()[0])
            continue
        if take and line.strip():
            line = line.replace("**", "").rstrip()
            if line.startswith("  ") and out and not out[-1].startswith("## "):
                out[-1] += " " + line.strip()          # a wrapped line: join it to its point
            else:
                out.append(line)
    return "\n".join(out).strip()


def _lighter(hexcol, f=1.18):
    c = hexcol.lstrip("#")
    r, g, b = (min(255, int(int(c[i:i + 2], 16) * f + 8)) for i in (0, 2, 4))
    return f"#{r:02x}{g:02x}{b:02x}"


def _rrect(cv, x0, y0, x1, y1, r, **kw):
    """A rounded rectangle on a canvas (a smoothed polygon)."""
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
           x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return cv.create_polygon(pts, smooth=True, **kw)


class RoundButton(tk.Canvas):
    """A soft pill-shaped button."""

    def __init__(self, parent, text, command, bg=PANEL, fg=FG, width=90, height=32, bold=False, parent_bg=BG,
                 font=None):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0,
                         cursor="hand2")
        self._bg, self._fg, self._cmd, self._text = bg, fg, command, text
        self._bw, self._bh = width, height
        self._shape = _rrect(self, 1, 1, width - 1, height - 1, height / 2 - 1, fill=bg, outline="")
        self._label = self.create_text(width / 2, height / 2, text=text, fill=fg,
                                       font=font or ((ROUND, 12) if bold else (SANS, 12, "bold")))
        self.bind("<Enter>", lambda e: self.itemconfig(self._shape, fill=_lighter(self._bg, 1.12)))
        self.bind("<Leave>", lambda e: self.itemconfig(self._shape, fill=self._bg))
        self.bind("<ButtonRelease-1>", lambda e: self._cmd())
        self.bind("<Configure>", self._resize)

    def _resize(self, e):
        if e.width != self._bw:
            self._bw = e.width
            self.delete(self._shape)
            self._shape = _rrect(self, 1, 1, e.width - 1, self._bh - 1, self._bh / 2 - 1, fill=self._bg, outline="")
            self.tag_lower(self._shape)
            self.coords(self._label, e.width / 2, self._bh / 2)

    def cget(self, key):
        return self._text if key == "text" else super().cget(key)

    def set_text(self, text):
        if text != self._text:
            self._text = text
            self.itemconfig(self._label, text=text)

    def set_colors(self, bg, fg=None):
        if bg != self._bg or (fg and fg != self._fg):
            self._bg, self._fg = bg, fg or self._fg
            self.itemconfig(self._shape, fill=bg)
            self.itemconfig(self._label, fill=self._fg)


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

        # header: soft status dot + a friendly line, small buttons on the right
        top = tk.Frame(self.card, bg=BG, width=316, height=30)
        top.pack(fill="x")
        top.pack_propagate(False)                  # a long phrase never makes the window jump
        self.dot = tk.Canvas(top, width=14, height=14, bg=BG, highlightthickness=0)
        self.dot_id = self.dot.create_oval(2, 2, 12, 12, fill=STATE_COLORS["Paused"], outline="")
        self.dot.pack(side="left", padx=(0, 6))
        self.state = tk.Label(top, text=PHRASES["Paused"], fg=FG, bg=BG, font=(ROUND, 14))
        self.state.pack(side="left")
        self.fold_btn = FlatButton(top, "–", self.toggle_compact, bg=BG, fg=FAINT)
        self.fold_btn.pack(side="right")
        FlatButton(top, "⚙", self.open_settings, bg=BG, fg=FAINT).pack(side="right")
        FlatButton(top, "📖", self.open_guide, bg=BG, fg=FAINT).pack(side="right")
        FlatButton(top, "📊", self.open_history, bg=BG, fg=FAINT).pack(side="right")

        sub = tk.Frame(self.card, bg=BG)
        sub.pack(fill="x", pady=(1, 8))
        self.detail = tk.Label(sub, text="", fg=DIM, bg=BG, font=(SANS, 11), anchor="w", width=30)
        self.detail.pack(side="left", fill="x", expand=True)
        self.timer = tk.Label(sub, text="", fg=FAINT, bg=BG, font=(SANS, 11))
        self.timer.pack(side="right")

        # body (hidden in compact mode)
        self.body = tk.Frame(self.card, bg=BG)
        self.body.pack(fill="x")

        # the cosy fishing scene (Settings > Look > Fishing animation)
        self.scene = None
        try:
            import ui_scene
            self.scene = ui_scene.Scene(self.body, self.m, bg=BG)
            self.scene.frame.pack(fill="x")
            self.scene_shown = True
        except Exception:
            self.scene = None                        # never let a drawing break the macro

        # numbers on a soft rounded panel
        SW = 316
        self.stats = tk.Canvas(self.body, width=SW, height=70, bg=BG, highlightthickness=0, bd=0)
        self.stats.pack(fill="x", pady=(8, 0))
        _rrect(self.stats, 0, 0, SW, 70, 14, fill=PANEL, outline="")
        self.big = {}
        for i, (key, cap) in enumerate((("caught", "fish caught"), ("perfect", "perfect"), ("rate", "per hour"))):
            x = SW * (i + 0.5) / 3
            self.big[key] = self.stats.create_text(x, 25, text="0", fill=FG, font=(ROUND, 20))
            self.stats.create_text(x, 47, text=cap, fill=FAINT, font=(SANS, 10))
        _rrect(self.stats, 16, 59, SW - 16, 64, 2.5, fill=LINE, outline="")
        self.bar_w = SW - 32
        self.bar_id = self.stats.create_line(0, 0, 0, 0)

        # two quiet lines instead of a table
        self.info = {}
        lines = tk.Frame(self.body, bg=BG)
        lines.pack(fill="x", pady=(8, 0))
        for key in ("last", "status"):
            lab = tk.Label(lines, text="", fg=DIM, bg=BG, font=(SANS, 11), anchor="w")
            lab.pack(fill="x")
            self.info[key] = lab
        self.info["rod"] = self.info["status"]            # rod + status share one line

        btns = tk.Frame(self.body, bg=BG)
        btns.pack(fill="x", pady=(10, 0))
        self.toggle_btn = RoundButton(btns, "▶  Start fishing", self.m.toggle, bg="#5f9e6a", fg="#1d2a1f",
                                      width=150, bold=True)
        self.toggle_btn.pack(side="left", fill="x", expand=True)
        RoundButton(btns, "Teach", self.m.toggle_teach, width=72).pack(side="left", padx=(6, 0))
        # the session window: catches so far + "Make tuning file"
        RoundButton(btns, "Session", lambda: self.popup(self.m.summary_text()), width=80).pack(side="left", padx=(6, 0))
        try:
            import update
            ver = "v" + update.version_name()
        except Exception:
            ver = ""
        self.hint = tk.Label(self.body, text="F6 start / pause   ·   F7 quit   ·   F8 teach",
                             fg=FAINT, bg=BG, font=(SANS, 10))
        self.hint.pack(pady=(9, 0))
        self.version_lbl = None
        if ver:
            self.version_lbl = tk.Label(self.body, text=ver, fg=FAINT, bg=BG, font=(SANS, 9))
            self.version_lbl.pack(pady=(1, 0))
        self._scene_check()

        self.root.after(1500, self.whats_new)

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

    def whats_new(self, force=False):
        """Once after an update: what changed since the version you had (from CHANGELOG.md)."""
        try:
            import update
            here = os.path.dirname(os.path.abspath(__file__))
            seen_p = os.path.join(here, ".seen_version")
            now = update.version_name()
            seen = open(seen_p).read().strip() if os.path.exists(seen_p) else None
            old_p = os.path.join(here, ".update-backup", "version_name.txt")
            if seen is None and os.path.exists(old_p) and time.time() - os.path.getmtime(old_p) < 3 * 86400:
                seen = open(old_p).read().strip()      # updated from a version without this window
            if not force:
                with open(seen_p, "w") as f:
                    f.write(now)
                if seen is None or seen == now or os.environ.get("FM_NO_WHATS_NEW") == "1":
                    return                      # first install, or nothing new
            text = changes_since(open(os.path.join(here, "CHANGELOG.md")).read(), seen if not force else None, now)
            if not text:
                return
        except Exception:
            return
        w = tk.Toplevel(self.root)
        w.title("Fisch Macro – what's new")
        w.configure(bg=BG)
        w.attributes("-topmost", True)
        w.resizable(False, False)
        w.geometry(f"+{self.root.winfo_x() + self.root.winfo_width() + 10}+{self.root.winfo_y()}")
        box = tk.Frame(w, bg=BG, padx=18, pady=14)
        box.pack()
        tk.Label(box, text=f"✨  What's new in v{now.replace('-dev', '')}", fg=FG, bg=BG,
                 font=(ROUND, 16)).pack(anchor="w")
        tk.Label(box, text="Your macro updated itself. Here's what changed:", fg=DIM, bg=BG,
                 font=(SANS, 11)).pack(anchor="w", pady=(2, 10))
        rows = sum(len(x) // 74 + 1 for x in text.split("\n"))
        t = tk.Text(box, width=58, height=min(24, rows), bg=PANEL, fg=FG, font=(SANS, 12),
                    relief="flat", highlightthickness=0, wrap="word", padx=12, pady=10, spacing1=2, spacing3=4)
        t.tag_configure("head", font=(ROUND, 13), foreground=GOLD, spacing1=8)
        t.tag_configure("item", lmargin1=0, lmargin2=17)
        for line in text.split("\n"):
            if line.startswith("## "):
                t.insert("end", line[3:] + "\n", "head")
            else:
                t.insert("end", ("•  " + line[2:] if line.startswith("- ") else line) + "\n", "item")
        t.config(state="disabled")
        t.pack()
        RoundButton(box, "Lovely, thanks", w.destroy, width=130, height=30, bold=True,
                    bg="#5f9e6a", fg="#1d2a1f").pack(anchor="e", pady=(12, 0))
        return w

    def open_history(self):
        try:
            import history_ui
            history_ui.HistoryWindow(self.root, self.m)
        except Exception as ex:                       # never let the history break fishing
            self.popup(f"The history couldn't open:\n{ex}")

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
                    if sys.platform == "darwin" and not getattr(self, "_mail_btn", None):
                        self._mail_btn = RoundButton(note.master, "✉  Email it", lambda: mail_draft(path),
                                                     width=110, height=28)
                        self._mail_btn.pack(anchor="w", padx=14, pady=(0, 12))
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
                self.scene.frame.pack(fill="x", before=self.stats)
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

    def _sound_check(self):
        """Settings > Look > Sound on a perfect catch: a soft pop (macOS), never during tests."""
        m = self.m
        seen = getattr(self, "_snd_seen", None)
        now = (m.catches, m.perfects)
        self._snd_seen = now
        if seen is None or not m.cfg.get("ui_sound", False) or now[1] <= seen[1]:
            return
        if sys.platform == "darwin" and os.environ.get("FM_NO_SOUND") != "1":
            try:
                import subprocess
                subprocess.Popen(["afplay", "-v", "0.35", "/System/Library/Sounds/Pop.aiff"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass

    def _refresh(self):
        m = self.m
        self._sound_check()
        running = m.active.is_set() or m.teaching.is_set()
        color = STATE_COLORS.get(m.state, "#ffffff")
        self.pulse = (self.pulse + 1) % 10
        self.dot.itemconfig(self.dot_id, fill=color if not (running and self.pulse >= 5) else BG)
        self.state.config(text=PHRASES.get(m.state, m.state))
        up = time.time() - m.started_at if m.started_at else 0
        self.timer.config(text=fmt_dur(up) if up else "")
        if not m.hotkeys_ok:
            self.detail.config(text="Hotkeys are off – use the buttons", fg=WARN)
        elif getattr(m, "slow_note", "") and m.state != "Reeling":
            self.detail.config(text=m.slow_note[:46], fg=WARN)
        else:
            d = m.detail or ("Press F6 or Start when you're ready" if not running else "")
            self.detail.config(text=d[:46], fg=DIM)
        caught = m.catches
        perfect = m.perfects / caught if caught else 0.0
        sc = self.stats
        sc.itemconfig(self.big["caught"], text=str(caught))
        sc.itemconfig(self.big["perfect"], text=f"{perfect:.0%}" if caught else "—",
                      fill=GOLD if perfect >= 0.9 else ACCENT if perfect >= 0.75
                      else WARN if perfect >= 0.5 or not caught else BAD)
        sc.itemconfig(self.big["rate"], text=f"{caught / (up / 3600):.0f}" if up > 300 else "—")
        w = max(int(self.bar_w * perfect), 5) if caught else 0
        if w != getattr(self, "_bar_drawn", None):
            self._bar_drawn = w
            sc.delete(self.bar_id)
            self.bar_id = (_rrect(sc, 16, 59, 16 + w, 64, 2.5, fill=ACCENT if perfect >= 0.75 else WARN, outline="")
                           if w else sc.create_line(0, 0, 0, 0))
        named = getattr(m, "named", None) or []
        last = named[-1][0] if named else None
        if last:
            self.info["last"].config(text=f"🐟  Last catch: {last[:24]}  ·  {ago(m.last_catch)}")
        else:
            self.info["last"].config(text="🐟  No fish yet this session")
        bits = [(m.rod or "reading your hotbar…")[:24]]
        if m.lost:
            bits.append(f"{m.lost} got away")
        if m.fail_streak:
            bits.append(f"{m.fail_streak} misses in a row")
        if m.rejoins:
            bits.append(f"{m.rejoins} rejoins")
        if not m.brain.status.startswith("off"):
            bits.append("AI helper on")
        self.info["status"].config(text="🎣  " + "  ·  ".join(bits), fg=WARN if m.fail_streak >= 3 else DIM)
        if m.active.is_set():
            self.toggle_btn.set_text("❚❚  Pause")
            self.toggle_btn.set_colors("#4a3a31", FG)
        else:
            self.toggle_btn.set_text("▶  Start fishing")
            self.toggle_btn.set_colors("#5f9e6a", "#1d2a1f")
