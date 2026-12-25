"""Ask the Fisch Guide: describe your situation in plain words, get the best thing to do.

Free and private: runs on this Mac with Ollama (the same local AI the macro's helper uses).
It doesn't answer from memory: it first looks up every rod, fish, bait, enchantment and place
the question mentions (plus your equipped rod) in guide_data.json (from the Fisch wiki) and
gives the AI only those facts, told to answer from them and to say when it doesn't know.

    python guide_ai.py "I have the Ruinous Oath and want money at night"
"""
import json
import re
import urllib.request

import guide_ui

RARITY_ORDER = ["Common", "Uncommon", "Unusual", "Rare", "Legendary", "Mythical", "Exotic", "Secret",
                "Divine Secret", "Apex", "Limited", "Special", "Extinct", "Relic", "Gemstone"]

SYSTEM = """You are a helper for the Roblox fishing game Fisch.
Answer ONLY from the FACTS given. Never invent rods, enchantments, baits, fish, places or numbers.
Format: the FIRST line is your pick: name the exact rod, enchantment, bait, fish or place to use
(for example "Use Shark Head." or "Fish for King Oyster at Terrapin Island."). Never start with
"check the wiki" or "look up". Then 2-5 short bullet points with the reasons, using the exact names
and numbers from the facts. Plain words, no tables.
If a bait or item is marked HARD TO GET, say so, and also give the best easier option from the facts.
Only call a stat low or high if the facts say so (each rod stat says how it compares with other rods).
If asked to choose between options for a rod, answer the choice, then also mention the rod's [Best]
enchant build from the facts if it is different.
For quest questions, explain every step in order in detail: who gives it, where they are (with the
coordinates if given), what to catch or bring, which rod, bait, weather or time is needed, and the tips.
Use numbered steps for quests instead of bullet points, as many as the quest needs. For quests the
first line is a one-line summary (e.g. "Get it from RoRed's 3-part quest at Roslit Bay."), not a pick.
For money or XP questions, name the specific fish to catch and where they are.
Recommended enchantments come from the wiki community; mention when something needs a rare relic.
If the question asks for everything or all about something, use up to 10 bullet points and cover the
WIKI notes too (abilities during the reel, how to get it, trivia).
Only if the facts truly don't cover the question, say so in one sentence at the end."""

STAT_WORDS = {
    "money": ["money", "cash", "c$", "coins", "rich", "sell", "profit", "value", "expensive"],
    "xp": ["xp", "level", "levels", "exp", "experience"],
    "luck": ["luck", "lucky", "rare", "rarer", "secret", "mythical", "exotic"],
    "lure": ["lure", "bite", "bites", "fast", "faster", "speed", "quick"],
    "mutation": ["mutation", "mutations", "mutated", "shiny", "sparkling"],
    "weight": ["weight", "heavy", "big", "bigger", "size", "huge"],
    "control": ["control", "hard", "difficult", "escape", "escapes", "lose", "losing"],
}


def _mentions(text, names, limit=8):
    """Names that appear in the text (longest first, whole words, any case)."""
    low = " " + re.sub(r"[^a-z0-9' ]+", " ", text.lower()) + " "
    found = []
    for n in sorted(names, key=len, reverse=True):
        k = re.sub(r"[^a-z0-9' ]+", " ", n.lower()).strip()
        if len(k) < 3:
            continue
        if f" {k} " in low:
            found.append(n)
            low = low.replace(f" {k} ", " ")         # don't also match a shorter name inside it
            if len(found) >= limit:
                break
    return found


def _wants(text):
    low = text.lower()
    return {k for k, ws in STAT_WORDS.items() if any(re.search(r"\b" + re.escape(w) + r"\b", low) for w in ws)}


_RANK_CACHE = {}


def _stat_rank(d, k, v):
    """Says how a rod's stat compares with every rod in the game, so the AI doesn't guess."""
    if k not in _RANK_CACHE:
        _RANK_CACHE[k] = sorted(float(x[k]) for x in d["rodstats"].values()
                                if isinstance(x.get(k), (int, float)))
    vals = _RANK_CACHE[k]
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "?"
    if not vals:
        return "?"
    below = sum(1 for x in vals if x < v) / len(vals)
    if below >= 0.9:
        return "very high for a rod"
    if below >= 0.65:
        return "high for a rod"
    if below >= 0.35:
        return "average for a rod"
    if below >= 0.1:
        return "low for a rod"
    return "very low for a rod"


