"""Screen capture and detection of the Fisch reel bar / shake button."""
import logging

import mss
import numpy as np


class Screen:
    """Screen capture. Two methods: mss (CGWindowList) and a direct Quartz display grab;
    pick() benchmarks both on the real region and keeps the faster one."""
    method = "mss"

    def __init__(self):
        self._sct = None

    @property
    def sct(self):
        if self._sct is None:                 # lazily: mss needs an X display on Linux
            self._sct = mss.mss()
        return self._sct

    def grab(self, region):
        """Grab a region (in points). Returns (rgb array, pixels-per-point scale)."""
        if Screen.method == "quartz":
            img = _quartz_safe(region)
            if img is not None:
                return img, img.shape[1] / region["width"]
        if Screen.method == "grim":
            img = _grim_grab(region)
            if img is not None:
                return img, img.shape[1] / region["width"]
        img = np.asarray(self.sct.grab(region))
        return img[:, :, 2::-1], img.shape[1] / region["width"]

    @classmethod
    def pick(cls, region, n=15):
        import sys
        import time
        if sys.platform == "darwin":
            methods = ("mss", "quartz")
        else:                                  # X11: mss. Wayland (Hyprland/Sway): grim
            import os
            import shutil
            methods = []
            if os.environ.get("DISPLAY"):
                methods.append("mss")
            if os.environ.get("WAYLAND_DISPLAY") and shutil.which("grim"):
                methods.append("grim")
        _disp_cache.clear()                    # the window may have moved to another monitor
        res = {}
        for m in methods:
            cls.method = m
            s = cls()
            try:
                s.grab(region)
                t = time.time()
                for _ in range(n):
                    img, _ = s.grab(region)
                dt = (time.time() - t) / n
                if img is None or img.size == 0 or looks_blank(img):
                    continue                   # e.g. X11 capture of a Wayland window: black
                res[m] = dt
            except Exception:
                continue
        cls.method = min(res, key=res.get) if res else (methods[0] if methods else "mss")
        return cls.method, res


def looks_blank(img):
    """True for an all-black / single-colour picture (capture that can't see the game)."""
    small = img[::4, ::4]
    return float(small.std()) < 1.5


def _grim_grab(region):
    """Wayland (wlroots: Hyprland, Sway) capture via `grim`. Returns RGB at region size."""
    import subprocess
    try:
        out = subprocess.run(
            ["grim", "-g", f"{region['left']},{region['top']} {region['width']}x{region['height']}",
             "-t", "ppm", "-"], capture_output=True, timeout=3).stdout
    except Exception:
        return None
    try:                                       # binary PPM: P6\n<w> <h>\n<max>\n<data>
        parts, pos = [], 0
        while len(parts) < 4:
            while out[pos:pos + 1].isspace():
                pos += 1
            if out[pos:pos + 1] == b"#":
                pos = out.index(b"\n", pos) + 1
                continue
            end = pos
            while not out[end:end + 1].isspace():
                end += 1
            parts.append(out[pos:end])
            pos = end
        pos += 1
        w, h = int(parts[1]), int(parts[2])
        img = np.frombuffer(out, np.uint8, w * h * 3, pos).reshape(h, w, 3)
    except Exception:
        return None
    if w != region["width"]:                    # HiDPI scaling: bring back to logical size
        from PIL import Image
        img = np.asarray(Image.fromarray(img).resize((region["width"], region["height"])))
    return img


_pool = None
_stalled = None


