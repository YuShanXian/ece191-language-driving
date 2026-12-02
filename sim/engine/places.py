"""v50: named places next to mapped lanes.

The nuPlan map has lanes but no names. places-las-vegas.json (tools/build_places.py) joins OpenStreetMap's named
places to the lane map once, offline; every place in it has one or more arrival points on mapped lanes. This module answers:

  match(text)                  which place(s) a phrase names:
                                 a name            "the Luxor", "Paris Hotel", "ceasars palace", "veer towers"
                                 a kind near here  "this hotel", "the parking garage"
                                 the arrival side  "the front entrance", "the drop off zone"  (of the building the car is at)
  role(action, clause, text)   what the phrase does in its step: the destination, the place a turn leads into,
                               a landmark the car passes, or where the car is coming from
  locate(scene, state, ref)    the one place meant (the nearest when several fit) and its arrival lane positions
  abeam(scene, state, place)   how far ahead the current road passes it

Nothing here moves the car; planning with places is in destinations.py.
"""
import collections, difflib, json, math, re, unicodedata
from functools import lru_cache
from pathlib import Path
import numpy as np
from .runtime_paths import scene_metadata

FILE = Path(__file__).with_name("places-las-vegas.json")
NEAR_M = 300.      # "this hotel", "the entrance": only a place this close to the car
ABEAM_M = 150.     # a landmark is "passed" only if the road ahead runs this close to it
GENERIC = frozenset("the a an of and at in on by las vegas lv hotel hotels casino casinos resort resorts spa inn suites".split())
LEAD = frozenset(("to into in at by near toward towards inside outside front of next across from behind around past passing pass passed "
                  "after before when once you we until reach reaching get getting the this that a an my our your up on over there here "
                  "as soon just right approaching approach nearest closest nearby center centre middle u ur").split())
# Words that may follow a name ("the Luxor entrance"); alone, the ARRIVAL ones mean the arrival side of wherever the car is.
ARRIVAL = ("front entrance", "main entrance", "entrance", "enterence", "enterance", "entrence", "entry", "entryway", "front doors", "front door",
           "main doors", "main door", "doors", "door", "front", "lobby", "valet", "drop off zones", "drop off zone", "drop off area",
           "drop off point", "drop off lane", "drop off", "dropoff zone", "dropoff", "pick up zone", "pick up area", "pick up", "pickup")
TAIL = tuple(sorted(ARRIVAL + ("driveway", "drive way", "roundabout", "loop", "curb", "building", "property"), key=lambda t: -len(t.split())))
BIG = ("hotel", "casino", "mall", "venue", "museum", "medical")
CATEGORY = {"hotel": ("hotel", "casino"), "resort": ("hotel", "casino"), "motel": ("hotel",), "casino": ("casino", "hotel"),
            "mall": ("mall",), "shopping center": ("mall",), "shopping centre": ("mall",), "shopping mall": ("mall",),
            "parking garage": ("parking",), "parking lot": ("parking",), "parking structure": ("parking",), "garage": ("parking",),
            "car park": ("parking",), "parking": ("parking",), "gas station": ("gas station",), "museum": ("museum",),
            "building": BIG, "buildings": BIG}
WEAK = frozenset(("center centre park plaza tower towers bar grill cafe store shop shops street road self parking garage lot station market "
                  "club lounge restaurant kitchen house express coffee pizza burger sushi steakhouse boutique gallery museum theater theatre "
                  "north south east west new grand lane drive way place court point").split())
OF_RE = re.compile(r"^(?:(?:the|a|an|this|that) )?(%s) (?:of|to|at|for) (.+)$" % "|".join(sorted(ARRIVAL, key=len, reverse=True)))
DEST = {"navigate_to", "pull_over", "park", "stop", "hold_stopped"}
TURN = {"turn_left", "turn_right"}
TIMED = {"turn_left", "turn_right", "u_turn", "lane_change_left", "lane_change_right", "select_lane", "go_straight", "keep_lane"}
ORIGIN_RE = re.compile(r"\b(?:exit|exits|exiting|leave|leaves|leaving|out of|from|depart|departing|away from|off of)\b|离开|驶出|开出|出了")
INTO_RE = re.compile(r"\b(?:into|in to|enter|entering|toward|towards|to)\b|进入|拐进|转进|开进|驶入|进")
PASS_RE = re.compile(r"\b(?:after|past|pass|passes|passing|passed|beyond|once|when|as)\b|过了|经过|之后|以后|过后")
AT_RE = re.compile(r"\b(?:at|by|near|front|next|before|opposite|across|where|outside)\b|在|旁边|附近|对面|那里|那儿")


