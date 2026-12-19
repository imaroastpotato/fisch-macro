"""Fisch Macro setup wizard for macOS.

Walks through everything the macro needs, one step at a time:
Python packages -> Ollama + the AI model -> macOS permissions -> Roblox -> self-test.
Every step re-checks itself, so it is safe to run again any time (it then works as a repair tool).

Started by "Install Fisch Macro.command". `python installer.py --check` prints the checks without a window.
"""
import importlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
VENV_PY = os.path.join(HERE, ".venv", "bin", "python")
CONFIG_PATH = os.path.join(HERE, "config.json")
OLLAMA_URL = "http://localhost:11434"
PACKAGES = [  # (import name, pip name, needed?)
    ("numpy", "numpy", True), ("mss", "mss", True), ("PIL", "pillow", True),
    ("Quartz", "pyobjc-framework-Quartz", True), ("AppKit", "pyobjc-framework-Cocoa", True),
    ("Vision", "pyobjc-framework-Vision", False), ("tkinter", None, True),
]
SMALL, BIG = "gemma3:4b", "gemma3:12b"
MODELS = {SMALL: "about 3 GB download, runs fine on 8 GB Macs (recommended: the macro only "
                 "asks the AI now and then)",
          BIG: "about 8 GB download, a bit smarter, needs 16 GB memory"}
SETTINGS = {
    "screen": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    "access": "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    "input": "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent",
}


# ---------------------------------------------------------------- checks (no window needed)

def sh(*cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ""


def ram_gb():
    try:
        return int(sh("sysctl", "-n", "hw.memsize")) / 2**30
    except ValueError:
        return 0


def free_gb():
    return shutil.disk_usage(os.path.expanduser("~")).free / 2**30


def missing_packages():
    out = []
    for mod, pip, need in PACKAGES:
        try:
            importlib.import_module(mod)
        except Exception:
            out.append((mod, pip, need))
    return out


def host_app():
    """The app macOS gives the permissions to: the terminal (or app) that started us."""
    if os.environ.get("FISCH_HOST_APP"):          # started from Fisch Macro.app
        return os.environ["FISCH_HOST_APP"]
    tp = os.environ.get("TERM_PROGRAM", "")
    names = {"ghostty": "Ghostty", "Apple_Terminal": "Terminal", "iTerm.app": "iTerm",
             "vscode": "Visual Studio Code", "WarpTerminal": "Warp"}
    return names.get(tp, tp or "Terminal")


def ollama_path():
    for p in (shutil.which("ollama"), "/opt/homebrew/bin/ollama", "/usr/local/bin/ollama",
              "/Applications/Ollama.app/Contents/Resources/ollama"):
        if p and os.path.exists(p):
            return p
    return None


def ollama_running():
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=2) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except Exception:
        return None


def wanted_model():
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f).get("ollama_model", "gemma3:12b")
    except Exception:
        return "gemma3:12b"


def set_model(name):
    try:
        with open(CONFIG_PATH) as f:
            cfg = json.load(f)
    except Exception:
        cfg = {}
    cfg["ollama_model"] = name
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG_PATH)


def model_present(names, model):
    if names is None:
        return False
    base = model if ":" in model else model + ":latest"
    return base in names


def permissions():
    try:
        import Quartz as Q
        return {"screen": bool(Q.CGPreflightScreenCaptureAccess()),
                "access": bool(Q.CGPreflightPostEventAccess()),
                "input": bool(Q.CGPreflightListenEventAccess())}
    except Exception:
        return {"screen": False, "access": False, "input": False}


def ask_permission(which):
    try:
        import Quartz as Q
        {"screen": Q.CGRequestScreenCaptureAccess, "access": Q.CGRequestPostEventAccess,
         "input": Q.CGRequestListenEventAccess}[which]()
    except Exception:
        pass


def roblox_installed():
    return any(os.path.exists(p) for p in ("/Applications/Roblox.app",
                                           os.path.expanduser("~/Applications/Roblox.app")))


def roblox_running():
    return bool(sh("pgrep", "-x", "RobloxPlayer"))


