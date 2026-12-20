"""Which rod is equipped, and what that means for the macro.

The equipped rod's name is read from the hotbar (the slot set as "rod_key"), matched against
rods.json (stats from the Fisch wiki), and turned into a profile: expected reel-bar width
(from Control), expected bite time (from Lure Speed), and notes about its ability.
"""
import difflib
import json
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
_RODS = None


def rods():
    global _RODS
    if _RODS is None:
        try:
            with open(os.path.join(HERE, "rods.json")) as f:
                _RODS = json.load(f)["rods"]
        except (OSError, ValueError, KeyError):
            _RODS = {}
    return _RODS


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", s.lower().replace("-", " ")).split()


def match(text):
    """Rod name inside some hotbar text ('Piercing Cryogenic Blade Of Glorp' -> 'Blade Of
    Glorp'), or None. Enchant words come first, so the name is the END of the text."""
    words = _norm(text)
    if not words:
        return None
    table = {" ".join(_norm(n)): n for n in rods()}
    best = None
    for k in range(1, min(len(words), 6) + 1):              # last 1..6 words
        tail = " ".join(words[-k:])
        for cand in (tail, tail + " rod"):
            if cand in table:
                best = table[cand]                          # keep the longest exact match
    if best:
        return best
    for k in range(min(len(words), 6), 0, -1):              # OCR slips: close match
        hit = difflib.get_close_matches(" ".join(words[-k:]), list(table), n=1, cutoff=0.86)
        if hit:
            return table[hit[0]]
    return None


def _boxes(rgb):
    """[(text, x_centre, y_centre)] in fractions of the picture, top to bottom."""
    if sys.platform == "darwin":
        import Vision
        from Foundation import NSData
        import catchlog
        data = catchlog._png(rgb)
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(0)
        req.setUsesLanguageCorrection_(False)
        h = Vision.VNImageRequestHandler.alloc().initWithData_options_(
            NSData.dataWithBytes_length_(data, len(data)), None)
        h.performRequests_error_([req], None)
        out = []
        for o in req.results() or []:
            b = o.boundingBox()
            out.append((o.topCandidates_(1)[0].string(), b.origin.x + b.size.width / 2,
                        1 - (b.origin.y + b.size.height / 2)))
        return sorted(out, key=lambda t: t[2])
    import shutil
    import subprocess
    import tempfile
    from PIL import Image
    if not shutil.which("tesseract"):
        return []
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        Image.fromarray(np.ascontiguousarray(rgb)).resize(
            (rgb.shape[1] * 2, rgb.shape[0] * 2)).save(f.name)
        tsv = subprocess.run(["tesseract", f.name, "stdout", "--psm", "11", "tsv"],
                             capture_output=True, text=True, timeout=15).stdout
    W, H = rgb.shape[1] * 2, rgb.shape[0] * 2
    out = []
    for line in tsv.splitlines()[1:]:
        p = line.split("\t")
        if len(p) >= 12 and p[11].strip():
            x, y, w, h = map(int, p[6:10])
            out.append((p[11], (x + w / 2) / W, (y + h / 2) / H))
    return sorted(out, key=lambda t: t[2])


HOTBAR = (0.2, 0.90, 0.8, 1.0)        # where the hotbar is, fractions of the window
SLOT_W = 0.0469                       # one slot's width (window fraction); slot 5 is centred


def slot_signature(window_rgb, slot):
    """The rod name's white text in hotbar slot `slot`, as a small 0/1 picture: when it
    changes, the rod in that slot may have changed (re-read the name then, instead of waiting
    for the next timed check). None while the hotbar is hidden (it is during reels)."""
    try:
        import numpy as _np
        h, w = window_rgb.shape[:2]
        cx = 0.5 + (int(slot) - 5) * SLOT_W
        a0, a1 = int(w * (cx - SLOT_W * 0.42)), int(w * (cx + SLOT_W * 0.42))
        crop = window_rgb[int(h * 0.935):int(h * 0.995), max(a0, 0):a1]
        if crop.size == 0:
            return None
        text = (crop.min(axis=2) >= 190)          # white letters (scenery behind is rarely pure white)
        if text.mean() < 0.01:
            return None                           # no hotbar on screen
        ys = _np.linspace(0, text.shape[0] - 1, 12).astype(int)
        xs = _np.linspace(0, text.shape[1] - 1, 24).astype(int)
        # a little blur so a 1 px shift doesn't count as a change
        t = text.astype(_np.float32)
        t = (t + _np.roll(t, 1, 0) + _np.roll(t, -1, 0) + _np.roll(t, 1, 1) + _np.roll(t, -1, 1)) / 5
        return t[_np.ix_(ys, xs)]
    except Exception:
        return None