# Chinese wording. The map's names are English; the common Chinese names of the Strip's big places, and the Chinese
# words for kinds of place and for the arrival side, are turned into the English phrase the matcher already knows.
CJK = re.compile(r"[\u4e00-\u9fff]")
ZH_NAMES = {"卢克索": "luxor", "盧克索": "luxor", "石中剑": "excalibur", "神剑": "excalibur", "神劍": "excalibur", "米高梅": "mgm grand", "美高梅": "mgm grand",
            "纽约纽约": "new york new york", "阿丽雅": "aria", "爱丽雅": "aria", "阿麗雅": "aria", "百乐宫": "bellagio", "百樂宮": "bellagio",
            "巴黎": "paris", "巴黎人": "paris", "凯撒宫": "caesars palace", "凯撒皇宫": "caesars palace", "凱薩宮": "caesars palace",
            "威尼斯人": "venetian", "帕拉佐": "palazzo", "金银岛": "treasure island", "金銀島": "treasure island", "永利": "wynn", "安可": "encore",
            "曼德勒海湾": "mandalay bay", "曼德勒海灣": "mandalay bay", "大都会": "cosmopolitan", "好莱坞星球": "planet hollywood",
            "时装秀": "fashion show mall", "时尚秀": "fashion show mall", "硬石": "hard rock", "火烈鸟": "flamingo", "火鶴": "flamingo",
            "哈拉斯": "harrahs", "星巴克": "starbucks", "麦当劳": "mcdonalds"}
ZH_KINDS = {"酒店": "hotel", "饭店": "hotel", "飯店": "hotel", "宾馆": "hotel", "赌场": "casino", "賭場": "casino", "商场": "mall", "购物中心": "mall",
            "停车场": "parking garage", "车库": "parking garage", "加油站": "gas station", "博物馆": "museum", "大楼": "building", "建筑": "building", "楼": "building"}
ZH_ARRIVAL = {"落客区": "drop off zone", "下客区": "drop off zone", "上客区": "pick up zone", "下车点": "drop off point", "正门": "front entrance",
              "大门": "front entrance", "前门": "front door", "门口": "entrance", "入口": "entrance", "大堂": "lobby", "门前": "front"}
ZH_LEAD = re.compile(r"^(?:带我去|送我到|送我去|开到|前往|过了|经过|路过|开过|去|到|在|往|这家|这个|这间|那家|那个|最近的|附近的|前面的|旁边的|的)+")
ZH_TRAIL = re.compile(r"(?:之后|以后|过后|的时候|那里|那儿|那边|旁边|附近|对面|后|时)+$")
ZH_SUFFIX = re.compile(r"(?:拉斯维加斯|大酒店|度假酒店|度假村|酒店|饭店|飯店|赌场|賭場|商场)+$")


def _from_chinese(text):
    """'卢克索酒店门口' -> 'luxor entrance', '这家酒店' -> 'hotel', '门口' -> 'entrance'; unknown names stay as they are."""
    t = ZH_TRAIL.sub("", ZH_LEAD.sub("", re.sub(r"[\s,，。.!！?？]", "", str(text))))
    tail = next((k for k in sorted(ZH_ARRIVAL, key=len, reverse=True) if t.endswith(k)), None)
    head = (t[: len(t) - len(tail)] if tail else t).rstrip("的")
    if head in ZH_KINDS:
        head = ZH_KINDS[head]
    elif head:
        head = ZH_NAMES.get(head) or ZH_NAMES.get(ZH_SUFFIX.sub("", head)) or head
    return " ".join(x for x in (head, ZH_ARRIVAL.get(tail)) if x)


