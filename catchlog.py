"""Reads the game's "You just caught a Swordfish at 208.4kg!" message after each catch.

macOS: the built-in Vision text recognition (free, offline, ~0.1 s).
Linux: the `tesseract` program, if installed (sudo pacman -S tesseract tesseract-data-eng).
Without either, catches are still counted, just without names.
"""
import difflib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

import numpy as np
from PIL import Image

# where the message sits in the game window (fractions): bottom-centre
REGION = (0.15, 0.70, 0.85, 0.86)
XP = re.compile(r"\+\s*([\d,]+(?:\.\d+)?)\s*xp", re.I)
LEVEL = re.compile(r"level\s*(\d{1,4})\b", re.I)
PATTERN = re.compile(r"caught\s+an?\s+(.+?)\s+at\s+([\d.,]+)\s*(kg|g)\b", re.I)


def available():
    if sys.platform == "darwin":
        try:
            import Vision  # noqa: F401
            return True
        except ImportError:
            return False
    return shutil.which("tesseract") is not None


def _png(rgb):
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(rgb)).save(buf, "PNG")
    return buf.getvalue()


def _text_mac(rgb):
    import Vision
    from Foundation import NSData
    data = _png(rgb)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(0)                 # accurate
    req.setUsesLanguageCorrection_(False)       # fish names aren't dictionary words
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(
        NSData.dataWithBytes_length_(data, len(data)), None)
    handler.performRequests_error_([req], None)
    res = sorted(req.results() or [], key=lambda o: -o.boundingBox().origin.y)   # top → bottom
    return [o.topCandidates_(1)[0].string() for o in res]


def _text_tesseract(rgb):
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        # tesseract reads light-on-dark game text better scaled up
        Image.fromarray(rgb).resize((rgb.shape[1] * 2, rgb.shape[0] * 2)).save(f.name)
        out = subprocess.run(["tesseract", f.name, "stdout", "--psm", "6"],
                             capture_output=True, text=True, timeout=10).stdout
    return out.splitlines()


def text_lines(rgb):
    """All text lines in a picture (top to bottom), [] if text reading isn't available."""
    try:
        return _text_mac(rgb) if sys.platform == "darwin" else _text_tesseract(rgb)
    except Exception:
        return []


def read_catch(window_rgb):
    """(fish name, weight in kg) from a picture of the game window, or None."""
    h, w = window_rgb.shape[:2]
    x0, y0, x1, y1 = REGION
    crop = window_rgb[int(h * y0):int(h * y1), int(w * x0):int(w * x1)]
    try:
        lines = _text_mac(crop) if sys.platform == "darwin" else _text_tesseract(crop)
    except Exception:
        return None
    for line in reversed(lines):               # newest message is the bottom one
        m = PATTERN.search(line)
        if m:
            name = m.group(1).strip(" .!")
            try:
                kg = float(m.group(2).replace(",", ""))
            except ValueError:
                kg = None
            if kg is not None and m.group(3).lower() == "g":
                kg /= 1000
            return name, kg
    return None


def summary(named, caught, lost, secs, xp=0.0, level0=None, level1=None):
    """Readable summary of a session. named = [(name, kg), ...]."""
    mins = int(secs // 60)
    lines = [f"Caught {caught} fish, lost {lost}  ({mins // 60}h {mins % 60:02}m)"]
    if xp:
        rate = f"  ({xp / (secs / 3600):,.0f}/h)" if secs > 300 else ""
        lines.append(f"XP earned: {xp:,.0f}{rate}")
    if level0 is not None and level1 is not None:
        lines.append(f"Level: {level0} -> {level1}  (+{level1 - level0})" if level1 > level0
                     else f"Level: {level1}")
    if named:
        count = Counter(n for n, _ in named)
        heavy = {}
        for n, kg in named:
            if kg is not None and kg > heavy.get(n, -1):
                heavy[n] = kg
        lines.append("")
        for n, c in count.most_common():
            kg = f"   biggest {heavy[n]:,.1f} kg" if n in heavy else ""
            lines.append(f"{c:>4} x {n}{kg}")
        best = max(((kg, n) for n, kg in named if kg is not None), default=None)
        if best:
            lines += ["", f"Heaviest: {best[1]} at {best[0]:,.1f} kg"]
    lines += value_lines(named)
    if caught > len(named):
        lines += ["", f"({caught - len(named)} catches whose name couldn't be read)"]
    return "\n".join(lines)


def read_extra(window_rgb):
    """(xp gained, current level) from the whole game window; either may be None."""
    try:
        lines = _text_mac(window_rgb) if sys.platform == "darwin" else _text_tesseract(window_rgb)
    except Exception:
        return None, None
    xp = level = None
    for line in lines:
        m = XP.search(line)
        if m and xp is None:
            try:
                xp = float(m.group(1).replace(",", ""))
            except ValueError:
                pass
        m = LEVEL.search(line)
        if m:
            level = int(m.group(1))
    return xp, level


_PRICES = None


def _prices():
    global _PRICES
    if _PRICES is None:
        try:
            _PRICES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                  "prices.json")))
        except (OSError, ValueError):
            _PRICES = {"fish_per_kg": {}, "mutations": {}, "attributes": {}, "sizes": []}
    return _PRICES


def _match(word, options, cutoff):
    m = difflib.get_close_matches(word.lower(), [o.lower() for o in options], 1, cutoff)
    if not m:
        return None
    return next(o for o in options if o.lower() == m[0])


def value(name, kg):
    """Estimated sell value in C$ of one catch, or None if the fish isn't in prices.json.
    Names look like 'Big Gleebous Shiny Sawfish': size/mutation/attribute words, then the fish."""
    P = _prices()
    fish = P["fish_per_kg"]
    words = name.replace("/", " ").split()
    mult = 1.0
    mods = list(P["mutations"]) + list(P["attributes"]) + list(P["sizes"])

    def is_mod(w):
        return _match(w, mods, 0.8) is not None

    base, i0 = None, None
    for exact in (True, False):              # exact fish names first, then forgiving matches
        for i in range(len(words)):
            if not all(is_mod(w) for w in words[:i]):
                break
            rest = " ".join(words[i:])
            hit = (next((f for f in fish if f.lower() == rest.lower()), None) if exact
                   else _match(rest, list(fish), 0.8))
            if hit:
                base, i0 = hit, i
                break
        if base:
            break
    if base is None or kg is None:
        return None
    for w in words[:i0]:
        at = _match(w, list(P["attributes"]), 0.8)
        mu = _match(w, list(P["mutations"]), 0.8)
        if at:
            mult *= P["attributes"][at]
        elif mu:
            mult *= P["mutations"][mu]
    return math.ceil(math.ceil(fish[base] * kg) * mult)


def value_lines(named):
    """Lines for the summary: total value, best fish, fish without a price."""
    total, best, unknown = 0, [], Counter()
    for n, kg in named:
        v = value(n, kg)
        if v is None:
            unknown[n] += 1
        else:
            total += v
            best.append((v, n, kg))
    if not best:
        return []
    best.sort(reverse=True)
    lines = ["", f"Estimated value: {total:,.0f} C$  (wiki prices)"]
    for v, n, kg in best[:3]:
        lines.append(f"   {v:>12,.0f} C$  {n} {kg:,.1f} kg")
    if unknown:
        lines.append(f"   ({sum(unknown.values())} fish with no price: "
                     + ", ".join(k for k, _ in unknown.most_common(4)) + ")")
    return lines
