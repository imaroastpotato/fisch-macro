"""Fisch Guide: type a rod -> the best enchantments for it; type a fish -> the best bait for it
(and where / when to find it). Data: guide_data.json, made by build_guide.py from fischipedia.org
(the Fisch wiki); the recommendations are the wiki community's. Works offline.

    python guide_ui.py          (also opens from the macro's window: the 📖 button)
"""
import json
import os
import re
import sys
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
BG, PANEL, LINE = "#231b19", "#30251f", "#3d2f27"          # the same cosy colours as the window
FG, DIM, FAINT = "#f6ead8", "#c4ae99", "#8f7a69"
ACCENT, GOLD, BLUE, PINK = "#93d69a", "#ffd36b", "#8cc4f0", "#f5a3c2"
SANS = "Avenir Next" if sys.platform == "darwin" else "DejaVu Sans"
ROUND = "Arial Rounded MT Bold" if sys.platform == "darwin" else "DejaVu Sans"
PICK = "#5f9e6a"

RELIC = {"Regular": "Enchant Relic", "Exalted": "Exalted Relic", "Cosmic": "Cosmic Relic",
         "Twisted": "Twisted Relic", "Sovereign": "Sovereign (Keeper's Altar)",
         "Affixes": "Sovereign affix", "Limited": "Limited relic", "Quest": "quest reward",
         "Miscellaneous": "special"}
RARITY_COL = {"Common": "#b8bcc4", "Uncommon": "#7bd88f", "Unusual": "#7bd88f", "Rare": "#6cb6ff",
              "Legendary": "#ffb347", "Mythical": "#ff7eb6", "Exotic": "#c77dff", "Secret": "#5ce1e6",
              "Divine Secret": "#ffd166", "Limited": "#ff8c42", "Special": "#ff6b6b", "Apex": "#ff5c5c",
              "Relic": "#3ddc84", "Gemstone": "#5ce1e6", "Extinct": "#a0a4ab"}

_DATA = None


def data():
    global _DATA
    if _DATA is None:
        _DATA = json.load(open(os.path.join(HERE, "guide_data.json"), encoding="utf-8"))
        try:
            _DATA["rodstats"] = json.load(open(os.path.join(HERE, "rods.json")))["rods"]
        except Exception:
            _DATA["rodstats"] = {}
    return _DATA


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def find(names, query, n=12):
    """Names matching what was typed: exact, then starts-with, then contains (all words)."""
    q = _norm(query)
    if not q:
        return []
    words = q.split()
    scored = []
    for name in names:
        k = _norm(name)
        if k == q:
            s = 0
        elif k.startswith(q):
            s = 1
        elif all(w in k for w in words):
            s = 2 + k.find(words[0]) / 100
        else:
            continue
        scored.append((s, len(k), name))
    return [x[2] for x in sorted(scored)[:n]]


def best_match(names, text):
    """Fish names from the catch log carry mutations in front ('Mastered Chinook Salmon')."""
    words = (text or "").split()
    for i in range(len(words)):
        cand = " ".join(words[i:])
        for name in names:
            if _norm(name) == _norm(cand):
                return name
    return None


# ------------------------------------------------------------------ the advice itself
def rod_advice(rod):
    d = data()
    info = d["rods"].get(rod, {})
    out = []
    st = d["rodstats"].get(rod)
    if st:
        def f(v, suf=""):
            return "?" if v in (None, "") else (f"{v:g}{suf}" if isinstance(v, (int, float)) else f"{v}{suf}")
        out.append(("stats", f"Lure {f(st.get('lure'), '%')}   Luck {f(st.get('luck'), '%')}   "
                             f"Control {f(st.get('control'))}   Resilience {f(st.get('resilience'), '%')}"))
    if not info.get("builds"):
        out.append(("text", "The wiki has no enchantment advice for this rod yet."))
        return out
    used = []
    for b in info["builds"]:
        out.append(("build", b["kind"], " + ".join(b["enchants"]), b.get("why", ""), b.get("alt", "")))
        used += [e for e in b["enchants"] if e not in used]
    out.append(("h2", "What they do"))
    for e in used:
        en = d["enchants"].get(e)
        if en:
            out.append(("ench", e, RELIC.get(en["type"], en["type"]), en["effect"], en.get("tip", "")))
        else:
            out.append(("ench", e, "", "(no description on the wiki's Enchanting page)", ""))
    return out