def _quartz_safe(region, limit=0.5):
    """Quartz grab with a time limit. Very rarely macOS hangs a screen grab for ~30 s
    (seen mid-reel: the fish got away while the macro was frozen). Grab on a helper
    thread; if it doesn't answer within `limit`, return None (the caller then uses mss)
    and keep using mss until the hung grab finally returns."""
    global _pool, _stalled
    if _stalled is not None:
        if not _stalled.done():
            return None
        _stalled = None
        logging.getLogger("fisch").info("screen grab recovered - back to quartz")
    if _pool is None:                    # first grab: slow one-off setup, no time limit
        from concurrent.futures import ThreadPoolExecutor
        _pool = ThreadPoolExecutor(1, thread_name_prefix="grab")
        _pool.submit(_quartz_grab, region).result()
    fut = _pool.submit(_quartz_grab, region)
    from concurrent.futures import TimeoutError as _Timeout
    try:
        return fut.result(timeout=limit)
    except _Timeout:
        _stalled = fut
        logging.getLogger("fisch").warning("screen grab hung - switching to the backup method")
        return None
    except Exception:
        return None


_disp_cache = {}


def _display_for(region):
    """The display the region is on, and that display's top-left corner (global points).
    CGDisplayCreateImageForRect wants the rect relative to that display: with the game on a
    second monitor, grabbing the main display would show the wrong place. (Cached: cheap.)"""
    import Quartz
    key = (region["left"], region["top"], region["width"], region["height"])
    hit = _disp_cache.get(key)
    if hit is not None:
        return hit
    cx, cy = region["left"] + region["width"] / 2, region["top"] + region["height"] / 2
    err, ids, n = Quartz.CGGetDisplaysWithPoint(Quartz.CGPointMake(cx, cy), 4, None, None)
    disp = ids[0] if (err == 0 and n) else Quartz.CGMainDisplayID()
    b = Quartz.CGDisplayBounds(disp)
    hit = (disp, b.origin.x, b.origin.y)
    if len(_disp_cache) > 64:
        _disp_cache.clear()
    _disp_cache[key] = hit
    return hit


