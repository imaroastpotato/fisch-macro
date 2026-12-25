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


SIZES = ("Big", "Giant", "Baby", "Tiny", "Small")
ATTRS = {"Shiny": 1.85, "Sparkling": 1.85, "Alpha": 2.5}
_NAMES = None
SEEN = Counter()     # mutation words read exactly in earlier catches: break ties between look-alikes
SEEN_F = Counter()   # the same for fish names (Frozen @artish: the Oarfish caught before, not Fangfish)


def _close_mod(w, low_m):
    """Best known word for a misread one ('wastered' -> mastered), or None. Look-alikes within a
    few % of each other: the one already caught before wins (Wagtered: Mastered, not Withered)."""
    cand = difflib.get_close_matches(w, low_m, 4, 0.75)
    if not cand:
        return None, 0.0
    rs = [(difflib.SequenceMatcher(None, w, c).ratio(), c) for c in cand]
    top = max(r for r, _ in rs)
    r, c = max(((r + 0.001 * min(SEEN[low_m[c]], 50)), c) for r, c in rs if r >= top - 0.06)
    return low_m[c], min(r, 1.0)


def _fish_ok(rest, name):
    """A forgiving fish match must keep the words: same number of words (or one merged word
    for two), each word still alike - no 'Mern Oarfish' -> 'Sovereign Oarfish'."""
    a, b = rest.split(), name.split()
    if len(a) == len(b):
        return all(difflib.SequenceMatcher(None, x, y).ratio() >= 0.5 for x, y in zip(a, b))
    return abs(len(a) - len(b)) == 1 and rest.replace(" ", "")[:2] == name.replace(" ", "")[:2] \
        or (len(a) == 1 and len(b) == 2)          # one word misread as two, or two as one


def _names():
    """Every fish (name -> C$ per kg) and every mutation/attribute/size word (name -> value
    multiplier) the macro knows: the Guide's wiki data (1,800+ fish, 400+ mutations), with
    prices.json as the fallback for copies without it."""
    global _NAMES
    if _NAMES is None:
        P = _prices()
        fish = dict(P.get("fish_per_kg", {}))
        mods = {**P.get("mutations", {}), **P.get("attributes", {}), **ATTRS}
        try:
            g = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                            "guide_data.json")))
            for n, f in g.get("fish", {}).items():
                if f.get("value") and f.get("weight"):
                    fish[n] = f["value"] / f["weight"]   # = the wiki's price per kg
                else:
                    fish.setdefault(n, None)
            mods.update(g.get("mutations", {}))
            mods.update(ATTRS)
        except (OSError, ValueError):
            pass
        for z in SIZES:
            mods[z] = 1.0                              # size words don't change the price
        low_f = {k.lower(): k for k in fish}
        low_m = {k.lower(): k for k in mods}
        _NAMES = (fish, mods, low_f, low_m)
    return _NAMES


def _plain(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def parse_name(raw):
    """'Wastered Bluetin vuna' (a misread catch message) -> ('Mastered Bluefin Tuna',
    'Bluefin Tuna', ['Mastered']). Words before the fish are mutations/attributes/sizes; every
    part is matched to the wiki's names, forgiving a few misread letters. None if no fish fits."""
    fish, mods, low_f, low_m = _names()
    # letters the text reader mixes up: '@artish' (Oarfish), 'B0g' (Big)
    words = re.sub(r"(?<=[A-Za-z])0|0(?=[A-Za-z])", "o", _plain(raw).replace("@", "O")).replace("/", " ").split()
    if not words:
        return None
    fish_l = list(low_f)
    best = None
    for i in range(len(words)):
        # the words before the fish: each a known word (or two: "Black Ice", "Ocean's Apex")
        pre, j, ok, pre_score = [], 0, True, 0.0
        while j < i:
            two = " ".join(words[j:j + 2]).lower() if j + 1 < i else None
            if two and two in low_m:
                pre.append(low_m[two]); j += 2; pre_score += 1.0; continue
            w = words[j].lower()
            if w in low_m:
                pre.append(low_m[w]); pre_score += 1.0
            else:
                c, r_ = _close_mod(w, low_m)
                if c is None:
                    ok = False; break
                pre.append(c)
                pre_score += r_
            j += 1
        if not ok:
            continue
        rest = " ".join(words[i:]).lower()
        if rest in low_f:
            f, r = low_f[rest], 1.0
        else:
            m = [c for c in difflib.get_close_matches(rest, fish_l, 5, 0.75) if _fish_ok(rest, c)]
            if not m:
                continue
            rs = [(difflib.SequenceMatcher(None, rest, c).ratio(), c) for c in m]
            top = rs[0][0]
            r, c = max((r_ + 0.001 * min(SEEN_F[low_f[c]], 50), c) for r_, c in rs if r_ >= top - 0.08)
            f, r = low_f[c], min(r, 1.0)
        score = (r * len(rest) + pre_score * 5) / (len(rest) + 5 * len(pre))
        if best is None or score > best[0] + 1e-9:
            best = (score, f, pre)
        if r == 1.0 and pre_score == len(pre):
            break                                      # everything exact: done
    if best is None:
        return None
    _, f, pre = best
    for w in _plain(raw).split():
        if w in pre:
            SEEN[w] += 1                               # read exactly: remember it
    if _plain(raw).endswith(f):
        SEEN_F[f] += 1
    return " ".join(pre + [f]), f, pre


def clean_name(raw):
    """The catch name with misread letters fixed (or as read, if nothing fits)."""
    p = parse_name(raw)
    return p[0] if p else raw


def _match(word, options, cutoff):
    m = difflib.get_close_matches(word.lower(), [o.lower() for o in options], 1, cutoff)
    if not m:
        return None
    return next(o for o in options if o.lower() == m[0])


def value(name, kg):
    """Estimated sell value in C$ of one catch, or None if the fish has no price on the wiki.
    Names look like 'Big Gleebous Shiny Sawfish': size/mutation/attribute words, then the fish.
    Price = the wiki's C$ per kg x weight x every mutation/attribute multiplier."""
    p = parse_name(name)
    if p is None or kg is None:
        return None
    fish, mods, _, _ = _names()
    per_kg = fish.get(p[1])
    if not per_kg:
        return None
    mult = 1.0
    for w in p[2]:
        mult *= mods.get(w, 1.0)
    return math.ceil(math.ceil(per_kg * kg) * mult)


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
