"""The "tuning file": one small zip of this session's recorded reels, to send to whoever tunes
the macro (it fits Discord's 10 MB limit).

Inside: every reel's frame log (frames.csv: time, button, fish, bar, progress - tiny), and the
recorded pictures of the worst reels (lost / least perfect) plus a couple of good ones, as JPEGs,
added while the file stays under the size limit. Also session.txt: the session summary and the
macro's own lines about each reel. No settings, catch list, learned data or full log.

    python reel_pack.py [hours back]      (makes the file on the Desktop)
"""
import csv
import io
import os
import re
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REELS = os.path.join(HERE, "debug", "reels")
LOG = os.path.join(HERE, "macro.log")
LIMIT = 9.5 * 1024 * 1024
STRIP_H = 222


def _reel_time(name):
    try:
        return time.mktime(time.strptime(name[:15], "%Y%m%d_%H%M%S"))
    except ValueError:
        return None


def _rows(folder):
    out = []
    try:
        with open(os.path.join(folder, "frames.csv")) as f:
            for r in csv.DictReader(f):
                try:
                    out.append((float(r["t"]), float(r["fish"]) if r["fish"] not in ("", "None") else None,
                                float(r["bar_l"]) if r["bar_l"] not in ("", "None") else None,
                                float(r["bar_r"]) if r["bar_r"] not in ("", "None") else None))
                except (KeyError, ValueError):
                    pass
    except OSError:
        pass
    return out


def badness(folder):
    """Higher = worse reel (more worth a look): lost reels first, then time the fish looked out."""
    name = os.path.basename(folder)
    rows = _rows(folder)
    out = 0.0
    for a, b in zip(rows, rows[1:]):
        if None not in b[1:] and not (b[2] <= b[1] <= b[3]):
            out += min(b[0] - a[0], 0.1)
    return (100.0 if name.endswith("_lost") else 0.0) + out


def session_reels(since):
    if not os.path.isdir(REELS):
        return []
    out = []
    for n in sorted(os.listdir(REELS)):
        t = _reel_time(n)
        p = os.path.join(REELS, n)
        if t is not None and t >= since - 5 and os.path.isfile(os.path.join(p, "frames.csv")):
            out.append(p)
    return out


def _clean(text):
    home = os.path.expanduser("~")
    text = text.replace(home, "~")
    return re.sub("/" + "Us" + r"ers/[^/\s]+", "~", text)    # any home folder (split so scans stay clean)


def _log_lines(since):
    """The macro's own lines for this session that are about reels (no settings or paths)."""
    keep = ("CAUGHT", "LOST", "rod:", "learned this rod", "reader", "perfect", "reel speed", "god-fight",
            "boss", "dodge", "Special", "special")
    out = []
    try:
        with open(LOG, errors="ignore") as f:
            for ln in f:
                try:
                    t = time.mktime(time.strptime(ln[:19], "%Y-%m-%d %H:%M:%S"))
                except ValueError:
                    continue
                if t >= since - 5 and any(k in ln for k in keep):
                    out.append(_clean(ln.rstrip()))
    except OSError:
        pass
    return out[-3000:]