def screen_test():
    """Grab a bit of the screen: is it real pixels (not blank because of no permission)? How fast?"""
    try:
        import numpy as np
        import Quartz as Q
        b = Q.CGDisplayBounds(Q.CGMainDisplayID())
        rect = Q.CGRectMake(0, 0, b.size.width, b.size.height)
        t = time.perf_counter()
        for _ in range(5):
            img = Q.CGWindowListCreateImage(rect, Q.kCGWindowListOptionOnScreenOnly,
                                            Q.kCGNullWindowID, Q.kCGWindowImageDefault)
        ms = (time.perf_counter() - t) / 5 * 1000
        w, h = Q.CGImageGetWidth(img), Q.CGImageGetHeight(img)
        data = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(img))
        a = np.frombuffer(data, np.uint8)
        return float(a[::97].std()) > 3, ms, (w, h)
    except Exception as ex:
        return False, 0, str(ex)


def display_info():
    try:
        import AppKit
        s = AppKit.NSScreen.mainScreen()
        hz = int(s.maximumFramesPerSecond()) if hasattr(s, "maximumFramesPerSecond") else 0
        f = s.frame().size
        return f"{int(f.width)}x{int(f.height)} at {hz} Hz" if hz else f"{int(f.width)}x{int(f.height)}"
    except Exception:
        return "unknown"


def check_all():
    names = ollama_running()
    model = wanted_model()
    return {
        "mac": sh("sw_vers", "-productVersion"), "chip": sh("uname", "-m"),
        "ram": ram_gb(), "disk": free_gb(), "python": sys.version.split()[0],
        "in_venv": sys.prefix != sys.base_prefix, "missing": missing_packages(),
        "ollama": ollama_path(), "ollama_on": names is not None, "model": model,
        "model_ok": model_present(names, model), "perms": permissions(),
        "roblox": roblox_installed(), "host": host_app(), "display": display_info(),
    }


def print_check():
    c = check_all()
    ok = lambda b: "OK  " if b else "NO  "
    print(f"macOS {c['mac']} ({c['chip']}), {c['ram']:.0f} GB RAM, {c['disk']:.0f} GB free, "
          f"screen {c['display']}")
    print(f"[{ok(not [m for m in c['missing'] if m[2]])}] python packages "
          f"{', '.join(m[1] or m[0] for m in c['missing']) or ''}")
    print(f"[{ok(c['ollama'])}] Ollama installed   [{ok(c['ollama_on'])}] Ollama running   "
          f"[{ok(c['model_ok'])}] AI model {c['model']}")
    for k, label in (("screen", "Screen Recording"), ("access", "Accessibility"),
                     ("input", "Input Monitoring")):
        print(f"[{ok(c['perms'][k])}] {label} (for {c['host']})")
    print(f"[{ok(c['roblox'])}] Roblox installed")
    real, ms, size = screen_test()
    print(f"[{ok(real)}] screen capture test: {ms:.0f} ms per full-screen grab, {size}")


# ---------------------------------------------------------------- the wizard window