def fish_advice(fish):
    d = data()
    f = d["fish"].get(fish)
    if not f:
        return [("text", "Unknown fish.")]
    out = []
    bits = [x for x in (f.get("rarity"), f.get("where")) if x]
    out.append(("fishline", f.get("rarity", ""), "  ·  ".join(bits[1:]) if len(bits) > 1 else ""))
    if f.get("not_a_fish"):
        out.append(("dim", "Not a fish: an item or other catch"))
    when = []
    for k, label in (("season", "Season"), ("weather", "Weather"), ("time", "Time"), ("event", "Event")):
        if f.get(k):
            when.append(f"{label}: {f[k].replace(chr(10), ', ')}")
    if when:
        out.append(("dim", "   ".join(when)))
    baits = d["baits"]
    pref = [b for b in f.get("bait", []) if b]
    known = [b for b in pref if b in baits]

    def luck(b):
        x = baits[b]
        return (x.get("pref_luck") or 0) + (x.get("univ_luck") or 0)
    if known:
        hard = lambda b: baits[b].get("rarity") in ("Special", "Limited")
        known.sort(key=lambda b: (hard(b), -luck(b)))   # baits you can get first, then by luck
        out.append(("h2", "Best bait" if len(known) == 1 else "Best bait (it likes these)"))
        for b in known:
            out.append(("bait", b, baits[b], True))
        others = [b for b in pref if b not in baits]
        if others:
            out.append(("dim", "Also likes: " + ", ".join(others)))
    elif pref:
        out.append(("h2", "Best bait"))
        out.append(("text", "It likes: " + ", ".join(pref) + " (a special / event bait)."))
    else:
        out.append(("h2", "No favourite bait"))
        out.append(("text", "This fish has no preferred bait, so use one with high universal luck:"))
        top = sorted((b for b in baits if baits[b].get("univ_luck")), key=lambda b: -baits[b]["univ_luck"])
        for b in top[:4]:
            out.append(("bait", b, baits[b], False))
    out += fish_details(f)
    return out


def _n(v):
    if v is None:
        return ""
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:g}"


def fish_details(f):
    """Everything else the wiki says about a fish."""
    out = []
    pct = lambda p: p if p.endswith("%") else p + "%"
    rows = []
    if f.get("difficulty"):
        rows.append(f"Difficulty: {f['difficulty']} (resilience {_n(f.get('resilience'))})")
    if f.get("behavior"):
        rows.append("Moves: " + f["behavior"])
    if f.get("progress"):
        rows.append("Reel progress speed: " + pct(f["progress"].strip())
                    + (" (locked: most boosts don't change it)" if f.get("progress_locked") else ""))
    if f.get("true_progress"):
        rows.append("True progress speed: " + pct(f["true_progress"].strip()))
    if f.get("base_chance") is not None:
        rows.append(f"Base catch chance: {f['base_chance']:g}% ({f.get('luck_effect', '')})")
    if f.get("set_chance"):
        rows.append("Set chance: " + f["set_chance"])
    if f.get("passive_block"):
        rows.append(f"Passive-blocked: level {f['passive_block']} (some rod passives don't work on it)")
    if f.get("source"):
        rows.append("Caught with: " + f["source"])
    if rows:
        out.append(("h2", "Catching it"))
        out += [("text", r) for r in rows]
    rows = []
    if f.get("spots"):
        rows.append("Spots: " + "; ".join(f["spots"]))
    if f.get("crab_cages"):
        rows.append("Crab cages: " + "; ".join(f["crab_cages"]))
    if f.get("admin_events"):
        rows.append("Admin events: " + "; ".join(f["admin_events"]))
    if f.get("radar"):
        rows.append("Radar: " + "; ".join(f["radar"]))
    if f.get("recommended_rod"):
        rows.append("Wiki's recommended rod: " + f["recommended_rod"])
    if f.get("removed"):
        rows.append("Removed from the game.")
    if rows:
        out.append(("h2", "Where to find it"))
        out += [("text", r) for r in rows]
    rows = []
    if f.get("value") is not None:
        rows.append(f"Base value: C${_n(f['value'])}")
    if f.get("weight") is not None:
        rows.append(f"Base weight: {_n(f['weight'])} kg" + (f" (range {_n(f['weight_range'])} kg)" if f.get("weight_range") else ""))
    if f.get("xp") is not None:
        rows.append(f"XP: {_n(f['xp'])}")
    for k, label in (("tier", "Tier"), ("type", "Type"), ("value_type", "Value type"), ("chance_group", "Luck group")):
        if f.get(k):
            rows.append(f"{label}: {f[k]}")
    if rows:
        out.append(("h2", "Worth"))
        out += [("text", r) for r in rows]
    for head, body in (f.get("wiki") or {}).items():
        if head == "About":
            continue
        out.append(("h2", head))
        out.append(("text" if head != "Catch Quips" else "dim", body))
    return out


