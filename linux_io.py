"""Linux mouse / keyboard / window helpers (for Roblox via Sober on Arch etc.).

Input is sent through a virtual input device (/dev/uinput, python-evdev), so it works on
both X11 and Wayland. Hotkeys (F6/F7/F8) and your clicks (teach mode) are read from
/dev/input. Both need permission:  sudo usermod -aG input $USER   (then log out/in)
and the uinput module + rule from the README.

Screen capture uses mss, which needs an X11 session (or the game running under XWayland on
a desktop that lets X11 clients capture it). See README-linux.md.
"""
import glob
import json
import os
import shutil
import subprocess
import threading
import time

try:
    from evdev import AbsInfo, InputDevice, UInput, ecodes as e, list_devices
except ImportError as ex:                     # pragma: no cover
    raise SystemExit("python-evdev is missing:  pip install evdev") from ex

PLATFORM = "linux"
GAME_NAMES = ("sober", "roblox")             # window title / class to look for

KEYCODES = {
    "1": e.KEY_1, "2": e.KEY_2, "3": e.KEY_3, "4": e.KEY_4, "5": e.KEY_5, "6": e.KEY_6,
    "7": e.KEY_7, "8": e.KEY_8, "9": e.KEY_9, "backslash": e.KEY_BACKSLASH,
    "enter": e.KEY_ENTER, "escape": e.KEY_ESC, "backquote": e.KEY_GRAVE, "space": e.KEY_SPACE,
    "shift": e.KEY_LEFTSHIFT,
}
KEY_F6, KEY_F7, KEY_F8 = e.KEY_F6, e.KEY_F7, e.KEY_F8
KEY_NAMES = {KEY_F6: "F6", KEY_F7: "F7", KEY_F8: "F8"}
HOTKEY_HELP = "add yourself to the 'input' group (see README-linux.md) and log in again"
ABS_MAX = 32767
DEVICE_NAME = "fisch-macro virtual pointer"


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=2).stdout
    except Exception:
        return ""


def _screen_size():
    """Bounding box of all monitors in the coordinates windows are reported in
    (logical pixels on Wayland). The virtual mouse maps 0..ABS_MAX onto this box."""
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        try:
            mons = json.loads(_run(["hyprctl", "monitors", "-j"]) or "[]")
            boxes = []
            for m in mons:
                sc = float(m.get("scale", 1) or 1)
                w, h = m["width"] / sc, m["height"] / sc
                if m.get("transform", 0) % 2:
                    w, h = h, w
                boxes.append((m["x"], m["y"], m["x"] + w, m["y"] + h))
            if boxes:
                x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
                x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
                return x0, y0, x1 - x0, y1 - y0
        except Exception:
            pass
    if os.environ.get("SWAYSOCK"):
        try:
            outs = [o["rect"] for o in json.loads(_run(["swaymsg", "-t", "get_outputs"]) or "[]")
                    if o.get("active")]
            if outs:
                x0, y0 = min(r["x"] for r in outs), min(r["y"] for r in outs)
                x1 = max(r["x"] + r["width"] for r in outs)
                y1 = max(r["y"] + r["height"] for r in outs)
                return x0, y0, x1 - x0, y1 - y0
        except Exception:
            pass
    if os.environ.get("DISPLAY"):
        try:
            from Xlib import display
            sc = display.Display().screen()
            return 0, 0, sc.width_in_pixels, sc.height_in_pixels
        except Exception:
            pass
    try:
        import mss
        with mss.mss() as s:
            m = s.monitors[0]
            return m["left"], m["top"], m["width"], m["height"]
    except Exception:
        return 0, 0, 1920, 1080


_SX, _SY, _SW, _SH = _screen_size()
_ui = None
_pos = [_SX + _SW / 2, _SY + _SH / 2]
_lock = threading.Lock()


def _dev():
    """Absolute pointer + keyboard, like a VM 'tablet' mouse: works on X11 and Wayland."""
    global _ui
    if _ui is None:
        caps = {
            e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE] + list(KEYCODES.values()),
            e.EV_ABS: [(e.ABS_X, AbsInfo(0, 0, ABS_MAX, 0, 0, 0)),
                       (e.ABS_Y, AbsInfo(0, 0, ABS_MAX, 0, 0, 0))],
            e.EV_REL: [e.REL_WHEEL],
        }
        try:
            _ui = UInput(caps, name=DEVICE_NAME)
        except PermissionError as ex:
            raise SystemExit("No permission for /dev/uinput – see README-linux.md "
                             "(uinput rule + 'input' group)") from ex
        time.sleep(0.5)                       # let the desktop pick up the new device
    return _ui