def _rod_fact(d, rod, builds=True):
    st = d["rodstats"].get(rod, {})
    bits = []
    for k, label in (("lure", "lure"), ("luck", "luck"), ("control", "control"), ("resilience", "resilience"),
                     ("level", "level needed"), ("price", "price C$"), ("source", "from")):
        v = st.get(k)
        if v not in (None, ""):
            txt = f"{label} {v:g}" if isinstance(v, float) else f"{label} {v}"
            if k in ("lure", "luck", "control", "resilience"):
                txt += f" ({_stat_rank(d, k, v)})"
            bits.append(txt)
    line = f"ROD {rod}: " + ", ".join(bits)
    ab = (st.get("ability") or "").replace("&times;", "x")
    if ab:
        line += f". Ability (short): {ab[:220]}"
    for b in (d["rods"].get(rod, {}).get("builds", []) if builds else []):
        line += f"\n  enchant build [{b['kind']}]: {' + '.join(b['enchants'])}"
        if b.get("why"):
            line += f" - {b['why']}"
        if b.get("alt"):
            line += f" (alternative: {b['alt']})"
    return line


def _fish_fact(d, fish):
    f = d["fish"][fish]
    bits = [f.get("rarity", "")]
    for k in ("where", "season", "weather", "time", "event"):
        if f.get(k):
            bits.append(f"{k}: {f[k].replace(chr(10), ', ')}")
    if f.get("bait"):
        bits.append("preferred bait: " + ", ".join(f["bait"]))
    if f.get("value"):
        bits.append(f"base value C${f['value']:g}")
    if f.get("xp"):
        bits.append(f"xp {f['xp']:g}")
    if f.get("progress"):
        bits.append(f"reel progress speed {f['progress']}")
    return f"FISH {fish}: " + "; ".join(b for b in bits if b)


def _fish_full(d, fish, quips=False, cap=2200):
    """Everything the wiki has on one fish (for fish the question names)."""
    f = d["fish"][fish]
    line = _fish_fact(d, fish)
    extra = []
    if f.get("not_a_fish"):
        extra.append("not a fish (an item or other catch)")
    for k, label in (("difficulty", "difficulty"), ("resilience", "resilience"), ("behavior", "moves"),
                     ("true_progress", "true progress speed"), ("base_chance", "base catch chance %"),
                     ("luck_effect", "luck"), ("set_chance", "set chance"), ("passive_block", "passive-blocked level"),
                     ("source", "caught with"), ("weight", "base weight kg"), ("weight_range", "weight range kg"),
                     ("recommended_rod", "wiki's recommended rod"), ("tier", "tier"), ("type", "type")):
        v = f.get(k)
        if v not in (None, "", []):
            extra.append(f"{label}: {v:g}" if isinstance(v, float) else f"{label}: {v}")
    if f.get("progress_locked"):
        extra.append("progress speed is locked (most boosts don't change it)")
    for k, label in (("spots", "spots"), ("crab_cages", "crab cages"), ("admin_events", "admin events"),
                     ("radar", "radar")):
        if f.get(k):
            extra.append(f"{label}: " + "; ".join(f[k]))
    if f.get("removed"):
        extra.append("removed from the game")
    if extra:
        line += "; " + "; ".join(extra)
    for head, body in (f.get("wiki") or {}).items():
        if head == "Catch Quips" and not quips:
            continue
        line += f"\n  WIKI {head}: " + body.replace("\n", " ")
    return line[:cap]


_STOP = set("""a an and are as at be best but by can could do does for from get got have how i if in into is it its
just like make me my of on or so some than that the their them then there these they this to up use using was
what when where which who why will with would you your fish fishes catch catching caught rod rods bait
want need fast good most tell everything about give gives any all one find whats does should
night day spring summer autumn fall winter rain foggy fog windy clear aurora""".split())
_INDEX = {}


def _toks(text):
    """Words, with a light stem so "stuns", "stunned" and "stun" match."""
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        for suf in ("ing", "ed", "es", "s"):
            if len(w) > 4 and w.endswith(suf):
                w = w[:-len(suf)]
                break
        out.append(w)
    return out


