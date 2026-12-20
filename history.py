"""Fishing history: one line per reel in history.csv (time, rod, result, perfect), so the History
window can show catches and perfect % per day. The first time, it fills in the past from the
macro's own log (macro.log, macro.log.1). Stays on this Mac; never sent anywhere."""
import csv
import os
import re
import time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "history.csv")
LOGS = [os.path.join(HERE, "macro.log.1"), os.path.join(HERE, "macro.log")]
HEAD = ["time", "rod", "result", "perfect"]

_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+(.*)$")
_ROD = re.compile(r"^rod: ([^:]+):")


def record(rod, result, perfect=None, path=None):
    """result: 'caught' or 'lost'; perfect: True / False / None (not known)."""
    path = path or PATH
    try:
        new = not os.path.exists(path)
        if new:
            backfill(path)
            new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(HEAD)
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), (rod or "").replace(",", " "), result,
                        "" if perfect is None else int(bool(perfect))])
    except OSError:
        pass


def from_logs(logs=None):
    """Reels the macro wrote in its log: [(time, rod, result, perfect)]."""
    out, rod = [], ""
    for p in (logs or LOGS):
        try:
            f = open(p, errors="replace")
        except OSError:
            continue
        with f:
            for line in f:
                m = _LINE.match(line)
                if not m:
                    continue
                t, msg = m.groups()
                r = _ROD.match(msg)
                if r:
                    rod = r.group(1).strip()
                elif msg.startswith("CAUGHT #"):
                    perfect = (None if "PERFECT" not in msg and "not perfect" not in msg
                               else "not perfect" not in msg)
                    if perfect is not None and "Oath" in rod and "Oath bar" not in msg:
                        # before the macro judged the Oath from its bar (Dec 2026), its "fish
                        # out of bar" check called a third of real perfects "not perfect":
                        # those days show catches but no perfect % rather than a wrong one
                        perfect = None
                    out.append((t, rod, "caught", perfect))
                elif msg.startswith("fish LOST"):
                    out.append((t, rod, "lost", None))
    out.sort()
    return out


def backfill(path=None, logs=None):
    """Make history.csv from the logs (only if it doesn't exist yet)."""
    path, logs = path or PATH, logs or LOGS              # (looked up now: tests point them elsewhere)
    if os.path.exists(path):
        return
    rows = from_logs(logs)
    if not rows:
        return
    tmp = path + ".tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEAD)
        for t, rod, res, perf in rows:
            w.writerow([t, rod.replace(",", " "), res, "" if perf is None else int(perf)])
    os.replace(tmp, path)


def load(path=None):
    path = path or PATH
    if not os.path.exists(path):
        backfill(path)
    rows = []
    try:
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                rows.append(r)
    except OSError:
        pass
    return rows


def per_day(rows=None, days=14, rod=None):
    """{date: {"caught", "lost", "perfect", "judged"}} for the last `days` days (oldest first);
    days with no fishing are included as zeros so the chart has no gaps."""
    rows = load() if rows is None else rows
    d = defaultdict(lambda: {"caught": 0, "lost": 0, "perfect": 0, "judged": 0})
    for r in rows:
        if rod and r.get("rod") != rod:
            continue
        day = r["time"][:10]
        if r["result"] == "caught":
            d[day]["caught"] += 1
            if r.get("perfect") in ("0", "1"):
                d[day]["judged"] += 1
                d[day]["perfect"] += r["perfect"] == "1"
        elif r["result"] == "lost":
            d[day]["lost"] += 1
    today = time.time()
    out = []
    for k in range(days - 1, -1, -1):
        day = time.strftime("%Y-%m-%d", time.localtime(today - k * 86400))
        out.append((day, dict(d[day]) if day in d else {"caught": 0, "lost": 0, "perfect": 0, "judged": 0}))
    return out


def totals(rows=None):
    rows = load() if rows is None else rows
    caught = sum(r["result"] == "caught" for r in rows)
    judged = [r for r in rows if r["result"] == "caught" and r.get("perfect") in ("0", "1")]
    perfect = sum(r["perfect"] == "1" for r in judged)
    rods = defaultdict(int)
    for r in rows:
        if r["result"] == "caught" and r.get("rod"):
            rods[r["rod"]] += 1
    days = defaultdict(int)
    for r in rows:
        if r["result"] == "caught":
            days[r["time"][:10]] += 1
    best = max(days.items(), key=lambda kv: kv[1]) if days else None
    return {"caught": caught, "lost": sum(r["result"] == "lost" for r in rows),
            "perfect_rate": perfect / len(judged) if judged else None, "judged": len(judged),
            "rods": dict(rods), "best_day": best}


if __name__ == "__main__":
    for day, v in per_day():
        pr = f"{v['perfect'] / v['judged']:.0%}" if v["judged"] else "—"
        print(day, f"{v['caught']:5d} caught  {v['lost']:3d} lost  perfect {pr}")
    print(totals())
