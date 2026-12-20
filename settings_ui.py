"""Settings window for Fisch Macro: change the common options without editing config.json.

Opened from the ⚙ button on the status card (changes apply to the running macro where they can),
or on its own:  python settings_ui.py"""
import json
import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")

BG, PANEL, LINE, FG, DIM, FAINT = "#231b19", "#30251f", "#3d2f27", "#f6ead8", "#c4ae99", "#8f7a69"
ACCENT = "#93d69a"                                          # the same cosy colours as the window
SANS = "Avenir Next" if sys.platform == "darwin" else "DejaVu Sans"

# (key, label, kind, extra, help, needs_restart)
SECTIONS = [
    ("Fishing", [
        ("rod_key", "Rod hotbar slot", "choice", [str(i) for i in range(1, 10)],
         "Which hotbar key holds your rod.", False),
        ("max_hours", "Stop after (hours)", "number", (0, 48),
         "0 = keep going until you stop it.", False),
        ("anti_idle_secs", "Anti-AFK nudge every (s)", "number", (60, 900),
         "Small camera nudge so Roblox doesn't kick you for being idle.", False),
        ("corner_failsafe", "Mouse-in-corner emergency stop", "bool", None,
         "Move the mouse to the top-left corner to stop everything at once.", False),
        ("olymp_reels", "Olympus god fights", "bool", None,
         "Handle the long pale bar of the Olympian god fights.", False),
        ("bf_special", "Black Fairy special action", "bool", None,
         "Press the special-action key when the cleaver pops up.", False),
        ("bf_special_key", "Special action key", "choice", ["shift", "space", "e", "q", "f", "r"],
         "Must match the key you set in Fisch.", False),
    ]),
    ("AI helper (free, runs on this Mac)", [
        ("ai_enabled", "Use the AI helper", "bool", None,
         "Looks at the screen when something goes wrong (popups, disconnects) and fixes it.", True),
        ("ollama_model", "AI model", "choice", ["gemma3:4b", "gemma3:12b"],
         "4b is lighter (8 GB Macs), 12b is smarter (16 GB+).", True),
        ("ai_can_rejoin", "AI may rejoin the server", "bool", None,
         "Lets it rejoin when the game is frozen or disconnected.", False),
        ("rejoin", "Rejoin after many failed casts", "bool", None,
         "Rejoins the game by itself after a long run of failures.", False),
    ]),
    ("Learning & recording", [
        ("self_tune", "Self-tuning", "bool", None,
         "Tries small changes to its steering now and then, keeps what works.", False),
        ("reader_audit", "Pick the best reader per rod", "bool", None,
         "Checks its other ways of reading the reel against the game's progress bar and switches if one suits your rod better.", False),
        ("flight_recorder", "Save reel recordings", "bool", None,
         "Keeps pictures of recent reels in the debug folder (helps fix problems).", False),
        ("auto_update", "Check for updates", "bool", None,
         "Installs a newer version when it starts (and puts the old one back if it won't start).", False),
    ]),
    ("Look", [
        ("ui_scene", "Fishing animation", "bool", None,
         "The little cosy fishing scene in the window. Uses almost no power.", False),
        ("ui_sound", "Sound on a perfect catch", "bool", None,
         "A soft pop when a fish is caught perfectly.", False),
    ]),
]


def load_cfg():
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_cfg(changes):
    cfg = load_cfg()
    cfg.update(changes)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG_PATH)