# ------------------------------------------------------------------ window
def _auto_refresh(days=3.0):
    """If this Mac keeps the wiki pages (bigdata/keep/wiki_pages) and they're older than `days`,
    fetch only the changed pages in the background (build_guide.py --refresh); the new data is
    used the next time the Guide opens. Copies without the pages (friends) skip this: their
    Guide data arrives with each update."""
    if os.environ.get("FM_NO_GUIDE_REFRESH") == "1":
        return
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        stamp = os.path.join(here, "bigdata", "keep", "wiki_pages", "stamp.txt")
        if not os.path.exists(stamp) or time.time() - os.path.getmtime(stamp) < days * 86400:
            return
        lock = stamp + ".running"
        if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 1800:
            return
        open(lock, "w").write(str(os.getpid()))
        import subprocess
        subprocess.Popen(["nice", "-n", "15", sys.executable, os.path.join(here, "build_guide.py"), "--refresh"],
                         cwd=here, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except Exception:
        pass


def right_now(time_, weather, season="Any"):
    """Fish you can catch now: their time / weather / season fit (empty in the wiki = any),
    not extinct / limited / event-only. Returns ([(name, fish)] by value, [(place, n, best)])."""
    def fits(field, want):
        if not field or field == "None" or want == "Any":
            return True
        return want in [x.strip() for x in field.split(";")]
    out = []
    for name, v in data()["fish"].items():
        where = v.get("where") or ""
        if not where or v.get("event") or v.get("rarity") in ("Extinct", "Limited", "Special") \
                or "admin" in where.lower() or "event" in where.lower() or "hunt" in where.lower():
            continue
        if fits(v.get("time"), time_) and fits(v.get("weather"), weather) and fits(v.get("season"), season):
            out.append((name, v))
    out.sort(key=lambda kv: -(kv[1].get("value") or 0))
    places = {}
    for name, v in out:
        p = places.setdefault("Anywhere" if v["where"] == "Regionless" else v["where"], [0, 0.0, 0.0])
        p[0] += 1
        p[1] = max(p[1], v.get("value") or 0)
        p[2] += v.get("value") or 0
    best = sorted(((w, n, top, tot) for w, (n, top, tot) in places.items()), key=lambda x: -x[3])
    return out, [(w, n, top) for w, n, top, _ in best]


class GuideWindow:
    def __init__(self, parent=None, macro=None):
        _auto_refresh()
        self.m = macro
        self.own_root = parent is None
        w = self.win = tk.Tk() if parent is None else tk.Toplevel(parent)
        w.title("Fisch Guide")
        w.configure(bg=BG)
        w.geometry("560x640")
        w.minsize(460, 420)
        try:
            data()
        except Exception as ex:
            tk.Label(w, text=f"The guide data is missing:\n{ex}", bg=BG, fg=FG).pack(padx=20, pady=20)
            return
        head = tk.Frame(w, bg=BG)
        head.pack(fill="x", padx=18, pady=(14, 4))
        tk.Label(head, text="Guide", bg=BG, fg=FG, font=(ROUND, 20)).pack(side="left")
        tabs = tk.Frame(head, bg=BG)
        tabs.pack(side="right")
        self.tab_btns = {}
        for key, label in (("rod", "Rod → enchants"), ("fish", "Fish → bait"), ("now", "Right now"),
                           ("ask", "Ask ✦")):
            b = tk.Label(tabs, text=label, bg=PANEL, fg=DIM, padx=8, pady=5, cursor="hand2",
                         font=(SANS, 12))
            b.pack(side="left", padx=(5, 0))
            b.bind("<ButtonRelease-1>", lambda e, k=key: self.set_tab(k))
            self.tab_btns[key] = b

        box = self.box = tk.Frame(w, bg=LINE)
        box.pack(fill="x", padx=18, pady=(8, 0))
        # "Right now": pick the in-game time, weather and season (chips), shown only on that tab
        self.now = {"time": "Day", "weather": "Clear", "season": "Any"}
        self.now_bar = tk.Frame(w, bg=BG)
        self.now_chips = {}
        for field, opts in (("time", ("Day", "Night")),
                            ("weather", ("Clear", "Rain", "Foggy", "Windy", "Stormy")),
                            ("season", ("Any", "Spring", "Summer", "Autumn", "Winter"))):
            row = tk.Frame(self.now_bar, bg=BG)
            row.pack(anchor="w", pady=2)
            tk.Label(row, text=field.capitalize(), bg=BG, fg=FAINT, width=8, anchor="w",
                     font=(SANS, 11)).pack(side="left")
            for o in opts:
                b = tk.Label(row, text=o, bg=PANEL, fg=DIM, padx=10, pady=3, cursor="hand2", font=(SANS, 11))
                b.pack(side="left", padx=(0, 5))
                b.bind("<ButtonRelease-1>", lambda e, f=field, v=o: self._now_pick(f, v))
                self.now_chips[(field, o)] = b
        self.q = tk.StringVar()
        self.entry = tk.Entry(box, textvariable=self.q, bg=PANEL, fg=FG, insertbackground=FG,
                              relief="flat", font=(SANS, 15), highlightthickness=0)
        self.entry.pack(fill="x", padx=1, pady=1, ipady=7, ipadx=8)
        self.sugg = tk.Listbox(w, bg=PANEL, fg=FG, selectbackground=PICK, relief="flat",
                               highlightthickness=0, font=(SANS, 13), height=6, activestyle="none")
        self.q.trace_add("write", lambda *a: self._suggest())
        self.entry.bind("<Return>", lambda e: self._ask() if self.tab == "ask" else self._pick_first())
        self.entry.bind("<Down>", lambda e: self._focus_list())
        self.sugg.bind("<ButtonRelease-1>", lambda e: self._pick_sel())
        self.sugg.bind("<Return>", lambda e: self._pick_sel())

        self.out = tk.Text(w, bg=BG, fg=FG, relief="flat", wrap="word", highlightthickness=0,
                           padx=4, pady=6, font=(SANS, 13), cursor="arrow", spacing1=2, spacing3=2)
        self.out.pack(fill="both", expand=True, padx=16, pady=(10, 4))
        t = self.out
        t.tag_configure("h1", font=(ROUND, 19), spacing1=4, spacing3=2)
        t.tag_configure("h2", font=(SANS, 14, "bold"), foreground=ACCENT, spacing1=14, spacing3=4)
        t.tag_configure("kind", font=(SANS, 11, "bold"), foreground=GOLD, spacing1=10)
        t.tag_configure("combo", font=(SANS, 16, "bold"), foreground=FG)
        t.tag_configure("why", foreground=DIM)
        t.tag_configure("alt", foreground=BLUE)
        t.tag_configure("ename", font=(SANS, 13, "bold"), spacing1=8)
        t.tag_configure("relic", foreground=PINK, font=(SANS, 11))
        t.tag_configure("eff", foreground=FG, lmargin1=14, lmargin2=24)
        t.tag_configure("tip", foreground=DIM, lmargin1=14, lmargin2=14, font=(SANS, 12, "italic"))
        t.tag_configure("dim", foreground=DIM)
        t.tag_configure("stats", foreground=DIM, font=(SANS, 12))
        t.tag_configure("bait", font=(SANS, 16, "bold"), foreground=GOLD, spacing1=6)
        t.tag_configure("baitstat", foreground=FG, lmargin1=14, lmargin2=14)
        for name, col in RARITY_COL.items():
            t.tag_configure("r_" + name, foreground=col, font=(SANS, 13, "bold"))
        tk.Label(w, text="Advice from fischipedia.org (the Fisch wiki) · " + data().get("source", "").split(", ")[-1],
                 bg=BG, fg=FAINT, font=(SANS, 10)).pack(pady=(0, 8))

        self.tab = None
        start_fish = self._last_fish()
        self.set_tab("rod" if (macro is not None and getattr(macro, "rod", None)) or not start_fish else "fish")
        self.entry.focus_set()

    # -- helpers
    def _names(self):
        d = data()
        return list(d["rods"]) if self.tab == "rod" else list(d["fish"])

    def _last_fish(self):
        try:
            return best_match(data()["fish"], self.m.named[-1][0]) if self.m and self.m.named else None
        except Exception:
            return None

    def set_tab(self, key):
        self.tab = key
        for k, b in self.tab_btns.items():
            b.config(bg=PICK if k == key else PANEL, fg="#1d2a1f" if k == key else DIM)
        start = None
        if key == "now":
            self.q.set("")
            self._hide_sugg()
            self.box.pack_forget()
            self.now_bar.pack(fill="x", padx=18, pady=(8, 0), before=self.out)
            return self._now_show()
        self.now_bar.pack_forget()
        if not self.box.winfo_ismapped():
            self.box.pack(fill="x", padx=18, pady=(8, 0), before=self.out)
        if key == "ask":
            self.q.set("")
            self._hide_sugg()
            return self._ask_welcome()
        if key == "rod":
            r = getattr(self.m, "rod", None) if self.m else None
            start = r if r in data()["rods"] else None
        else:
            start = self._last_fish()
        self.q.set("")
        self._hide_sugg()
        if start:
            self.show(start)
        else:
            self._welcome()

    def _welcome(self):
        t = self.out
        t.config(state="normal")
        t.delete("1.0", "end")
        if self.tab == "rod":
            t.insert("end", "Type a rod's name\n", "h1")
            t.insert("end", "You'll get the best enchantments for it, what to use if you don't have the "
                            "rarer relics, and what each enchantment does.", "dim")
        else:
            t.insert("end", "Type a fish's name\n", "h1")
            t.insert("end", "You'll get its favourite bait (and how much luck it gives for that fish), "
                            "where to find it, and its season, weather and time.", "dim")
        t.config(state="disabled")

    def _suggest(self):
        if self.tab == "ask":
            return self._hide_sugg()
        names = find(self._names(), self.q.get())
        self.sugg.delete(0, "end")
        for n in names:
            self.sugg.insert("end", "  " + n)
        if names:
            self.sugg.config(height=min(len(names), 7))
            self.sugg.pack(fill="x", padx=19, after=self.entry.master)
        else:
            self._hide_sugg()

    def _hide_sugg(self):
        self.sugg.pack_forget()

    def _focus_list(self):
        if self.sugg.size():
            self.sugg.focus_set()
            self.sugg.selection_clear(0, "end")
            self.sugg.selection_set(0)

    def _pick_first(self):
        names = find(self._names(), self.q.get())
        if names:
            self.show(names[0])

    def _pick_sel(self):
        sel = self.sugg.curselection()
        if sel:
            self.show(self.sugg.get(sel[0]).strip())

    # -- ask the AI
    def _cfg(self):
        c = getattr(self.m, "cfg", None) or {}
        if not c:
            try:
                c = json.load(open(os.path.join(HERE, "config.json")))
            except Exception:
                c = {}
        return c.get("ollama_model", "gemma3:12b"), c.get("ollama_url", "http://localhost:11434")

    def _now_pick(self, field, value):
        self.now[field] = value
        self._now_show()

    def _now_show(self):
        for (f, o), b in self.now_chips.items():
            on = self.now[f] == o
            b.config(bg=PICK if on else PANEL, fg="#1d2a1f" if on else DIM)
        fish, places = right_now(self.now["time"], self.now["weather"], self.now["season"])
        t = self.out
        t.config(state="normal")
        t.delete("1.0", "end")
        cond = f"{self.now['time'].lower()}, {self.now['weather'].lower()}" + (
            f", {self.now['season'].lower()}" if self.now["season"] != "Any" else "")
        t.insert("end", "Best fish right now\n", "h1")
        t.insert("end", f"Most valuable fish you can catch in these conditions ({cond}). Pick what the "
                        f"game shows at the top of your screen.\n", "dim")
        t.insert("end", "Best places\n", "h2")
        for where, n, top in places[:5]:
            t.insert("end", f"   {where}", "ename")
            t.insert("end", f"   {n} fish, up to C${top:,.0f} each\n", "dim")
        t.insert("end", "Top fish\n", "h2")
        for name, v in fish[:14]:
            t.insert("end", "   " + name, "r_" + v.get("rarity", "") if v.get("rarity") in RARITY_COL else "ename")
            bait = [b for b in v.get("bait", []) if b]
            where = "anywhere" if v.get("where") == "Regionless" else v.get("where", "")
            t.insert("end", f"   {where}" + (f" · {bait[0]} bait" if bait else "") +
                     f" · C${v.get('value') or 0:,.0f}\n", "dim")
        if not fish:
            t.insert("end", "   Nothing in the wiki matches all of these – try Any season.\n", "dim")
        t.insert("end", "\nValues are the wiki's base price; bigger fish sell for more. Event and extinct "
                        "fish are left out.", "tip")
        t.config(state="disabled")

    def _ask_welcome(self):
        t = self.out
        t.config(state="normal")
        t.delete("1.0", "end")
        t.insert("end", "Ask anything\n", "h1")
        t.insert("end", "Describe your situation and press Return. For example:\n", "dim")
        for ex in ("I have the Ruinous Oath and want money fast",
                   "What bait for Megalodon?",
                   "Should I put Hasty or Mystical on Blade of Glorp?",
                   "I'm at Terrapin Island in autumn, what's best for xp?",
                   "What does the Megalodon do during the reel?",
                   "Which fish shrinks my bar?",
                   "How do I get the Tryhard Rod? (any quest, step by step)"):
            t.insert("end", "   " + ex + "\n", "alt")
        t.insert("end", "\nIt runs on this Mac (free, private) and answers from the Fisch wiki's facts, "
                        "including every fish page (abilities, how to get it, trivia) and every quest, so it says so when it doesn't know. Name the rod, fish or place for the best answer.",
                 "tip")
        t.config(state="disabled")

    def _ask(self):
        q = self.q.get().strip()
        if not q or getattr(self, "_asking", False):
            return
        import threading
        import guide_ai
        model, url = self._cfg()
        ok, why = guide_ai.ollama_ready(url, model)
        t = self.out
        t.config(state="normal")
        t.delete("1.0", "end")
        t.insert("end", q + "\n", "h1")
        if not ok:
            t.insert("end", "The AI can't answer right now: " + why + ".\n", "alt")
            t.config(state="disabled")
            return
        t.insert("end", "thinking…\n", "dim")
        t.config(state="disabled")
        self._asking, self._first = True, True
        rod = getattr(self.m, "rod", None) if self.m else None
        last = self._last_fish()

        def add(piece):
            def ui():
                t.config(state="normal")
                if self._first:
                    t.delete("2.0", "end")
                    t.insert("end", "\n")
                    self._first = False
                t.insert("end", piece)
                t.config(state="disabled")
                t.see("end")
            self.win.after(0, ui)

        def work():
            try:
                guide_ai.ask(q, model=model, url=url, rod=rod, last_fish=last, on_text=add)
            except Exception as ex:
                add(f"\n(The AI stopped: {ex})")
            finally:
                self._asking = False
                try:
                    lines = guide_ai.quick_facts(q, rod)
                except Exception:
                    lines = []
                if lines:
                    def wiki():
                        t.config(state="normal")
                        t.insert("end", "\n\nFrom the wiki\n", "h2")
                        for ln in lines:
                            t.insert("end", "   " + ln + "\n", "tip")
                        t.config(state="disabled")
                        t.see("end")
                    self.win.after(0, wiki)
        threading.Thread(target=work, daemon=True).start()

    # -- results
    def show(self, name):
        self._hide_sugg()
        t = self.out
        t.config(state="normal")
        t.delete("1.0", "end")
        t.insert("end", name + "\n", "h1")
        items = rod_advice(name) if self.tab == "rod" else fish_advice(name)
        for it in items:
            kind = it[0]
            if kind == "stats":
                t.insert("end", it[1] + "\n", "stats")
            elif kind == "text":
                t.insert("end", it[1] + "\n")
            elif kind == "dim":
                t.insert("end", it[1] + "\n", "dim")
            elif kind == "h2":
                t.insert("end", it[1] + "\n", "h2")
            elif kind == "build":
                _, label, combo, why, alt = it
                t.insert("end", label.upper() + "\n", "kind")
                t.insert("end", combo + "\n", "combo")
                if why:
                    t.insert("end", why[0].upper() + why[1:] + "\n", "why")
                if alt:
                    t.insert("end", "No relic for it? " + alt + "\n", "alt")
            elif kind == "ench":
                _, name_, relic, eff, tip = it
                t.insert("end", name_, "ename")
                t.insert("end", ("   " + relic if relic else "") + "\n", "relic")
                t.insert("end", eff + "\n", "eff")
                if tip:
                    t.insert("end", tip + "\n", "tip")
            elif kind == "fishline":
                _, rarity, where = it
                t.insert("end", rarity, "r_" + rarity if rarity in RARITY_COL else "dim")
                t.insert("end", ("   " + where if where else "") + "\n")
            elif kind == "bait":
                _, b, info, preferred = it
                t.insert("end", b, "bait")
                if info.get("rarity") in ("Special", "Limited"):
                    t.insert("end", "   hard to get (special / event bait)", "relic")
                t.insert("end", "\n")
                parts = []
                if preferred and info.get("pref_luck"):
                    parts.append(f"+{info['pref_luck']:g}% luck for this fish")
                if info.get("univ_luck"):
                    parts.append(f"+{info['univ_luck']:g}% luck for every fish")
                if info.get("lure"):
                    parts.append(f"{info['lure']:+g}% lure speed")
                if info.get("resilience"):
                    parts.append(f"{info['resilience']:+g}% resilience")
                if parts:
                    t.insert("end", "   ·   ".join(parts) + "\n", "baitstat")
                if info.get("ability"):
                    t.insert("end", info["ability"] + "\n", "tip")
                if info.get("from"):
                    t.insert("end", "Get it from: " + info["from"] + "\n", "tip")
        t.config(state="disabled")
        t.yview_moveto(0)


if __name__ == "__main__":
    g = GuideWindow()
    if len(sys.argv) > 2 and sys.argv[1] in ("rod", "fish"):
        g.set_tab(sys.argv[1])
        g.show(sys.argv[2])
    g.win.mainloop()
