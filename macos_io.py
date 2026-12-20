"""macOS mouse / keyboard / window helpers (Quartz)."""
import subprocess
import time

import Quartz

KEYCODES = {
    "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25,
    "backslash": 42, "enter": 36, "escape": 53, "backquote": 50, "space": 49,
    "shift": 56,
}
_MODIFIER_FLAGS = {56: Quartz.kCGEventFlagMaskShift}
KEY_F6, KEY_F7, KEY_F8 = 97, 98, 100


def mouse_pos():
    p = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return p.x, p.y


def _mouse(evtype, x=None, y=None):
    if x is None:
        x, y = mouse_pos()
    e = Quartz.CGEventCreateMouseEvent(None, evtype, (x, y), Quartz.kCGMouseButtonLeft)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)


def mouse_move(x, y):
    _mouse(Quartz.kCGEventMouseMoved, x, y)


def mouse_down():
    _mouse(Quartz.kCGEventLeftMouseDown)


def mouse_up():
    _mouse(Quartz.kCGEventLeftMouseUp)


def click(x, y):
    mouse_move(x, y)
    time.sleep(0.03)
    _mouse(Quartz.kCGEventLeftMouseDown, x, y)
    time.sleep(0.04)
    _mouse(Quartz.kCGEventLeftMouseUp, x, y)


def key_tap(code):
    flag = _MODIFIER_FLAGS.get(code)
    for down in (True, False):
        e = Quartz.CGEventCreateKeyboardEvent(None, code, down)
        if flag is not None:              # modifier keys reach apps as "flags changed"
            Quartz.CGEventSetType(e, Quartz.kCGEventFlagsChanged)
            Quartz.CGEventSetFlags(e, flag if down else 0)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.025)


def find_roblox_window():
    """Bounds of the Roblox game window in screen points, or None."""
    opts = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    best, best_area = None, 0
    for w in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:
        if "roblox" not in str(w.get("kCGWindowOwnerName", "")).lower():
            continue
        if w.get("kCGWindowLayer", 1) != 0:
            continue
        b = w["kCGWindowBounds"]
        area = b["Width"] * b["Height"]
        if area > best_area and b["Width"] > 300:
            best_area = area
            best = {"left": int(b["X"]), "top": int(b["Y"]),
                    "width": int(b["Width"]), "height": int(b["Height"])}
    return best


def focus_roblox():
    subprocess.run(["osascript", "-e", 'tell application "Roblox" to activate'],
                   capture_output=True)


def right_click():
    """Harmless input (a right-button tap without moving = no camera turn) to stay 'active'."""
    x, y = mouse_pos()
    for t in (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp):
        e = Quartz.CGEventCreateMouseEvent(None, t, (x, y), Quartz.kCGMouseButtonRight)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.05)


def roblox_is_front():
    try:
        from AppKit import NSWorkspace
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        return "roblox" in (app.localizedName() or "").lower()
    except Exception:
        return False


# ---- platform services used by the macro (same names exist in linux_io.py)
PLATFORM = "macos"
KEY_NAMES = {KEY_F6: "F6", KEY_F7: "F7", KEY_F8: "F8"}


def start_input_listener(on_key, on_click):
    """Listen (read-only) for F6/F7/F8 and your left clicks. on_key("F6"), on_click(down).
    Returns False if not allowed (Input Monitoring)."""
    import threading

    def cb(proxy, etype, event, refcon):
        if etype in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            Quartz.CGEventTapEnable(tap, True)
            return event
        if etype in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
            on_click(etype == Quartz.kCGEventLeftMouseDown)
            return event
        code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
        if code in KEY_NAMES:
            on_key(KEY_NAMES[code])
        return event

    tap = Quartz.CGEventTapCreate(
        Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
        Quartz.kCGEventTapOptionListenOnly,
        Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown)
        | Quartz.CGEventMaskBit(Quartz.kCGEventLeftMouseDown)
        | Quartz.CGEventMaskBit(Quartz.kCGEventLeftMouseUp), cb, None)
    if tap is None:
        return False

    def loop():
        src = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
        Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), src, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(tap, True)
        Quartz.CFRunLoopRun()

    threading.Thread(target=loop, daemon=True).start()
    return True


_NO_NAP = None


def keep_awake(pid):
    # also tell macOS this app is doing time-critical work, so App Nap never slows it down
    # while Roblox is in front or the macro's window is hidden (a packaged .app can be napped)
    global _NO_NAP
    try:
        import Foundation
        _NO_NAP = Foundation.NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            0x00FFFFFF | 0xFF00000000, "reeling in fish (screen timing matters)")
    except Exception:
        pass
    return subprocess.Popen(["caffeinate", "-dimsu", "-w", str(pid)])


def quit_roblox():
    subprocess.run(["osascript", "-e", 'quit app "Roblox"'], capture_output=True)
    time.sleep(5)
    subprocess.run(["pkill", "-x", "RobloxPlayer"], capture_output=True)


def launch_place(place_id):
    subprocess.run(["open", f"roblox://experiences/start?placeId={place_id}"], capture_output=True)


HOTKEY_HELP = "allow Terminal under System Settings → Privacy & Security → Input Monitoring"


def system_away():
    """Why the Mac can't be fished on right now (screen locked / screens asleep / battery
    nearly flat), or None."""
    try:
        d = Quartz.CGSessionCopyCurrentDictionary() or {}
        if d.get("CGSSessionScreenIsLocked"):
            return "screen locked"
        ok, ids, n = Quartz.CGGetOnlineDisplayList(8, None, None)
        if n and all(Quartz.CGDisplayIsAsleep(i) for i in ids[:n]):
            return "screen turned off"
    except Exception:
        pass
    try:
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True,
                             timeout=3).stdout
        import re
        m = re.search(r"(\d+)%; discharging", out)
        if m and int(m.group(1)) <= 5:
            return f"battery at {m.group(1)}%"
    except Exception:
        pass
    return None