def equipped(window_rgb, slot):
    """Name of the rod in hotbar slot `slot` (1-9), or None."""
    h, w = window_rgb.shape[:2]
    x0, y0, x1, y1 = HOTBAR
    crop = window_rgb[int(h * y0):int(h * y1), int(w * x0):int(w * x1)]
    try:
        boxes = _boxes(crop)
    except Exception:
        return None
    # group the words into columns (one per slot), each read top to bottom
    cols = []
    for t, x, y in boxes:
        wx = x0 + x * (x1 - x0)
        for c in cols:
            if abs(c[0] - wx) < 0.02:
                c[1].append(t)
                break
        else:
            cols.append([wx, [t]])
    want = 0.5 + (int(slot) - 5) * SLOT_W
    found = []
    for wx, words in cols:
        name = match(" ".join(words))
        if name:
            found.append((abs(wx - want), name))
    if not found:
        return None
    found.sort()
    if found[0][0] < SLOT_W * 0.6:
        return found[0][1]
    # fewer than 9 items shifts the slots: if only one rod is on the hotbar, it's that one
    return found[0][1] if len({n for _, n in found}) == 1 else None


def _num(v, default):
    """wiki stats are numbers, or "inf" (infinite lure / max weight) - never crash on them"""
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def profile(name):
    """What the macro should expect from this rod."""
    s = rods().get(name)
    if not s:
        return None
    lure = min(max(_num(s.get("lure"), 0.0), 0.0), 99.0)      # "inf" (Castbound) -> 99
    return {
        "name": name,
        "stats": s,
        # wiki: bar width = 30% of the track + Control (clamped)
        "bar_width": min(max(0.30 + _num(s.get("control"), 0.0), 0.03), 1.0),
        # wiki: lure time = Tbase * (1 - lure/100); Ruinous Oath (95%) shows 1.3-1.8 s,
        # so Tbase is ~30 s. Fast rods bite at once; the cast animation adds ~1 s.
        "bite_s": 30.0 * (1 - lure / 100) + 1.0,
        "notes": s.get("notes", ""),
        **passives(s),
    }


def passives(s):
    """What a rod's ability does to the reel bar, read from its wiki text:
    bar_speed  - multiplier on how fast the bar moves (Breeze Caster +80% -> 1.8)
    friction   - True if the bar has extra friction (slows down quicker)
    effects    - short tags the macro logs (freeze / stun / slow fish / pull / charge / shake / split)"""
    a = (s.get("ability") or "").lower()
    out = {"bar_speed": 1.0, "friction": False, "effects": []}
    m = re.search(r"([+-]\d+(?:\.\d+)?)% (?:fishing |control )?bar movement speed", a)
    if m:
        out["bar_speed"] = max(0.2, 1 + float(m.group(1)) / 100)
    if "fishing bar friction" in a or re.search(r"bar friction", a):
        out["friction"] = True
    # bar speed that depends on the fish (numbers from the wiki where it gives them)
    m1 = re.search(r"([+-]\d+)% bar speed while the fish is off the bar", a)
    m2 = re.search(r"([+-]\d+)% bar speed while the fish is on the bar", a)
    if m1 or m2:
        out["mod_out"] = 1 + float(m1.group(1)) / 100 if m1 else 1.0
        out["mod_in"] = 1 + float(m2.group(1)) / 100 if m2 else 1.0
    elif re.search(r"inside the control bar:.*decreases fishing bar movement speed", a):
        out["mod_in"], out["mod_out"] = 0.75, 1.25      # Rod of the Singularity (no numbers given)
    if "faster control bar movement speed when moving towards the fish" in a:
        out["mod_toward"], out["mod_away"] = 1.3, 0.75   # Wingkeeper / Wingripper (no numbers given)
    m = re.search(r"after (\d+)% progress[^|]*input is inverted", a)
    if m:
        out["invert_at"] = float(m.group(1)) / 100       # Dreambreaker
    tags = [("freez", "freezes fish"), ("stun", "stuns fish"), ("slow", "slows fish"),
            ("towards the bar", "pulls fish to bar"), ("follow the fishing bar", "pulls fish to bar"),
            ("charge meter", "charge meter (hold)"), ("shake", "bar shakes"),
            ("breaks in half", "bar splits"), ("random spot", "bar starts at random spot"),
            ("spin", "bar may spin"), ("ascends", "bar rises")]
    a = re.sub(r"\bno (stun|freeze)", "", a)           # "slashes ... with no stun"
    for key, tag in tags:
        if key in a and tag not in out["effects"]:
            out["effects"].append(tag)
    return out


def describe(p):
    s = p["stats"]
    f = lambda k: "?" if s.get(k) is None else (f"{s[k]:g}" if isinstance(s[k], (int, float)) else str(s[k]))
    return (f"{p['name']}: lure {f('lure')}% luck {f('luck')}% control {f('control')} "
            f"(bar ~{p['bar_width']:.0%}) resilience {f('resilience')}% "
            f"-> bite in ~{p['bite_s']:.1f}s"
            + (f" | bar speed x{p['bar_speed']:g}" if p.get("bar_speed", 1) != 1 else "")
            + (" | bar friction" if p.get("friction") else "")
            + (f" | {', '.join(p['effects'])}" if p.get("effects") else "")
            + (f" | {p['notes']}" if p["notes"] else ""))