# Typing slips ("the Lxor", "frnt entrance", "drop off znoe", "the cubr"). A word is read as a slip of another only when
# it starts with the same letter and has the same letters in another order, or one letter dropped, doubled or changed.
# A real word is never a slip ("the hostel" is not the hotel, "the stoop" is not a stop, "pairs" is not Paris):
# not-slips.txt holds every English word that sits this close to a word the engine reads or to the name of a big place.
# tools/build_not_slips.py writes it from a word list; the few words below are what a dictionary does not hold.
SLIPS_FILE = Path(__file__).with_name("not-slips.txt")
NOT_SLIPS = frozenset(SLIPS_FILE.read_text(encoding="utf-8").split() if SLIPS_FILE.exists() else ()) | frozenset(
    "font vale pint slide packing parting perking garbage droop lean sing spot hostel stoop stomp "
    "pairs parish pars parks parts arias hurrah hurrahs dullards marshal marshals encode flaming macs maces".split())
READ_WORDS = ("left right lane lanes light lights sign signs signal intersection traffic stop curb kerb shoulder roadside side edge").split()


def close(a, b):
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or a[0] != b[0] or abs(len(a) - len(b)) > 1:
        return False
    return sorted(a) == sorted(b) or difflib.SequenceMatcher(None, a, b).ratio() >= .85


@lru_cache(maxsize=1)
def _vocabulary():
    words = {w for phrase in (*TAIL, *CATEGORY) for w in phrase.split()} | set(READ_WORDS)
    names = {w for key in index()["by_core"] for w in key.split()}
    return tuple(sorted(w for w in words if len(w) >= 4)), frozenset(words | names | NOT_SLIPS | LEAD | GENERIC)


def respell(text):
    """The same text with slips of the words the engine reads put right; names and every other word are left alone."""
    vocabulary, known = _vocabulary()
    def fix(m):
        w = m.group(0).lower()
        if len(w) < 4 or w in known:
            return m.group(0)
        hits = [v for v in vocabulary if close(w, v)]
        return hits[0] if len(hits) == 1 else m.group(0)
    return re.sub(r"[A-Za-z]+", fix, str(text or ""))


def norm(text):
    t = str(text or "").lower().replace("&", " and ").replace("’", "'")
    if CJK.search(t):
        t = _from_chinese(t)
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))   # "KÀ" is "ka"
    t = t.replace("'", "")       # "Harrah's" and "harrahs" are the same word
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u4e00-\u9fff ]+", " ", t)).strip()


def core(words):
    """The identifying words of a name, in order: 'Excalibur Hotel & Casino' -> 'excalibur'."""
    return " ".join(w for w in words if w not in GENERIC)


@lru_cache(maxsize=1)
def index():
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except Exception:
        data = dict(places=[])
    by_core, by_id = {}, {}
    for p in data["places"]:
        by_id[p["id"]] = p
        for name in [p["name"], short_name(p["name"]), *p.get("other_names", [])]:      # also the short form the map prints
            key = core(norm(name).split())
            if not key or key in CATEGORY or key in TAIL:
                continue
            ids = by_core.setdefault(key, [])
            if p["id"] not in ids:
                ids.append(p["id"])
    core_sets = {k: frozenset(k.split()) for k in by_core}
    df = collections.Counter(w for s in core_sets.values() for w in s)
    return dict(places=data["places"], by_core=by_core, by_id=by_id, core_sets=core_sets, df=df)