class SettingsWindow:
    def __init__(self, parent=None, macro=None):
        self.macro = macro
        self.own_root = parent is None
        w = self.win = tk.Tk() if parent is None else tk.Toplevel(parent)
        w.title("Fisch Macro – Settings")
        w.configure(bg=BG)
        try:
            w.attributes("-topmost", True)
        except tk.TclError:
            pass
        cfg = dict(macro.cfg) if macro is not None else load_cfg()
        self.vars = {}
        tk.Label(w, text="Settings", fg=FG, bg=BG, font=(SANS, 18, "bold")).pack(anchor="w", padx=18, pady=(14, 2))
        tk.Label(w, text="Changes are saved to config.json.", fg=FAINT, bg=BG,
                 font=(SANS, 11)).pack(anchor="w", padx=18, pady=(0, 8))
        cols = tk.Frame(w, bg=BG)
        cols.pack(fill="both", padx=12)
        left, right = tk.Frame(cols, bg=BG), tk.Frame(cols, bg=BG)
        left.pack(side="left", fill="y", anchor="n")
        right.pack(side="left", fill="y", anchor="n")
        for n, (title, items) in enumerate(SECTIONS):
            box = tk.Frame(left if title in ("Fishing", "Look") else right, bg=PANEL, padx=14, pady=8)
            box.pack(fill="x", padx=6, pady=5)
            tk.Label(box, text=title, fg=ACCENT, bg=PANEL, font=(SANS, 12, "bold")).grid(
                row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
            for i, (key, label, kind, extra, help_, restart) in enumerate(items, start=1):
                tk.Label(box, text=label + ("  ↻" if restart else ""), fg=FG, bg=PANEL,
                         font=(SANS, 12), anchor="w").grid(row=2 * i - 1, column=0, sticky="w")
                tk.Label(box, text=help_, fg=FAINT, bg=PANEL, font=(SANS, 10), anchor="w",
                         wraplength=330, justify="left").grid(row=2 * i, column=0, sticky="w", pady=(0, 3))
                val = cfg.get(key)
                if kind == "bool":
                    v = tk.BooleanVar(value=bool(val) if val is not None else key == "auto_update")
                    cb = tk.Checkbutton(box, variable=v, bg=PANEL, activebackground=PANEL,
                                        highlightthickness=0)
                    cb.grid(row=2 * i - 1, column=1, sticky="e")
                elif kind == "choice":
                    opts = list(extra)
                    if val is not None and str(val) not in opts:
                        opts.insert(0, str(val))
                    v = tk.StringVar(value=str(val) if val is not None else opts[0])
                    om = tk.OptionMenu(box, v, *opts)
                    om.config(bg=PANEL, highlightthickness=0, width=9)
                    om.grid(row=2 * i - 1, column=1, sticky="e")
                else:
                    v = tk.StringVar(value=str(val if val is not None else extra[0]))
                    e = tk.Entry(box, textvariable=v, width=7, justify="right",
                                 bg="#1a1412", fg=FG, insertbackground=FG, relief="flat",
                                 highlightthickness=1, highlightbackground=LINE)
                    e.grid(row=2 * i - 1, column=1, sticky="e")
                box.grid_columnconfigure(0, weight=1)
                self.vars[key] = (v, kind, extra, restart)
        self.msg = tk.Label(w, text="↻ = applies after restarting the macro", fg=FAINT, bg=BG,
                            font=(SANS, 10))
        self.msg.pack(anchor="w", padx=18, pady=(6, 0))
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=18, pady=14)
        try:
            from ui import RoundButton
            RoundButton(row, "Save", self.save, bg="#5f9e6a", fg="#1d2a1f", width=96, height=30,
                        bold=True).pack(side="right")
            RoundButton(row, "Cancel", self.close, width=96, height=30).pack(side="right", padx=8)
        except Exception:
            tk.Button(row, text="Save", command=self.save, highlightbackground=BG, width=10).pack(side="right")
            tk.Button(row, text="Cancel", command=self.close, highlightbackground=BG, width=10).pack(side="right", padx=8)
        w.protocol("WM_DELETE_WINDOW", self.close)
        if self.own_root:
            w.mainloop()

    def save(self):
        changes, restart = {}, False
        for key, (v, kind, extra, needs) in self.vars.items():
            raw = v.get()
            if kind == "number":
                try:
                    num = float(raw)
                except ValueError:
                    self.msg.config(text=f"'{raw}' isn't a number", fg="#ef8a7a")
                    return
                lo, hi = extra
                num = min(max(num, lo), hi)
                raw = int(num) if num == int(num) else num
            old = (self.macro.cfg if self.macro is not None else load_cfg()).get(key)
            if raw != old:
                changes[key] = raw
                restart |= needs
        if changes:
            save_cfg(changes)
            if self.macro is not None:
                self.macro.cfg.update(changes)           # live for everything read each time
        self.msg.config(text=("Saved. Restart the macro for the ↻ ones." if restart else "Saved.")
                        if changes else "Nothing changed.", fg=ACCENT)
        self.win.after(900, self.close)

    def close(self):
        try:
            self.win.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    SettingsWindow()