def _search_fish(d, question, n=4, skip=()):
    """Fish whose wiki pages match the question's words (for questions that describe, not name, a fish)."""
    import math
    if not _INDEX:
        _INDEX["__txt__"] = {}
        for name, f in d["fish"].items():
            txt = " ".join([name, f.get("behavior", ""), " ".join(f.get("spots", [])),
                            " ".join(f.get("admin_events", []))] + list((f.get("wiki") or {}).values())).lower()
            tk = _toks(txt)
            _INDEX[name] = set(tk)
            _INDEX["__txt__"][name] = " ".join(tk)
        df = {}
        for k, ws in _INDEX.items():
            if k.startswith("__"):
                continue
            for w in ws:
                df[w] = df.get(w, 0) + 1
        _INDEX["__df__"] = df
    df = _INDEX["__df__"]
    skipw = set(_toks(" ".join(skip)))
    for ws in STAT_WORDS.values():
        skipw.update(_toks(" ".join(ws)))
    stop = set(_toks(" ".join(_STOP)))
    toks = _toks(question)
    words = [w for w in toks if len(w) > 2 and w not in stop and w not in skipw]
    content = [w for w in toks if len(w) > 2 and w not in stop]   # place words count in phrases
    if not words:
        return []
    phrases = set()                          # runs of 2-5 words, e.g. "terror of the depths"
    for k in range(5, 1, -1):
        for i in range(len(toks) - k + 1):
            run = toks[i:i + k]
            if sum(1 for w in run if w in content) >= 2 and any(w in words for w in run):
                phrases.add(" ".join(run))
    total = len(d["fish"])
    scores = []
    _INDEX["__strong__"] = set()
    txts = _INDEX["__txt__"]
    for name, ws in _INDEX.items():
        if name.startswith("__"):
            continue
        sc = sum(math.log(total / df[w]) for w in set(words) if w in ws and w in df)
        if sc > 0 and phrases:
            t = " " + txts[name] + " "
            hit = [ph for ph in phrases if " " + ph + " " in t]
            sc += sum(4.0 * len(ph.split()) for ph in hit)
            if any(len(ph.split()) >= 3 and any(w in skipw for w in ph.split()) for ph in hit):
                _INDEX.setdefault("__strong__", set()).add(name)
        if sc > 0:
            scores.append((sc, name))
    scores.sort(reverse=True)
    if not scores:
        return []
    best = scores[0][0]
    return [nm for sc, nm in scores[:n] if sc >= max(4.0, best * 0.6)]


_QUEST_WORDS = ("quest", "quests", "questline", "task", "tasks", "npc", "unlock", "obtain", "get", "complete",
                "finish", "how do i", "how to", "steps", "step")


def _quest_base(name):
    return re.sub(r"\s*\[(?:part|step|stage)[^\]]*\]|\s*\((?:part|step)[^)]*\)|\s*\([^)]*\)$", "", name,
                  flags=re.I).strip()


def _quest_fact(d, key):
    q = d["quests"][key]
    line = f"QUEST {key} (from {q['npc']}" + (f" at {q['where']}" if q.get("where") else "") + \
           (f" {q['gps']}" if q.get("gps") else "") + "):"
    for i, st in enumerate(q.get("steps", []), 1):
        line += f"\n  step {i}: {st}"
    for t in q.get("tips", []):
        line += f"\n  tip: {t}"
    return line


def _plan_facts(rod, cap=2500):
    """The Guide's linked 'how to get it' plan as facts: each fish needed (bestiary or quest)
    with where / when / bait, and the word-match guesses for riddle tasks."""
    try:
        import guide_ui
        items = guide_ui.rod_obtain_plan(rod)
    except Exception:
        return []
    lines, task, size = [], None, 0
    for it in items:
        if it[0] == "kind":
            ln = f"{rod} – {it[1]}:"
        elif it[0] == "task":
            task = it[1]
            continue
        elif it[0] == "guess" and task:
            ln = f"RIDDLE '{task}': wiki doesn't say; word-match guess (unsure): {it[1][7:]}"
        elif it[0] == "fishreq":
            _, fn, rarity, where, when, bait = it
            ln = f"FISH {fn} ({rarity}): {where}; {when or 'any time'}; bait {bait or 'any'}"
        else:
            continue
        size += len(ln)
        if size > cap:
            break
        lines.append(ln)
    return lines