def _named(words, loose):
    key = core(words)
    if not key:
        return None
    idx = index()
    if key in idx["by_core"]:
        return dict(how="name", method="exact", ids=tuple(idx["by_core"][key]))
    if not loose:
        return None
    # Part of a name: two or more of its words ("veer towers"), or the one word a big place's name starts with
    # ("caesars", "mgm", "waldorf"). A single ordinary word found in some name ("the water", "this sign", "the corner")
    # is not a reference to that place.
    asked = key.split()
    if any(len(w) >= 3 and w not in WEAK and (len(asked) == 1 or idx["df"].get(w, 0) <= 6) for w in asked):
        ids = [i for k, tokens in idx["core_sets"].items() if set(asked) <= tokens for i in idx["by_core"][k]
               if len(asked) > 1 or (k.split()[0] == asked[0] and idx["by_id"][i]["kind"] in BIG)]
        big = [i for i in ids if idx["by_id"][i]["kind"] in BIG]       # "new york" is the hotel, not the pizzeria
        if ids:
            return dict(how="name", method="part", ids=tuple(dict.fromkeys(big or ids)))
    if len(key) >= 4 and key not in NOT_SLIPS:
        slip = slip_of_name(key)
        if slip:
            return dict(how="name", method="spelling", ids=tuple(idx["by_core"][slip]))
    return None


@lru_cache(maxsize=1)
def _big_keys():
    idx, out = index(), collections.defaultdict(list)
    for k, ids in idx["by_core"].items():
        if any(idx["by_id"][i]["kind"] in BIG for i in ids):
            out[k[0]].append(k)
    return dict(out)


def slip_of_name(key):
    """The name that `key` misspells ("luxer", "lxor", "ceasars palace", "the Luxor's"): same first letter, nearly the same
    length, one clear best. Only big places, so that an ordinary word is not corrected into a shop ("chapel" is not Chanel)."""
    scored = sorted(((1. if sorted(key) == sorted(k) else difflib.SequenceMatcher(None, key, k).ratio(), k)
                     for k in _big_keys().get(key[:1], ()) if abs(len(k) - len(key)) <= 2), reverse=True)[:2]
    if scored and scored[0][0] >= (.8 if len(key) >= 5 else .85) and (len(scored) == 1 or scored[0][0] - scored[1][0] >= .04):
        return scored[0][1]
    return None


def _split(words):
    """(words before the lead-in, name part, tail phrase) variants, least stripped first."""
    out, i = [], 0
    while True:
        rest = words[i:]
        if rest:
            joined = " ".join(rest)
            tail = next((t for t in TAIL if joined == t or joined.endswith(" " + t)), None)
            head = joined[: len(joined) - len(tail)].strip() if tail else joined
            out.append((head, tail))
        if i >= len(words) or words[i] not in LEAD:
            return out
        i += 1


@lru_cache(maxsize=4096)
def match(text):
    """What mapped place a phrase refers to, or None. See the module docstring for the three forms."""
    phrase = " " + norm(respell(text))
    side = re.search(r"\s(?:on|to|at) (?:the |your |my )?(left|right)(?: hand)?(?: side)?$", phrase)
    if side:
        phrase = phrase[: side.start()]
    of = OF_RE.match(phrase.strip())               # "the entrance of the Luxor" = "the Luxor entrance"
    if of:
        phrase = of.group(2) + " " + of.group(1)
    words = phrase.split()
    if not words:
        return None
    variants = _split(words)
    for head, tail in variants:                       # the phrase, or the phrase before "entrance"/"drop off", is a name
        hit = _named((head + (" " + tail if tail else "")).split(), False) or (tail and _named(head.split(), False))
        if hit:
            return dict(hit, tail=tail)
    # "the nearest gas station", "a hotel": the nearest one on the map; "this hotel", "the hotel": one right here.
    anywhere = bool(re.search(r"\b(?:nearest|closest|a|an|any|some)\b", phrase) or re.search(r"最近|就近|随便", str(text)))
    for head, tail in variants:
        if not head and tail in ARRIVAL:
            return dict(how="arrival", label=tail, tail=tail)
        whole = (head + " " + (tail or "")).strip()
        for kind, rest in ((whole, None), (head, tail)):
            if kind in CATEGORY:
                return dict(how="kind", label="building" if kind == "buildings" else kind, kinds=CATEGORY[kind], tail=rest, anywhere=anywhere)
    head, tail = variants[-1]
    hit = _named(head.split(), True) if head else None
    return dict(hit, tail=tail) if hit else None