def run_wizard():
    import tkinter as tk
    from tkinter import ttk

    BG, CARD, FG, DIM = "#16181d", "#1f2229", "#e9eaee", "#9aa0ab"
    GOOD, BAD, WARN, ACC = "#47c97a", "#ef5a5a", "#f0b43c", "#4f8cff"

    root = tk.Tk()
    root.title("Fisch Macro Setup")
    root.geometry("780x620")
    root.minsize(720, 520)
    root.configure(bg=BG)
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=BG, foreground=FG, font=("Helvetica", 13))
    st.configure("Card.TFrame", background=CARD)
    st.configure("TButton", padding=(12, 6), background="#2c3039", foreground=FG,
                 borderwidth=0, focusthickness=0)
    st.map("TButton", background=[("active", "#363b46"), ("disabled", "#23262d")],
           foreground=[("disabled", "#5b606b")])
    st.configure("Go.TButton", background=ACC, foreground="white")
    st.map("Go.TButton", background=[("active", "#3d77e6"), ("disabled", "#2a3550")])
    st.configure("Horizontal.TProgressbar", troughcolor="#2c3039", background=ACC,
                 bordercolor=CARD, lightcolor=ACC, darkcolor=ACC)

    steps = ["Welcome", "Python packages", "AI helper (Ollama)", "Permissions",
             "Roblox", "Self-test", "Done"]
    state = {"i": 0, "busy": False}

    side = tk.Frame(root, bg="#111318", width=200)
    side.pack(side="left", fill="y")
    side.pack_propagate(False)
    tk.Label(side, text="🎣  Fisch Macro", bg="#111318", fg=FG,
             font=("Helvetica", 16, "bold")).pack(anchor="w", padx=18, pady=(20, 18))
    step_labels = []
    for s in steps:
        l = tk.Label(side, text=s, bg="#111318", fg=DIM, font=("Helvetica", 13), anchor="w")
        l.pack(fill="x", padx=18, pady=5)
        step_labels.append(l)

    main = tk.Frame(root, bg=BG)
    main.pack(side="left", fill="both", expand=True)
    title = tk.Label(main, text="", bg=BG, fg=FG, font=("Helvetica", 20, "bold"), anchor="w")
    title.pack(fill="x", padx=26, pady=(22, 4))
    sub = tk.Label(main, text="", bg=BG, fg=DIM, font=("Helvetica", 13), anchor="w",
                   justify="left", wraplength=500)
    sub.pack(fill="x", padx=26)
    nav = tk.Frame(main, bg=BG)  # packed first at the bottom, so it can never be pushed off
    nav.pack(side="bottom", fill="x", padx=26, pady=(6, 18))
    holder = tk.Frame(main, bg=BG)
    holder.pack(fill="both", expand=True, padx=(26, 10), pady=10)
    canvas = tk.Canvas(holder, bg=BG, highlightthickness=0, bd=0)
    vbar = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=vbar.set)
    canvas.pack(side="left", fill="both", expand=True)
    body = tk.Frame(canvas, bg=BG)
    body_win = canvas.create_window(0, 0, window=body, anchor="nw")

    def fit(_=None):
        canvas.configure(scrollregion=(0, 0, body.winfo_reqwidth(), body.winfo_reqheight()))
        if body.winfo_reqheight() > canvas.winfo_height() + 2:
            vbar.pack(side="right", fill="y")
        else:
            vbar.pack_forget()
            canvas.yview_moveto(0)
    body.bind("<Configure>", fit)
    canvas.bind("<Configure>", lambda e: (canvas.itemconfigure(body_win, width=e.width - 6), fit()))
    root.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(-e.delta, "units")
                  if vbar.winfo_ismapped() else None)
    back_btn = ttk.Button(nav, text="Back")
    back_btn.pack(side="left")
    next_btn = ttk.Button(nav, text="Next", style="Go.TButton")
    next_btn.pack(side="right")
    skip_btn = ttk.Button(nav, text="Skip")

    def ui(fn, *a):  # run on the window thread
        root.after(0, lambda: fn(*a))

    def clear():
        for w in body.winfo_children():
            w.destroy()
        canvas.yview_moveto(0)

    def row(parent, text, ok, detail="", buttons=()):
        f = ttk.Frame(parent, style="Card.TFrame")
        f.pack(fill="x", pady=3)
        mark = {True: ("✓", GOOD), False: ("✗", BAD), None: ("!", WARN)}[ok]
        tk.Label(f, text=mark[0], bg=CARD, fg=mark[1], font=("Helvetica", 17, "bold"),
                 width=2).pack(side="left", padx=(10, 4), pady=8)
        txt = tk.Frame(f, bg=CARD)
        txt.pack(side="left", fill="x", expand=True, pady=6)
        tk.Label(txt, text=text, bg=CARD, fg=FG, anchor="w").pack(fill="x")
        if detail:
            tk.Label(txt, text=detail, bg=CARD, fg=DIM, anchor="w", justify="left",
                     font=("Helvetica", 11), wraplength=330).pack(fill="x")
        for label, cmd in reversed(buttons):
            ttk.Button(f, text=label, command=cmd).pack(side="right", padx=(0, 8))
        return f

    def log_box(height=7):
        t = tk.Text(body, height=height, bg="#0e0f13", fg="#c9ccd3", relief="flat",
                    font=("Menlo", 11), wrap="word", highlightthickness=0)
        t.pack(fill="x", pady=(8, 0))
        t.configure(state="disabled")

        def add(s):
            t.configure(state="normal")
            t.insert("end", s)
            t.see("end")
            t.configure(state="disabled")
        return add

    def run_stream(cmd, add, done, env=None):
        def work():
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, env=env)
                for line in p.stdout:
                    ui(add, line)
                ok = p.wait() == 0
            except Exception as ex:
                ui(add, f"{ex}\n")
                ok = False
            ui(done, ok)
        threading.Thread(target=work, daemon=True).start()

    def nav_state(next_ok=True, next_text="Next", skippable=False):
        next_btn.configure(text=next_text, state="normal" if next_ok else "disabled")
        back_btn.configure(state="normal" if state["i"] > 0 else "disabled")
        if skippable:
            skip_btn.pack(side="right", padx=8)
        else:
            skip_btn.pack_forget()

    # ---- pages
    def p_welcome():
        title.configure(text="Set up Fisch Macro")
        c = check_all()
        sub.configure(text="This checks everything the macro needs and fixes what it can. "
                           "Each step re-checks itself, so you can run it again any time to repair.")
        clear()
        row(body, f"macOS {c['mac']}", True, f"{c['chip']}, screen {c['display']}")
        row(body, f"{c['ram']:.0f} GB memory", c["ram"] >= 8 or None,
            "the AI helper wants 16 GB for the big model; a small one is offered otherwise")
        row(body, f"{c['disk']:.0f} GB free disk space", c["disk"] >= 12 or None,
            "about 1 GB for the macro, 3–9 GB for the AI model")
        row(body, f"Permissions will be given to: {c['host']}", None,
            "macOS ties them to the app that opened this. Always start the macro from the same app.")
        nav_state(True, "Start")

    def p_packages():
        title.configure(text="Python packages")
        sub.configure(text="The pieces of code the macro is built from (screen capture, maths, "
                           "mouse control).")
        clear()
        miss = missing_packages()
        for mod, pip, need in PACKAGES:
            bad = any(m[0] == mod for m in miss)
            row(body, pip or mod, (not bad) if need else (True if not bad else None),
                "" if not bad else ("needed" if need else "optional: reads fish names"))
        add = log_box(4)
        fixable = [m[1] for m in miss if m[1]]
        if any(m[0] == "tkinter" for m in miss):
            add("tkinter missing: run  brew install python-tk  then start setup again.\n")

        def install():
            if state["busy"]:
                return
            state["busy"] = True
            nav_state(False)
            add("Installing " + " ".join(fixable) + " ...\n")
            run_stream([sys.executable, "-m", "pip", "install", "--upgrade", *fixable], add,
                       lambda ok: (state.update(busy=False), add("Done.\n" if ok else
                                   "Install failed: check your internet and press Install again.\n"),
                                   p_packages() if ok else nav_state(True)))
        if fixable:
            ttk.Button(body, text="Install missing packages", style="Go.TButton",
                       command=install).pack(anchor="w", pady=(8, 0))
            nav_state(not [m for m in miss if m[2]], skippable=False)
        else:
            add("Everything is installed.\n")
            nav_state(True)

    def p_ollama():
        title.configure(text="AI helper (Ollama)")
        sub.configure(text="Free AI that runs on this Mac (nothing is sent online). It spots odd "
                           "things on screen, such as popups. Optional: the macro fishes fine without it.")
        clear()
        path, names = ollama_path(), ollama_running()
        ram = ram_gb()
        model = wanted_model()
        if not model_present(names, model):
            model = SMALL  # start small: the macro only asks the AI now and then
        brew = shutil.which("brew") or ("/opt/homebrew/bin/brew"
                                         if os.path.exists("/opt/homebrew/bin/brew") else None)
        add_holder = {}

        def install():
            add = add_holder["add"]
            if brew:
                add("brew install ollama ...\n")
                state["busy"] = True
                run_stream([brew, "install", "ollama"], add,
                           lambda ok: (state.update(busy=False), p_ollama()))
            else:
                add("Opening ollama.com: download it, drag Ollama to Applications, open it once, "
                    "then press Check again.\n")
                subprocess.Popen(["open", "https://ollama.com/download/mac"])

        def start():
            add = add_holder["add"]
            add("Starting Ollama ...\n")
            if os.path.exists("/Applications/Ollama.app"):
                subprocess.Popen(["open", "-g", "-a", "Ollama"])
            else:
                subprocess.Popen([path, "serve"], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)

            def wait():
                for _ in range(30):
                    if ollama_running() is not None:
                        break
                    time.sleep(1)
                ui(p_ollama)
            threading.Thread(target=wait, daemon=True).start()

        def pull(name):
            if state["busy"]:
                return
            state["busy"] = True
            nav_state(False)
            set_model(name)
            add = add_holder["add"]
            bar["value"] = 0
            add(f"Downloading {name} (this can take a while) ...\n")

            def work():
                ok, last = False, ""
                try:
                    req = urllib.request.Request(OLLAMA_URL + "/api/pull",
                                                 data=json.dumps({"model": name}).encode(),
                                                 headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=60) as r:
                        for line in r:
                            m = json.loads(line or b"{}")
                            if m.get("error"):
                                ui(add, "Error: " + m["error"] + "\n")
                                break
                            s = m.get("status", "")
                            if m.get("total"):
                                pct = 100 * m.get("completed", 0) / m["total"]
                                ui(bar.configure, {"value": pct})
                                ui(pct_lbl.configure, {"text": f"{pct:.0f}%  of "
                                                       f"{m['total'] / 1e9:.1f} GB"})
                            if s != last and not s.startswith("pulling ") or s == "success":
                                ui(add, s + "\n")
                            last = s
                            ok = ok or s == "success"
                except Exception as ex:
                    ui(add, f"Download stopped: {ex}\nPress the button again to carry on.\n")
                ui(lambda: (state.update(busy=False), p_ollama() if ok else nav_state(True,
                                                                                     skippable=True)))
            threading.Thread(target=work, daemon=True).start()

        row(body, "Ollama installed", bool(path), path or "not found",
            () if path else (("Install", install),))
        if path:
            row(body, "Ollama running", names is not None, "",
                () if names is not None else (("Start", start),))
        if names is not None:
            have = model_present(names, model)
            row(body, f"AI model {model}", have,
                "ready" if have else MODELS.get(model, "download"),
                () if have else (("Download", lambda: pull(model)),))
            if not have and ram >= 14:
                row(body, f"Optional: bigger AI ({BIG})", None, MODELS[BIG],
                    (("Use big instead", lambda: pull(BIG)),))
            elif have and wanted_model() != model:
                set_model(model)
        bar = ttk.Progressbar(body, maximum=100)
        bar.pack(fill="x", pady=(10, 0))
        pct_lbl = tk.Label(body, text="", bg=BG, fg=DIM, font=("Helvetica", 11), anchor="w")
        pct_lbl.pack(fill="x")
        add_holder["add"] = log_box(5)
        ttk.Button(body, text="Check again", command=p_ollama).pack(anchor="w", pady=(6, 0))
        nav_state(True, skippable=False)

    def p_perms():
        title.configure(text="Permissions")
        c = check_all()
        sub.configure(text=f"macOS has to allow {c['host']} to see the screen, click and read "
                           f"F6/F7/F8. Press Ask, or Open Settings and switch {c['host']} on.")
        clear()
        p = c["perms"]
        info = [("screen", "Screen Recording", "so it can see the fishing bar"),
                ("access", "Accessibility", "so it can click and hold the mouse"),
                ("input", "Input Monitoring", "so F6 / F7 / F8 work while Roblox is in front")]
        for key, name, why in info:
            row(body, name, p[key], why, () if p[key] else
                (("Ask", lambda k=key: (ask_permission(k), root.after(800, p_perms))),
                 ("Open Settings", lambda k=key: subprocess.Popen(["open", SETTINGS[k]]))))
        tk.Label(body, text=f"After switching one on, macOS may say {c['host']} has to quit. "
                            f"Choose Later, finish setup, then quit and reopen {c['host']} once.\n"
                            "Ticks update by themselves.",
                 bg=BG, fg=DIM, font=("Helvetica", 11), justify="left", anchor="w",
                 wraplength=500).pack(fill="x", pady=(10, 0))
        nav_state(True, skippable=False)

        def poll():
            if state["i"] == 3 and not state["busy"]:
                if permissions() != p:
                    p_perms()
                    return
                root.after(1500, poll)
        root.after(1500, poll)

    def p_roblox():
        title.configure(text="Roblox")
        sub.configure(text="The macro plays Fisch in the Roblox app (not in a browser).")
        clear()
        inst = roblox_installed()
        row(body, "Roblox installed", inst, "" if inst else "get it from roblox.com/download",
            () if inst else (("Download", lambda: subprocess.Popen(
                ["open", "https://www.roblox.com/download"])),))
        row(body, "Roblox open", roblox_running() or None, "open Fisch before starting the macro")
        tips = ("Tips for best results:\n"
                "•  Roblox full screen on the built-in display (or the screen you'll fish on)\n"
                "•  Rod in hotbar slot 3, stand at the water\n"
                "•  Turn off Low Power Mode and keep the Mac plugged in\n"
                "•  Close heavy apps: every bit of lag costs perfect catches")
        tk.Label(body, text=tips, bg=BG, fg=DIM, justify="left", anchor="w",
                 font=("Helvetica", 12)).pack(fill="x", pady=(14, 0))
        ttk.Button(body, text="Check again", command=p_roblox).pack(anchor="w", pady=(10, 0))
        nav_state(True)

    def p_test():
        title.configure(text="Self-test")
        sub.configure(text="Runs the macro's own check of every part on this Mac.")
        clear()
        real, ms, size = screen_test()
        row(body, "Screen capture", real, f"{ms:.0f} ms per full-screen picture" if real else
            "pictures come out blank: Screen Recording isn't on yet (or needs a restart of the app)")
        add = log_box(10)

        def go():
            if state["busy"]:
                return
            state["busy"] = True
            nav_state(False)
            run_stream([sys.executable, "-u", os.path.join(HERE, "fisch_macro.py"), "--doctor"],
                       add, lambda ok: (state.update(busy=False), nav_state(True)))
        ttk.Button(body, text="Run full self-test", style="Go.TButton",
                   command=go).pack(anchor="w", pady=(8, 0))
        nav_state(True)

    def p_done():
        title.configure(text="All set")
        c = check_all()
        sub.configure(text="Here's where everything stands.")
        clear()
        need = not [m for m in c["missing"] if m[2]]
        perms = all(c["perms"].values())
        row(body, "Python packages", need)
        row(body, "AI helper", c["model_ok"] or None, "" if c["model_ok"] else
            "optional, the macro works without it")
        row(body, "Permissions", perms, "" if perms else
            f"quit and reopen {c['host']}, then run setup again")
        row(body, "Roblox", c["roblox"])
        tk.Label(body, text="How to use:  open Fisch, rod in slot 3, start the macro, press F6.\n"
                            "F6 start / pause    F7 quit    F8 teach",
                 bg=BG, fg=DIM, justify="left", anchor="w").pack(fill="x", pady=(12, 8))
        bf = tk.Frame(body, bg=BG)
        bf.pack(anchor="w")

        def shortcut():
            dst = os.path.expanduser("~/Desktop/Fisch Macro.command")
            with open(dst, "w") as f:
                f.write(f'#!/bin/zsh\nexec "{os.path.join(HERE, "run.sh")}" "$@"\n')
            os.chmod(dst, 0o755)
            sc.configure(text="Shortcut on Desktop ✓", state="disabled")
        sc = ttk.Button(bf, text="Put a shortcut on the Desktop", command=shortcut)
        if not os.environ.get("FISCH_HOST_APP"):      # the app is its own shortcut
            sc.pack(side="left")

        def launch():
            try:
                open(os.path.join(HERE, ".setup-done"), "w").close()
            except OSError:
                pass
            if os.environ.get("FISCH_HOST_APP"):
                root.destroy()                        # the app starts the macro itself next
                return
            subprocess.Popen([os.path.join(HERE, "run.sh")], cwd=HERE, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            root.after(500, root.destroy)
        nav_state(need, "Open the macro")
        next_btn.configure(command=launch)

    pages = [p_welcome, p_packages, p_ollama, p_perms, p_roblox, p_test, p_done]

    def show(i):
        if state["busy"]:
            return
        state["i"] = i
        for j, l in enumerate(step_labels):
            done = j < i
            l.configure(text=("✓  " if done else ("›  " if j == i else "    ")) + steps[j],
                        fg=FG if j == i else (GOOD if done else DIM),
                        font=("Helvetica", 13, "bold" if j == i else "normal"))
        next_btn.configure(command=lambda: show(min(state["i"] + 1, len(pages) - 1)))
        back_btn.configure(command=lambda: show(max(state["i"] - 1, 0)))
        skip_btn.configure(command=lambda: show(min(state["i"] + 1, len(pages) - 1)))
        pages[i]()

    show(int(os.environ.get("SETUP_PAGE", "0")))
    root.lift()
    root.attributes("-topmost", True)
    root.after(300, lambda: root.attributes("-topmost", False))
    root.mainloop()


if __name__ == "__main__":
    if "--check" in sys.argv:
        print_check()
    else:
        run_wizard()