def _quest_facts(d, question, rods, low_q):
    """The quests a question is about: by quest name, by NPC, or by the rod they unlock."""
    qs = d.get("quests") or {}
    if not qs:
        return []
    asks = any(w in low_q for w in _QUEST_WORDS)
    bases = {}
    for k in qs:
        bases.setdefault(_quest_base(k), []).append(k)
    hit_bases = [b for b in _mentions(question, [b for b in bases if len(b) >= 6], 3)]
    npcs = sorted({q["npc"] for q in qs.values()})
    hit_npcs = _mentions(question, [n for n in npcs if len(n) >= 6 or asks], 3) if asks or True else []
    hit_npcs = [n for n in hit_npcs if len(n) >= 6 or asks]
    out, keys = [], []
    for r in rods:                                   # "how do I get <rod>": its page, and its quest NPC
        ob = d["rods"].get(r, {}).get("obtain")
        if ob and asks:
            out.append(f"HOW TO GET {r}: " + ob.replace("\n", " "))
            out += _plan_facts(r)
            for n in _mentions(ob, npcs, 2):
                if n not in hit_npcs:
                    hit_npcs.append(n)
            for b in _mentions(ob, list(bases), 2):
                if b not in hit_bases:
                    hit_bases.append(b)
    for b in hit_bases:
        keys += [k for k in bases[b] if k not in keys]
    for n in hit_npcs:
        keys += [k for k, q in qs.items() if q["npc"] == n and k not in keys]
    if not keys and "quest" in low_q:                # no name: search the quests' text
        qw = set(_toks(question)) - set(_toks(" ".join(_STOP))) - {"quest", "questline"}
        scored = []
        for k, q in qs.items():
            txt = set(_toks(" ".join([k, q["npc"], q.get("where", "")] + q.get("steps", []) + q.get("tips", []))))
            sc = len(qw & txt)
            if sc:
                scored.append((sc, k))
        scored.sort(key=lambda x: -x[0])
        if scored and scored[0][0] >= min(2, len(qw)):
            keys = [k for sc, k in scored[:6] if sc >= scored[0][0] - 1]
    seen_npc = set()
    for k in keys[:10]:
        q = qs[k]
        if q["npc"] not in seen_npc:
            seen_npc.add(q["npc"])
            about = q.get("npc_about", "")
            if about or q.get("notes"):
                out.append(f"NPC {q['npc']}: " + about.replace("\n", " ") +
                           (" NOTES: " + q["notes"].replace("\n", " ") if q.get("notes") else ""))
        out.append(_quest_fact(d, k))
    return out


def _bait_fact(d, b):
    x = d["baits"][b]
    bits = [x.get("rarity", "")]
    if x.get("rarity") in ("Special", "Limited"):
        bits.append("HARD TO GET (special / event bait)")
    for k, label in (("pref_luck", "luck for fish that prefer it %"), ("univ_luck", "luck for all fish %"),
                     ("lure", "lure speed %"), ("resilience", "resilience %")):
        if x.get(k):
            bits.append(f"{label} {x[k]:+g}")
    if x.get("ability"):
        bits.append("ability: " + x["ability"][:150])
    if x.get("from"):
        bits.append("get from: " + x["from"][:120])
    return f"BAIT {b}: " + "; ".join(bits)


def _ench_fact(d, e):
    x = d["enchants"][e]
    return (f"ENCHANT {e} ({guide_ui.RELIC.get(x['type'], x['type'])}): "
            + x["effect"].replace("• ", "").replace("\n", ", ") + (f". Tip: {x['tip']}" if x.get("tip") else ""))