def describe(ref):
    """For the note shown with the step."""
    idx = index()
    if ref["how"] == "name":
        names = sorted({idx["by_id"][i]["name"] for i in ref["ids"]})
        which = names[0] if len(names) == 1 else "one of " + ", ".join(names[:3]) + (" ..." if len(names) > 3 else "")
        if len(ref["ids"]) > 1:
            which += f" (the nearest of {len(ref['ids'])} is used)"
        return which + {"exact": "", "part": ", matched by part of its name", "spelling": ", matched despite the spelling"}[ref["method"]] + " on the map"
    if ref["how"] == "kind":
        return f"the nearest mapped {ref['label']}" + ("" if ref.get("anywhere") else f" within {NEAR_M:.0f} m of the car")
    return f"the arrival point of the nearest mapped building within {NEAR_M:.0f} m of the car"


def _lead(clause, text):
    if CJK.search(str(text)):
        # no spaces to split on: the few characters before the phrase in the clause, and the phrase's own words
        c, t = re.sub(r"\s", "", str(clause)), re.sub(r"\s", "", str(text))
        return (c[: c.index(t)][-6:] if t in c else "") + " " + t
    words = norm(text).split()
    i = 0
    while i < len(words) and words[i] in LEAD:
        i += 1
    own, head, c = words[:i], " ".join(words[i:]), norm(clause)
    before = c[: c.index(head)].split()[-5:] if head and head in c else []
    return " ".join(before + own)


def role(action, clause, text, field="target_text"):
    """destination | into | pass | at | origin, or None when the wording does not say what the place is for."""
    lead = _lead(clause, text)
    if ORIGIN_RE.search(lead):
        return "origin"
    if action in DEST:
        return "destination"
    if action in TIMED:
        if PASS_RE.search(lead):
            return "pass"
        if action in TURN and field != "trigger" and INTO_RE.search(lead):
            return "into"
        if AT_RE.search(lead):
            return "at"
    return None


@lru_cache(maxsize=16)
def _frame(number):
    metadata = scene_metadata(number)
    x0, y0 = metadata["start_pose"]["xy"]
    heading = metadata["start_pose"]["heading"]
    return (np.asarray(metadata["origin_xy_m"], float), float(x0), float(y0),
            math.cos(heading), math.sin(heading), str(metadata.get("map_path", "")))


def usable(scene):
    """The places file belongs to the Las Vegas map; lane ids mean nothing on another one."""
    try:
        return "las-vegas" in _frame(scene.number)[5] and bool(index()["places"])
    except Exception:
        return False


def to_scene(scene, xy):
    """Map coordinates (UTM, as stored in the places file) -> this scene's frame."""
    o, x0, y0, c, s, _ = _frame(scene.number)
    p = np.atleast_2d(np.asarray(xy, float)) - o
    return np.column_stack([c * p[:, 0] + s * p[:, 1] - c * x0 - s * y0, -s * p[:, 0] + c * p[:, 1] + s * x0 - c * y0])


def footprint(scene, place):
    """Outline (or the single point) of a place in this scene's frame."""
    cache = scene.__dict__.setdefault("place_shapes", {})
    if place["id"] not in cache:
        from shapely.geometry import Point, Polygon
        outline = place.get("outline")
        cache[place["id"]] = (Polygon(to_scene(scene, outline)).buffer(0) if outline and len(outline) > 3
                              else Point(to_scene(scene, place["center"])[0]))
    return cache[place["id"]]


LABEL_KINDS = ("hotel", "casino", "mall", "museum", "venue")
LABEL_DROP = frozenset("las vegas hotel casino resort and & + experience complex spa of".split())


def short_name(name):
    """'Hotel MGM Grand Las Vegas' -> 'MGM Grand', 'Caesars Palace Hotel and Casino' -> 'Caesars Palace'."""
    words = str(name).split(" - ")[0].split()
    while len(words) > 1 and words[-1].lower().strip(",") in LABEL_DROP:
        words.pop()
    if len(words) > 1 and words[0].lower() == "hotel":
        words = words[1:]
    return " ".join(words)