def mouse_pos():
    if os.environ.get("DISPLAY"):
        try:
            from Xlib import display
            d = display.Display()
            p = d.screen().root.query_pointer()
            return p.root_x, p.root_y
        except Exception:
            pass
    return tuple(_pos)


def mouse_move(x, y):
    with _lock:
        _pos[0], _pos[1] = x, y
        ui = _dev()
        ui.write(e.EV_ABS, e.ABS_X, int((x - _SX) / max(_SW - 1, 1) * ABS_MAX))
        ui.write(e.EV_ABS, e.ABS_Y, int((y - _SY) / max(_SH - 1, 1) * ABS_MAX))
        ui.syn()


def _button(btn, down):
    with _lock:
        ui = _dev()
        ui.write(e.EV_KEY, btn, 1 if down else 0)
        ui.syn()


def mouse_down():
    _button(e.BTN_LEFT, True)


def mouse_up():
    _button(e.BTN_LEFT, False)


def click(x, y):
    mouse_move(x, y)
    time.sleep(0.03)
    mouse_down()
    time.sleep(0.04)
    mouse_up()


def right_click():
    _button(e.BTN_RIGHT, True)
    time.sleep(0.05)
    _button(e.BTN_RIGHT, False)


def key_tap(code):
    for down in (1, 0):
        with _lock:
            ui = _dev()
            ui.write(e.EV_KEY, code, down)
            ui.syn()
        time.sleep(0.025)


# ---- finding the game window -------------------------------------------------------
def _hyprland():
    out = _run(["hyprctl", "clients", "-j"])
    try:
        for c in json.loads(out or "[]"):
            name = (c.get("class", "") + " " + c.get("title", "")).lower()
            if any(n in name for n in GAME_NAMES):
                (x, y), (w, h) = c["at"], c["size"]
                return {"left": x, "top": y, "width": w, "height": h}
    except Exception:
        pass
    return None


def _sway():
    out = _run(["swaymsg", "-t", "get_tree"])
    try:
        stack = [json.loads(out)]
    except Exception:
        return None
    while stack:
        n = stack.pop()
        name = " ".join(str(n.get(k) or "") for k in ("name", "app_id")).lower()
        name += " " + str((n.get("window_properties") or {}).get("class", "")).lower()
        if n.get("pid") and any(g in name for g in GAME_NAMES):
            r, wr = n["rect"], n.get("window_rect") or {}
            return {"left": r["x"] + wr.get("x", 0), "top": r["y"] + wr.get("y", 0),
                    "width": wr.get("width") or r["width"],
                    "height": wr.get("height") or r["height"]}
        stack += n.get("nodes", []) + n.get("floating_nodes", [])
    return None


def _xlib_windows():
    """[(window, name, class)] of all top-level windows, via the window manager's list."""
    from Xlib import X, display
    d = display.Display()
    root = d.screen().root
    lst = root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType)
    out = []
    for wid in (lst.value if lst else []):
        try:
            w = d.create_resource_object("window", wid)
            name = w.get_full_property(d.intern_atom("_NET_WM_NAME"), 0)
            name = name.value.decode("utf-8", "ignore") if name else (w.get_wm_name() or "")
            cls = " ".join(w.get_wm_class() or ())
            out.append((d, w, str(name), cls))
        except Exception:
            continue
    return out


def _x11():
    try:
        best = None
        for d, w, name, cls in _xlib_windows():
            if not any(n in (name + " " + cls).lower() for n in GAME_NAMES):
                continue
            g = w.get_geometry()
            pos = w.translate_coords(d.screen().root, 0, 0)
            r = {"left": -pos.x, "top": -pos.y, "width": g.width, "height": g.height}
            if r["width"] > 300 and (best is None or r["width"] * r["height"] >
                                     best["width"] * best["height"]):
                best = r
        if best:
            return best
    except Exception:
        pass
    if not shutil.which("xdotool"):
        return None
    for n in GAME_NAMES:                     # xdotool matching is already case-insensitive
        ids = (_run(["xdotool", "search", "--onlyvisible", "--class", n]).split()
               or _run(["xdotool", "search", "--onlyvisible", "--name", n]).split())
        best = None
        for wid in ids:
            g = dict(l.split("=", 1) for l in
                     _run(["xdotool", "getwindowgeometry", "--shell", wid]).split() if "=" in l)
            try:
                r = {"left": int(g["X"]), "top": int(g["Y"]),
                     "width": int(g["WIDTH"]), "height": int(g["HEIGHT"])}
            except (KeyError, ValueError):
                continue
            if r["width"] > 300 and (best is None or r["width"] * r["height"] >
                                     best["width"] * best["height"]):
                best = r
        if best:
            return best
    return None