def facts_for(question, rod=None, last_fish=None, max_chars=12000):
    d = guide_ui.data()
    out = []
    named_rods = _mentions(question, d["rods"], 4)
    rods = list(named_rods)
    if rod and rod in d["rods"] and not rods:
        rods.insert(0, rod)                      # their equipped rod, when no other is named
    low_q = question.lower()
    when = {w for w in ("night", "day", "spring", "summer", "autumn", "fall", "winter", "rain", "foggy",
                        "fog", "windy", "clear", "aurora") if re.search(r"\b" + w + r"\b", low_q)}
    when = {"autumn" if w == "fall" else "foggy" if w == "fog" else w for w in when}
    fish = _mentions(question, d["fish"], 6)
    baits = _mentions(question, d["baits"], 4)
    enchs = _mentions(question, d["enchants"], 6)
    places = sorted({f["where"] for f in d["fish"].values() if f.get("where")}, key=len, reverse=True)
    where = _mentions(question, places, 2)
    wants = _wants(question)
    if rod:
        out.append(f"PLAYER'S EQUIPPED ROD: {rod}")
    for r in rods:
        out.append(_rod_fact(d, r, r in named_rods or "enchant" in low_q))
        if r not in named_rods and "enchant" not in low_q:
            continue                             # equipped rod: its builds only when asked
        for b in d["rods"].get(r, {}).get("builds", []):
            for e in b["enchants"]:
                if e in d["enchants"] and e not in enchs:
                    enchs.append(e)
    quips = any(w in low_q for w in ("quip", "say", "says", "shout"))
    found = []
    if not fish:
        found = _search_fish(d, question, skip=list(named_rods) + list(baits) + list(enchs) + list(where)
                             + ([rod] if rod else []))
        if where:                                    # a place was named: only fish from there
            at = lambda n: any(p.lower() in (d["fish"][n].get("where", "") + " " +
                                             " ".join(d["fish"][n].get("spots", []))).lower() for p in where)
            found = [n for n in found if at(n) or n in _INDEX.get("__strong__", ())]
    for f in fish:
        out.append(_fish_full(d, f, quips, cap=3500 if len(fish) == 1 else 1800))
        for b in d["fish"][f].get("bait", []):
            if b in d["baits"] and b not in baits:
                baits.append(b)
    out += _quest_facts(d, question, named_rods, low_q)
    if found:
        out.append("FISH WHOSE WIKI PAGES MATCH THE QUESTION (matching wiki text first):")
        qw = set(_toks(question)) - set(_toks(" ".join(_STOP)))
        for f in found:
            pieces = []
            for head, body in (d["fish"][f].get("wiki") or {}).items():
                for ln in re.split(r"\n|(?<=[.!?])\s+", body):
                    hits = len(qw & set(_toks(ln)))
                    if hits:
                        pieces.append((hits, f"[{head}] {ln.strip(' -')}"))
            pieces.sort(key=lambda x: -x[0])
            match = " | ".join(p for _, p in pieces[:3])
            out.append(f"  {f} (wiki text): {match}" if match else f"  {f}:")
            out.append("  " + _fish_full(d, f, quips, cap=1500))
    for p in where:                                  # fish of a place the question names
        here = [n for n, f in d["fish"].items() if f.get("where") == p and n not in fish]
        key = (lambda n: -(d["fish"][n].get("value") or 0)) if "money" in wants else \
              (lambda n: -(d["fish"][n].get("xp") or 0)) if "xp" in wants else \
              (lambda n: -RARITY_ORDER.index(d["fish"][n]["rarity"]) if d["fish"][n]["rarity"] in RARITY_ORDER else 0)
        here.sort(key=key)
        if when:                                     # season / time / weather the question names
            def fits(n):
                f = d["fish"][n]
                tags = " ".join((f.get("season", ""), f.get("time", ""), f.get("weather", ""))).lower()
                return all(w in tags or not tags.strip() for w in when)
            here = [n for n in here if fits(n)]
        out.append(f"PLACE {p}: {len(here) + len([f for f in fish if d['fish'][f].get('where') == p])} fish. Top ones:")
        for n in here[:8]:
            out.append("  " + _fish_fact(d, n))
    for b in baits:
        out.append(_bait_fact(d, b))
    if ("luck" in wants or "bait" in question.lower()) and not fish:
        top = sorted((b for b in d["baits"] if d["baits"][b].get("univ_luck")), key=lambda b: -d["baits"][b]["univ_luck"])
        out.append("BAITS WITH THE MOST LUCK FOR ALL FISH:")
        out += ["  " + _bait_fact(d, b) for b in top[:5] if b not in baits]
    for e in enchs:
        out.append(_ench_fact(d, e))
    if "money" in wants and not fish and not where:
        top = sorted((n for n, f in d["fish"].items() if f.get("value") and not f.get("event")),
                     key=lambda n: -d["fish"][n]["value"])
        out.append("MOST VALUABLE FISH (base value; rarer ones are much harder to catch):")
        out += ["  " + _fish_fact(d, n) for n in top[:8]]
    if not named_rods and not fish and ("rod" in low_q or "best" in low_q) and wants:
        stat = next((s for s in ("luck", "lure", "control", "weight") if s in wants), None)
        if stat in ("luck", "lure", "control"):
            top = sorted((r for r, v in d["rodstats"].items() if isinstance(v.get(stat), (int, float))),
                         key=lambda r: -d["rodstats"][r][stat])
            out.append(f"RODS WITH THE MOST {stat.upper()}:")
            out += ["  " + _rod_fact(d, r).split("\n")[0] for r in top[:6]]
    if last_fish and last_fish in d["fish"] and last_fish not in fish:
        out.append("LAST FISH THE PLAYER CAUGHT: " + _fish_fact(d, last_fish))
    text = "\n".join(out)
    return text[:max_chars], (rods, fish + found, baits, enchs, where)