def _jpeg_pictures(folder, every=2, quality=60, kind="bands"):
    """This reel's pictures as JPEG stacks (every `every`-th picture), plus the matching csv.
    kind "bands" = the reel bar, "popup" = Black Fairy's Special Action popup."""
    from PIL import Image
    import numpy as np
    try:
        with open(os.path.join(folder, kind + ".csv")) as f:
            head = f.readline().strip()
            bt = [ln.split(",")[1] for ln in f if ln.strip()]
    except (OSError, IndexError):
        return []
    files = sorted(x for x in os.listdir(folder) if x.startswith(kind + "_") and x.endswith(".png"))
    strips, ts, k = [], [], 0
    for fn in files:
        try:
            im = np.array(Image.open(os.path.join(folder, fn)).convert("RGB"))
        except Exception:
            break
        n_in = min(40, len(bt) - k) if kind == "popup" else 40
        h = (STRIP_H if im.shape[0] % STRIP_H == 0 else max(1, im.shape[0] // 40)) if kind == "bands" \
            else max(1, im.shape[0] // max(1, n_in))
        for j in range(im.shape[0] // h):
            if k < len(bt) and k % every == 0:
                strips.append(im[j * h:(j + 1) * h])
                ts.append(bt[k])
            k += 1
    out = []
    for i in range(0, len(strips), 40):
        buf = io.BytesIO()
        Image.fromarray(np.vstack(strips[i:i + 40])).save(buf, "JPEG", quality=quality)
        out.append((f"{kind}_{i // 40:02d}.jpg", buf.getvalue()))
    out.append((kind + ".csv", (head + "\n" + "".join(f"{i},{t}\n" for i, t in enumerate(ts))).encode()))
    return out


def make_pack(since, summary="", version="", out_dir=None, limit=LIMIT):
    """Make the tuning file. Returns (path, note) or (None, why)."""
    reels = session_reels(since)
    if not reels:
        return None, "no reels were recorded this session (is the flight recorder on in Settings?)"
    out_dir = out_dir or os.path.join(os.path.expanduser("~"), "Desktop")
    if not os.path.isdir(out_dir):
        out_dir = HERE
    rods = sorted({"_".join(os.path.basename(r).split("_")[2:-1]).replace("-", " ") for r in reels} - {""})
    stamp = time.strftime("%Y-%m-%d %H%M")
    path = os.path.join(out_dir, f"Fisch reels {stamp}.zip")
    lines = _log_lines(since)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        info = [f"Fisch Macro tuning file, {stamp}", f"version {version}" if version else "",
                f"rods: {', '.join(rods)}", f"reels: {len(reels)}", "", _clean(summary), "",
                "--- the macro's lines about these reels ---"] + lines
        z.writestr("session.txt", "\n".join(x for x in info if x is not None))
        for r in reels:
            n = os.path.basename(r)
            for fn in ("frames.csv", "special.csv"):
                p = os.path.join(r, fn)
                if os.path.exists(p):
                    z.write(p, f"reels/{n}/{fn}")
    # Black Fairy: its Special Action popups first (every picture: they show where each press landed)
    ranked = sorted(reels, key=badness, reverse=True)
    pops = 0
    for r in ranked:
        if os.path.getsize(path) > limit * 0.6:
            break
        parts = _jpeg_pictures(r, every=1, quality=70, kind="popup")
        if parts and os.path.getsize(path) + sum(len(b) for _, b in parts) <= limit * 0.6:
            with zipfile.ZipFile(path, "a", zipfile.ZIP_STORED) as z:
                for fn, data in parts:
                    z.writestr(f"reels/{os.path.basename(r)}/{fn}", data)
            pops += 1
    # reel pictures: worst reels first, then a couple of good ones, while it stays under the limit
    good = [r for r in reversed(ranked) if not r.endswith("_lost")][:2]
    order = [r for r in ranked if r not in good][:12]
    order = order[:max(0, len(order))] + good
    pics = 0
    for r in order:
        size = os.path.getsize(path)
        if size > limit * 0.9:
            break
        parts = _jpeg_pictures(r)
        if not parts:
            continue
        add = sum(len(b) for _, b in parts)
        if size + add > limit:
            parts = _jpeg_pictures(r, every=4, quality=50)
            add = sum(len(b) for _, b in parts)
            if size + add > limit:
                continue
        n = os.path.basename(r)
        with zipfile.ZipFile(path, "a", zipfile.ZIP_STORED) as z:
            for fn, data in parts:
                z.writestr(f"reels/{n}/{fn}", data)
        pics += 1
    mb = os.path.getsize(path) / 1024 / 1024
    extra = f", {pops} with Special Action popups" if pops else ""
    return path, f"{len(reels)} reels ({pics} with pictures{extra}), {mb:.1f} MB"


if __name__ == "__main__":
    import sys
    hrs = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
    p, note = make_pack(time.time() - hrs * 3600, out_dir=os.environ.get("PACK_DIR"))
    print(p, note)
