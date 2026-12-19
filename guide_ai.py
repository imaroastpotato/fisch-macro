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
For money or XP questions, name the specific fish to catch and where they are.
Recommended enchantments come from the wiki community; mention when something needs a rare relic.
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


def facts_for(question, rod=None, last_fish=None, max_chars=7000):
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
    for f in fish:
        out.append(_fish_fact(d, f))
        for b in d["fish"][f].get("bait", []):
            if b in d["baits"] and b not in baits:
                baits.append(b)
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
    return text[:max_chars], (rods, fish, baits, enchs, where)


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
    return lines


def ask(question, model="gemma3:12b", url="http://localhost:11434", rod=None, last_fish=None,
        on_text=None, timeout=240):
    """Streams the answer: on_text(piece) for every bit. Returns the whole answer."""
    facts, _ = facts_for(question, rod, last_fish)
    if not facts.strip():
        facts = "(nothing in the wiki data matched this question)"
    body = json.dumps({
        "model": model, "stream": True, "think": False, "keep_alive": "2m",
        "options": {"temperature": 0.2, "num_ctx": 8192},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": f"FACTS:\n{facts}\n\nQUESTION: {question}"}],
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