def quick_facts(question, rod=None):
    """Short wiki lines shown under the AI's answer, so the real facts are always on screen."""
    d = guide_ui.data()
    low_q = question.lower()
    named = _mentions(question, d["rods"], 3)
    rods = named or ([rod] if rod in d["rods"] and ("enchant" in low_q or "build" in low_q) else [])
    lines = []
    for r in rods:
        best = next((b for b in d["rods"].get(r, {}).get("builds", [])), None)
        if best:
            ln = f"{r}, wiki's {best['kind'].lower()} build: {' + '.join(best['enchants'])}"
            if best.get("alt"):
                ln += f" ({best['alt'].rstrip('.')})"
            lines.append(ln)
    for f in _mentions(question, d["fish"], 3):
        x = d["fish"][f]
        bs = [b + (" (hard to get)" if d["baits"].get(b, {}).get("rarity") in ("Special", "Limited") else "")
              for b in x.get("bait", [])]
        ln = f"{f}: {x.get('rarity', '?')}" + (f", at {x['where']}" if x.get("where") else "")
        for k in ("season", "weather", "time"):
            if x.get(k):
                ln += f", {x[k].replace(';', '/')}"
        ln += f", bait: {', '.join(bs)}" if bs else ", no preferred bait (use a luck bait)"
        lines.append(ln)
    for blk in _quest_facts(d, question, named, low_q):  # quests: every step, word for word
        if blk.startswith("NPC "):
            continue
        for i, ln in enumerate(blk.split("\n")):
            ln = ln.strip()
            if blk.startswith("HOW TO GET"):
                ln = ln[:400]
            lines.append(ln if i == 0 else "   " + ln)
        if len(lines) > 40:
            break
    return lines


_WHERE_Q = re.compile(r"\bwhere\b.*\b(catch|find|get|fish)\b|\bhow (do|can) i (catch|get|find)\b", re.I)


def _where_line(question):
    """'Where can I catch X?' about ONE fish: the first line comes straight from the wiki data
    (place + preferred bait), so a small model can't pick a wrong bait or the rod as bait."""
    if not _WHERE_Q.search(question):
        return None
    d = guide_ui.data()
    fish = _mentions(question, d["fish"], 2)
    if len(fish) != 1:
        return None
    v = d["fish"][fish[0]]
    if not v.get("where"):
        return None
    bait = [b for b in v.get("bait", []) if b]
    about = (v.get("wiki") or {}).get("About", "").lower()
    with_bait = f" with {bait[0]} bait." if bait else "."
    if v.get("rarity") == "Extinct" or "no longer be caught" in about or "unobtainable" in about:
        return f"{fish[0]} can no longer be caught ({v.get('rarity') or 'unobtainable'}); it was found at {v['where']}" + with_bait
    if v.get("rarity") == "Limited":
        return f"{fish[0]} is an event-only (Limited) fish, found at {v['where']}" + with_bait
    return f"Fish for {fish[0]} at {v['where']}" + (f", with {bait[0]} bait." if bait else ".")


_GET_Q = re.compile(r"\b(how|where)\b.*\b(get|obtain|buy|unlock|craft|find|purchase)\b", re.I)
_BAIT_Q = re.compile(r"\bbait\b", re.I)