KEY_KINDS = LABEL_KINDS + ("attraction",)
KEY_NAMES = ("Welcome to Fabulous Las Vegas Sign",)     # a landmark OpenStreetMap holds as a point: no outline to rank it by


def labels(scene, min_area=2000., spacing=80.):
    """The key places: printed on the map and, since v53, chosen there with a click. In this scene's frame.

    The big hotels, casinos, malls, museums, venues and attractions (an outline of `min_area` m² or more) and the
    landmarks of KEY_NAMES, largest first, one per name and per `spacing` metres: about fifty on this map. Each
    carries the id of its entry in the places file, so a click queues the same step as a row of the destination
    list (destinations._resolve takes the entry by id; no name matching). A place no lane of this scene arrives
    at is left out: every marker is a place a route can end at.
    """
    if not usable(scene):
        return []
    cache = scene.__dict__.setdefault("key_places", {})
    if (min_area, spacing) in cache:
        return cache[(min_area, spacing)]
    chosen = []
    for p in sorted(index()["places"], key=lambda p: (-p["area_m2"], p["name"])):
        if not ((p["kind"] in KEY_KINDS and p["area_m2"] >= min_area) or p["name"] in KEY_NAMES):
            continue
        if not any(a["lane"] in scene.nodes for a in p["arrivals"]):
            continue
        name, xy = short_name(p["name"]), to_scene(scene, p["center"])[0]
        if all(c["name"] != name and math.dist(xy, c["xy"]) >= spacing for c in chosen):
            chosen.append(dict(id=p["id"], name=name, full=p["name"], xy=[round(float(xy[0]), 1), round(float(xy[1]), 1)],
                               kind=p["kind"], area=int(p["area_m2"])))
    cache[(min_area, spacing)] = chosen
    return chosen


CATALOG_NEAR_M = 150.     # "Starbucks, at Treasure Island": inside that big place's outline or this close to it


def catalog(scene):
    """v52: every place a route can end at, for the page's destination list, in this scene's frame.

    xy is the place itself (the middle of its outline, or its point) and is only used for the straight-line distance
    shown beside the name; a route to it ends on one of its arrival lanes, exactly as for a spoken name.
    `near` is the big place it sits in or beside, which is what tells sixteen Starbucks apart.
    """
    if not usable(scene):
        return []
    cache = scene.__dict__.setdefault("place_catalog", [])
    if cache:
        return cache
    from shapely.geometry import Point
    idx = index()
    big = [(p, short_name(p["name"]), footprint(scene, p)) for p in idx["places"] if p["kind"] in LABEL_KINDS and p["area_m2"] >= 2000.]
    seen = set()
    for p in idx["places"]:
        if not any(a["lane"] in scene.nodes for a in p["arrivals"]):
            continue
        xy = to_scene(scene, p["center"])[0]
        item = dict(id=p["id"], name=p["name"], kind=p["kind"], xy=[round(float(xy[0]), 1), round(float(xy[1]), 1)], area=int(p["area_m2"]))
        # OpenStreetMap holds a few places twice (an outline and a relation made of it): same name, spot and arrival lanes is one row.
        double = (p["name"], *item["xy"], tuple(sorted((a["lane"], a["offset"]) for a in p["arrivals"])))
        if double in seen:
            continue
        seen.add(double)
        if not (p["kind"] in LABEL_KINDS and p["area_m2"] >= 2000.):
            own, here = short_name(p["name"]), Point(xy)
            gap, name = min(((shape.distance(here), name) for q, name, shape in big if q["id"] != p["id"] and name != own),
                            default=(math.inf, None))
            if gap <= CATALOG_NEAR_M:
                item["near"] = name
        cache.append(item)
    cache.sort(key=lambda c: (c["name"].lower(), c["id"]))
    return cache