def _quartz_grab(region):
    try:
        import Quartz
    except ImportError:
        return None
    disp, ox, oy = _display_for(region)
    rect = Quartz.CGRectMake(region["left"] - ox, region["top"] - oy, region["width"], region["height"])
    img = Quartz.CGDisplayCreateImageForRect(disp, rect)
    if img is None:
        return None
    w, h = Quartz.CGImageGetWidth(img), Quartz.CGImageGetHeight(img)
    bpr = Quartz.CGImageGetBytesPerRow(img)
    data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(img))
    buf = np.frombuffer(data, dtype=np.uint8)[:h * bpr]
    arr = buf.reshape(h, bpr // 4, 4)[:, :w]
    k = int(round(w / max(region["width"], 1)))
    if k >= 2:                                   # Retina: back to 1 pixel per point
        arr = arr[::k, ::k]
    return arr[:, :, 2::-1]


def color_mask(rgb, color, tol):
    c = np.array(color, dtype=np.int16)
    return (np.abs(rgb.astype(np.int16) - c) <= tol).all(axis=2)


def run_mask(m, n, axis):
    """True where a pixel starts a run of >= n consecutive True pixels along axis."""
    L = m.shape[axis]
    res = np.zeros_like(m)
    if L < n:
        return res
    acc = None
    for k in range(n):
        idx = [slice(None), slice(None)]
        idx[axis] = slice(k, L - n + 1 + k)
        part = m[tuple(idx)]
        acc = part.copy() if acc is None else (acc & part)
    idx = [slice(None), slice(None)]
    idx[axis] = slice(0, L - n + 1)
    res[tuple(idx)] = acc
    return res


class ReelReading:
    __slots__ = ("fish", "bar_l", "bar_r", "fish_rgb", "bar_rgb")

    def __init__(self, fish, bar_l=None, bar_r=None, fish_rgb=None, bar_rgb=None):
        self.fish, self.bar_l, self.bar_r = fish, bar_l, bar_r
        self.fish_rgb, self.bar_rgb = fish_rgb, bar_rgb


def read_reel(rgb, cfg):
    """Fish + white bar inside a reel band. Positions are fractions 0..1 of band width.
    Also returns the mean colours actually seen, so the macro can adapt to colour drift."""
    w = rgb.shape[1]
    raw_fish = color_mask(rgb, cfg["fish_color"], cfg["fish_tol"])
    fish_m = run_mask(raw_fish, 4, axis=0)
    cols = np.where(fish_m.any(axis=0))[0]
    if cols.size == 0:
        return None
    rows = np.where(fish_m.any(axis=1))[0]
    fish_x = float(np.median(cols)) / w
    fish_rgb = rgb[raw_fish].mean(axis=0)
    r0, r1 = max(rows.min() - 2, 0), min(rows.max() + 6, rgb.shape[0])
    raw_bar = color_mask(rgb[r0:r1], cfg["bar_color"], cfg["bar_tol"])
    bar_m = run_mask(raw_bar, 6, axis=1)
    bcols = np.where(bar_m.sum(axis=0) >= max(2, (r1 - r0) // 4))[0]
    if bcols.size < 3:
        return ReelReading(fish_x, fish_rgb=fish_rgb)
    return ReelReading(fish_x, bcols.min() / w, (bcols.max() + 6) / w,
                       fish_rgb, rgb[r0:r1][raw_bar].mean(axis=0))


def locate_reel(rgb, cfg, scale, win, exclude=()):
    """Scan the WHOLE window for the reel minigame; return a narrow screen region or None.

    The reel = a vertical stroke of the fish colour in the same rows as a long horizontal
    run of the bar colour, so scattered look-alike pixels (water, sky, UI) are ignored."""
    s = 2
    small = rgb[::s, ::s]
    stroke = run_mask(color_mask(small, cfg["fish_color"], cfg["fish_tol"]), 5, axis=0)
    srows = np.where(stroke.any(axis=1))[0]
    if srows.size == 0:
        return None
    bar = run_mask(color_mask(small, cfg["bar_color"], cfg["bar_tol"]), 12, axis=1)
    brow = bar.any(axis=1)
    for band in np.split(srows, np.where(np.diff(srows) > 3)[0] + 1):
        r0, r1 = int(band[0]), int(band[-1]) + 5
        if r1 - r0 > 70 or not brow[max(r0 - 4, 0):r1 + 4].any():
            continue
        # Fisch's reel bar sits in the lower part of the screen
        if (r0 + r1) / 2 / small.shape[0] < cfg["reel_min_y"]:
            continue
        pad = 8
        top_px = max(r0 - pad, 0) * s
        bot_px = min(r1 + pad, small.shape[0]) * s
        top_pt = win["top"] + int(top_px / scale)
        bot_pt = win["top"] + int(bot_px / scale)
        if any(top_pt < b and bot_pt > a for a, b in exclude):
            continue  # a spot that previously turned out to be a fake reel
        return {"left": win["left"], "top": top_pt,
                "width": win["width"], "height": max(bot_pt - top_pt, 8)}
    return None


def find_shake_button(rgb, cfg, scale, region):
    """Centroid of the largest bright-white blob (the SHAKE button), as a screen point."""
    h, w = rgb.shape[:2]
    m = rgb.min(axis=2) >= cfg["shake_white_min"]
    m[: int(h * 0.12)] = False
    m[int(h * 0.80):] = False
    cell = max(int(40 * scale / 2), 10)
    gh, gw = h // cell, w // cell
    if gh == 0 or gw == 0:
        return None
    grid = m[: gh * cell, : gw * cell].reshape(gh, cell, gw, cell).sum(axis=(1, 3))
    gy, gx = np.unravel_index(np.argmax(grid), grid.shape)
    if grid[gy, gx] < cell * cell * 0.08:
        return None
    y0, y1 = max((gy - 1) * cell, 0), min((gy + 2) * cell, h)
    x0, x1 = max((gx - 1) * cell, 0), min((gx + 2) * cell, w)
    ys, xs = np.nonzero(m[y0:y1, x0:x1])
    return region["left"] + (xs.mean() + x0) / scale, region["top"] + (ys.mean() + y0) / scale


def thumb(rgb):
    return rgb[::24, ::24].astype(np.int16)