def _rod_line(question):
    """'How do I get the X?' about ONE rod: the wiki's own journal hint, plus the price."""
    if not _GET_Q.search(question):
        return None
    d = guide_ui.data()
    if _mentions(question, d["fish"], 2):
        return None
    rods = _mentions(question, d["rods"], 2)
    if len(rods) != 1:
        return None
    text = re.sub(r"\s+", " ", d["rods"][rods[0]].get("obtain", "")).strip()
    hint = re.match(r"Journal Hint:\s*(.+?\.)(\s|$)", text)
    if not hint:
        return None
    line = hint.group(1).strip()
    price = re.search(r"(C\$\s?[\d,]{3,}|[\d,]+ S\$)", text)
    if price and price.group(1).replace(" ", "") not in line.replace(" ", ""):
        p = price.group(1).replace(" ", "")
        num = re.sub(r"[^\d]", "", p)
        p = f"C${int(num):,}" if p.startswith("C$") and num else p
        line = line[:-1] + f" ({p})."
    return f"{rods[0]}: {line}"


def _bait_line(question):
    """'What bait for X?' about ONE fish: its preferred bait from the wiki."""
    if not _BAIT_Q.search(question):
        return None
    d = guide_ui.data()
    fish = _mentions(question, d["fish"], 2)
    if len(fish) != 1:
        return None
    v = d["fish"][fish[0]]
    bait = [b for b in v.get("bait", []) if b]
    if not bait:
        return f"{fish[0]} has no preferred bait – any bait works" + (f" (found at {v['where']})." if v.get("where") else ".")
    line = f"Use {bait[0]} bait for {fish[0]}" + (f" (found at {v['where']})." if v.get("where") else ".")
    about = (v.get("wiki") or {}).get("About", "").lower()
    if v.get("rarity") == "Extinct" or "no longer be caught" in about or "unobtainable" in about:
        line += " It can no longer be caught, though."
    elif v.get("rarity") == "Limited":
        line += " It's event-only (Limited)."
    return line


def first_line(question):
    """The answer's first line straight from the wiki, when the question is a simple fact."""
    for f in (_bait_line, _where_line, _rod_line):
        try:
            line = f(question)
        except Exception:
            line = None
        if line:
            return line
    return None


def ask(question, model="gemma3:12b", url="http://localhost:11434", rod=None, last_fish=None,
        on_text=None, timeout=240):
    """Streams the answer: on_text(piece) for every bit. Returns the whole answer."""
    facts, _ = facts_for(question, rod, last_fish)
    if not facts.strip():
        facts = "(nothing in the wiki data matched this question)"
    first = first_line(question)
    if first:
        if on_text:
            on_text(first + "\n")
        rest = ask_body(question, facts, model, url, on_text, timeout,
                        extra=f"\n\nThe first line is already written: \"{first}\". Write ONLY the "
                              "2-5 bullet points with the reasons (no first line).")
        return first + "\n" + rest
    return ask_body(question, facts, model, url, on_text, timeout)


def ask_body(question, facts, model, url, on_text, timeout, extra=""):
    body = json.dumps({
        "model": model, "stream": True, "think": False, "keep_alive": "2m",
        "options": {"temperature": 0.2, "num_ctx": 8192},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": f"FACTS:\n{facts}\n\nQUESTION: {question}{extra}"}],
    }).encode()
    req = urllib.request.Request(url.rstrip("/") + "/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    whole = ""
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for line in r:
            if not line.strip():
                continue
            msg = json.loads(line)
            piece = msg.get("message", {}).get("content", "")
            if piece:
                whole += piece
                if on_text:
                    on_text(piece)
            if msg.get("done"):
                break
    return whole


def ollama_ready(url="http://localhost:11434", model="gemma3:12b"):
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/tags", timeout=2) as r:
            names = [m["name"] for m in json.load(r)["models"]]
        return (model in names, "ready" if model in names else f"the AI model isn't installed (ollama pull {model})")
    except Exception:
        return False, "Ollama isn't running (it's the free local AI - install it from ollama.com)"


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "I have the Ruinous Oath and want to make money fast"
    f, hits = facts_for(q, "Ruinous Oath")
    print("FACTS:", len(f), "chars; matched", hits)
    print(ask(q, rod="Ruinous Oath", on_text=lambda p: (sys.stdout.write(p), sys.stdout.flush())) and "")