def locate(scene, state, ref):
    """The place a reference means from where the car is. Raises ValueError with the reason when there is none.

    Several places can fit: five Starbucks, two hotels sharing a forecourt for "the entrance". The nearest one gives
    the name, and the arrival lanes of all of them (nearest eight) are returned together: the route search ends at
    whichever is the shortest drive, so the road the car is on settles which one is meant. Each arrival lane keeps
    the name of its own place.
    """
    from shapely.geometry import Point
    idx, here = index(), Point(state["xy"])
    if ref["how"] == "name":
        pool, limit = [idx["by_id"][i] for i in ref["ids"]], None
    elif ref["how"] == "kind":
        pool = [p for p in idx["places"] if p["kind"] in ref["kinds"] and (ref["kinds"] is not BIG or p["area_m2"] >= 1500)]
        limit = None if ref.get("anywhere") else NEAR_M
    else:
        pool, limit = [p for p in idx["places"] if p["kind"] in BIG and p["area_m2"] >= 1500], NEAR_M
    found = []
    for p in pool:
        spots = [(a, scene.nodes[a["lane"]].baseline.interpolate(min(a["offset"], scene.nodes[a["lane"]].baseline.length)))
                 for a in p["arrivals"] if a["lane"] in scene.nodes]
        if not spots:
            continue
        d = min(min(float(spot.distance(here)) for _, spot in spots), float(footprint(scene, p).distance(here)))
        if limit is None or d <= limit:
            found.append((d, p["name"], p["id"], p, spots))
    if not found:
        what = {"kind": f"mapped {ref.get('label')}", "arrival": "mapped building"}.get(ref["how"], "such place")
        raise ValueError(f"No {what} within {NEAR_M:.0f} m of the car" if limit is not None else f"No {what} has a mapped lane next to it")
    found.sort(key=lambda f: f[:3])
    arrivals = {}
    for _, _, _, p, spots in found[:8]:
        for a, spot in spots:
            # a forecourt lane shared by two candidates is named after the one it is closer to
            if a["lane"] not in arrivals or a["gap_m"] < arrivals[a["lane"]]["gap_m"]:
                arrivals[a["lane"]] = dict(
                    lane=a["lane"], offset=float(min(a["offset"], scene.nodes[a["lane"]].baseline.length)), mph=a["mph"], gap_m=a["gap_m"],
                    xy=[round(spot.x, 2), round(spot.y, 2)], place=p["name"], place_id=p["id"], is_building=bool(p.get("outline")))
    arrivals = list(arrivals.values())
    d, _, _, p, _ = found[0]
    return dict(id=p["id"], name=p["name"], kind=p["kind"], arrivals=arrivals, distance_m=round(d), candidates=len(found),
                names=list(dict.fromkeys(f[1] for f in found[:8])), is_building=bool(p.get("outline")), how=ref["how"])


def abeam(scene, state, place, limit=1500.):
    """Where the lane ahead passes a located place: metres to its near end, middle and far end, and the gap.

    None when the road ahead never comes within ABEAM_M of it. behind=True when the car is already past it.
    """
    from shapely.geometry import LineString, Point
    located = scene.locate(state)
    if not located:
        return None
    points = []
    for key, a, b in scene.topology.corridor(*located, limit=limit):
        part = scene.section(key, a, b)
        if points and np.linalg.norm(np.asarray(points[-1]) - part[0]) > 2.:
            break
        points.extend(part if not points else part[1:])
    if len(points) < 2:
        return None
    road = LineString(points)
    shape = footprint(scene, index()["by_id"][place["id"]])
    corners = list(shape.exterior.coords) if shape.geom_type == "Polygon" else [shape.coords[0]]
    along = [(float(road.project(Point(q))), float(road.distance(Point(q)))) for q in corners]
    along = [(s, d) for s, d in along if d <= ABEAM_M + 60.]
    gap = float(road.distance(shape))
    if not along or gap > ABEAM_M:
        return None
    first, last = min(s for s, _ in along), max(s for s, _ in along)
    heading = float(state.get("heading", 0.))
    centre = np.asarray(shape.centroid.coords[0]) - np.asarray(state["xy"], float)
    behind = last < 1. and float(centre @ np.array([math.cos(heading), math.sin(heading)])) < 0
    return dict(first=first, mid=float(road.project(shape.centroid)), last=last, gap=gap, behind=behind, road_m=float(road.length))