_override = None                               # set from config "window_rect"
_cache = [0.0, None]


def find_roblox_window():
    """Bounds of the game window in screen pixels, or None."""
    if _override:
        x, y, w, h = _override
        return {"left": x, "top": y, "width": w, "height": h}
    now = time.time()
    if now - _cache[0] < 1.0:                  # these lookups spawn processes: cache them
        return _cache[1]
    r = None
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        r = _hyprland()
    elif os.environ.get("SWAYSOCK"):
        r = _sway()
    if r is None and os.environ.get("DISPLAY"):
        r = _x11()
    _cache[0], _cache[1] = now, r
    return r


def set_window_override(rect):
    global _override
    _override = rect


def focus_roblox():
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        _run(["hyprctl", "dispatch", "focuswindow", "class:(?i).*(sober|roblox).*"])
        return
    if os.environ.get("SWAYSOCK"):
        _run(["swaymsg", '[app_id="(?i).*(sober|roblox).*"] focus'])
        return
    if shutil.which("xdotool"):
        for n in GAME_NAMES:
            ids = (_run(["xdotool", "search", "--onlyvisible", "--class", n]).split()
                   or _run(["xdotool", "search", "--onlyvisible", "--name", n]).split())
            if ids:
                _run(["xdotool", "windowactivate", ids[-1]])
                return


def roblox_is_front():
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        try:
            c = json.loads(_run(["hyprctl", "activewindow", "-j"]) or "{}")
            return any(n in (c.get("class", "") + c.get("title", "")).lower() for n in GAME_NAMES)
        except Exception:
            return False
    if os.environ.get("DISPLAY"):
        try:
            from Xlib import X, display
            d = display.Display()
            act = d.screen().root.get_full_property(d.intern_atom("_NET_ACTIVE_WINDOW"),
                                                     X.AnyPropertyType)
            w = d.create_resource_object("window", act.value[0])
            name = (w.get_wm_name() or "") + " " + " ".join(w.get_wm_class() or ())
            return any(n in name.lower() for n in GAME_NAMES)
        except Exception:
            pass
    return False


# ---- hotkeys + teach-mode clicks ------------------------------------------------------
def start_input_listener(on_key, on_click):
    """Read F6/F7/F8 and left clicks from all keyboards/mice (read-only)."""
    import select
    devs = []
    for p in list_devices():                 # skip devices we may not read
        try:
            d = InputDevice(p)
            if d.name != DEVICE_NAME and e.EV_KEY in d.capabilities():
                devs.append(d)
        except (PermissionError, OSError):
            continue
    if not devs:
        return False

    def loop():
        fds = {d.fd: d for d in devs}
        while True:
            r, _, _ = select.select(list(fds), [], [], 1.0)
            for fd in r:
                try:
                    for ev in fds[fd].read():
                        if ev.type != e.EV_KEY:
                            continue
                        if ev.code == e.BTN_LEFT and ev.value in (0, 1):
                            on_click(ev.value == 1)
                        elif ev.value == 1 and ev.code in KEY_NAMES:
                            on_key(KEY_NAMES[ev.code])
                except OSError:
                    fds.pop(fd, None)

    threading.Thread(target=loop, daemon=True).start()
    return True


# ---- misc -----------------------------------------------------------------------------
def keep_awake(pid):
    if shutil.which("systemd-inhibit"):
        return subprocess.Popen(
            ["systemd-inhibit", "--what=idle:sleep", "--who=fisch-macro",
             "--why=fishing", "sh", "-c", f"while kill -0 {pid} 2>/dev/null; do sleep 30; done"])
    return None


def quit_roblox():
    _run(["flatpak", "kill", "org.vinegarhq.Sober"])
    time.sleep(3)
    subprocess.run(["pkill", "-f", "sober"], capture_output=True)


def launch_place(place_id):
    url = f"roblox://experiences/start?placeId={place_id}"
    cmd = (["flatpak", "run", "org.vinegarhq.Sober", url] if shutil.which("flatpak")
           else ["xdg-open", url])
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def system_away():
    """Why the PC can't be fished on right now (session locked / battery nearly flat), or None."""
    try:
        sid = os.environ.get("XDG_SESSION_ID")
        if sid and shutil.which("loginctl"):
            out = _run(["loginctl", "show-session", sid, "-p", "LockedHint", "--value"])
            if out and out.strip() == "yes":
                return "screen locked"
    except Exception:
        pass
    try:
        for b in glob.glob("/sys/class/power_supply/BAT*"):
            cap = int(open(b + "/capacity").read())
            if open(b + "/status").read().strip() == "Discharging" and cap <= 5:
                return f"battery at {cap}%"
    except Exception:
        pass
    return None
