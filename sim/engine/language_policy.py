"""v49: what to do with the words a parse keeps but the map cannot use.

The parser preserves every condition (target_text, completion_text, constraints, object-event triggers) and the
planner refuses a stage that still carries one. On doPlan's real passenger instructions that refused most of them,
usually for words that do not change the maneuver. This module sorts each leftover phrase:

  echo     repeats what the stage already encodes (the trigger's light or stop sign, the lane side, the road)  -> dropped
  manner   how, not what ("carefully", "briefly", "temporarily")                                              -> dropped
  assumed  depends on what this simulator does not have (other road users, signal colour, road hazards),
           or states a purpose that is not checked                                                           -> dropped, with a note
  place    a named place or landmark the map does not know                                                    -> kept: the stage is held with that reason
  other    anything else                                                                                      -> kept: held as before

Stages that are only about other road users (follow, yield, overtake, "look for oncoming vehicles") are removed
with a note, so the rest of the instruction can run. Nothing here plans or moves the car.
"""
import re

JUNCTION = r"(?:traffic[- ]?lights?|stop ?lights?|lights?|signals?|stop[- ]?signs?|intersections?|junctions?|crossroads?|红绿灯|信号灯|路口|停车标志)"
COLOUR = r"(?:red|green|yellow|amber)"
FILLER = r"(?:the|this|that|a|an|at|for|to|of|in|on|by|near|next|upcoming|coming|first|current|same|up|ahead|here|there|just|right|when|you|get|reach|we|until|before|stop|with|pass|past|passing|through|go|going|cross|crossing|continue|proceed|drive|straight|and|then|one|following)"
ROAD_USER = re.compile(
    r"\b(?:vehicles?|cars?|trucks?|bus|buses|vans?|suvs?|sedan|taxi|taxis|taxicab|cab|trailer|motorcycles?|motorcyclists?|bikes?|bicycles?|"
    r"bicyclists?|cyclists?|scooters?|pedestrians?|people|person|persons|crowd|kids|children|child|man|woman|men|women|girls?|boys?|guy|lady|"
    r"traffic|oncoming|firetruck|fire truck|ambulance|police|cop|someone|somebody|everyone|jaywalkers?|joggers?|runners?|walkers?|"
    r"dog|animal|driver|drivers|passers?[- ]?by|行人|车辆|来车)\b", re.I)
SIGNAL_STATE = re.compile(rf"\b{COLOUR}\b|\bturns? (?:green|red)\b|\blight (?:changes|turns|is)\b|绿灯|红灯", re.I)
HAZARD = re.compile(r"\b(?:speed ?bumps?|speed ?humps?|bumps?|potholes?|construction|cones?|puddles?|debris|obstacles?)\b", re.I)
LANE_ECHO = re.compile(
    r"^(?:(?:the|a|an|this|that|your|my|into|to|in|on|onto|for)\s+)*(?:(?:left|right|middle|center|centre|same|original|current|other|next|adjacent|far|"
    r"leftmost|rightmost|turning|turn|second|first|third|inner|outer|inside|outside|most)[- ]*)*(?:lanes?|section|pocket|bay)(?:\s+(?:on|to)\s+(?:the|your)\s+(?:left|right))?(?:\s+side)?$", re.I)
LANE_VERB = re.compile(r"^(?:merge|move|switch|shift|get|go|change|return|come|stay|keep|be|enter|use|using|take)(?:\s+(?:back|over|lanes?))?(?:\s+(?:in|into|to|onto|on))?\s+", re.I)
LOOKING = re.compile(r"^(?:look|watch|check|be careful|pay attention|keep an eye|make sure|mind|beware|be aware)\b", re.I)
# Politeness and spoken filler around a request: "if that's ok", "when you get a chance", "that'd be great".
POLITE = re.compile(
    r"^(?:and |so |but |oh |well )?(?:please|pls|plz|thanks|thx|ty|thank you(?: so much| very much)?|hey|hi|hello|uh|um|ok so|okay so|alright|all right|excuse me|"
    r"so basically|yeah so|can you|could you(?: please)?|would you(?: please)?|"
    r"if (?:that'?s|that is|it'?s|it is) (?:ok|okay|fine|alright|all right|possible|cool|good)(?: with you)?|"
    r"if you (?:can|could|don'?t mind|would|want|like|please)|if possible|"
    r"when(?:ever)? you (?:get|have|got) (?:a|the) chance|when(?:ever)? you can|when(?:ever)? (?:it'?s |it is )?(?:possible|convenient)|"
    r"that'?d be great|that would be great|for me(?: please)?)$", re.I)
MANNER = re.compile(
    r"^(?:very |a |an |just |make a |do a |come to a )?(?:temporar(?:y|ily)|brief(?:ly)?|careful(?:ly)?|slow(?:ly)?|gentl[ey]|smooth(?:ly)?|safe(?:ly)?|quick(?:ly)?|"
    r"slight(?:ly)?|momentar(?:y|ily)|cautious(?:ly)?|short|soft(?:ly)?|easy|stead(?:y|ily)|complete|full|proper(?:ly)?)(?: stop| pause| turn| halt)?$"
    r"|^(?:for |just )?(?:a|one|few|a few|couple|a couple of|couple of)? ?(?:moment|second|seconds|sec|secs|bit|little|while)s?$"
    r"|^(?:when|once|if|as soon as) (?:it'?s|it is|you can|safe|possible|clear|ready)(?: (?:safe|clear|possible))?(?: to do so)?$"
    r"|^with caution$|^as (?:soon|safely|quickly) as (?:possible|you can)$|^please$|^now$|^right now$|^immediately$", re.I)
SIDE = re.compile(
    r"^(?:pull over |pull up |stop |park )?(?:(?:on|to|at|by|along|toward|towards|near|next to|against)\s+)?(?:the\s+|your\s+)?(?:(?:right|left)(?:[- ]hand)?\s*)?"
    r"(?:side|road ?edge|edge|shoulder|curb|kerb|curbside|kerbside|roadside|side of the road|edge of the road)?(?:\s+of the road)?(?:\s+at this (?:point|spot|location))?$", re.I)
ROAD_ECHO = re.compile(
    r"^(?:get |head |go |come |drive |continue |keep |stay |merge |pull )?(?:back )?(?:on |onto |to |along |down |into |with |following |follow )?(?:the |this |that |your )?(?:main |same |current )?"
    r"(?:road|roadway|street|route|way|path|traffic)(?: ahead)?$|^straight(?: ahead| on)?$|^forward$|^ahead$", re.I)
HERE = {"here", "right here", "up here", "over here", "at this location", "at this point", "at this spot", "this spot", "right there", "there", "在这里", "这里"}
PURPOSE = re.compile(r"^(?:purpose:\s*)?(?:to|in order to|so (?:that )?(?:we|i|you) can)\s+\S+", re.I)
# Where the car is coming from, or why: "from the drop off zone", "to exit Paris Las Vegas". It does not pick the spot.
ORIGIN = re.compile(r"^(?:purpose:\s*)?(?:from|out of|leaving|exiting|away from|off of|to (?:exit|leave|get out of|depart|pull out of))\b", re.I)
PARSER_NOTE = re.compile(r"^(?:preparatory wording|prepare|assumption|note|typo|meaning of|unqualified|do not assum)", re.I)
PLACE = re.compile(
    r"\b(?:hotel|motel|inn|resort|building|buildings|entrance|enterence|entry|entryway|driveway|drive ?way|drop[- ]?off|pick[- ]?up|zone|zones|parking|garage|lot|"
    r"plaza|park|museum|monument|bridge|tower|towers|center|centre|casino|station|store|shop|mall|restaurant|cafe|airport|terminal|hospital|school|"
    r"preschool|church|library|bank|office|exit|gate|roundabout|circle|tunnel|street|avenue|ave|boulevard|blvd|drive|highway|freeway|ramp|alley|corner|"
    r"block|sign|door|doors|lobby|valet|institute|arena|stadium|theater|theatre|market|pharmacy|house|home|apartment|complex|campus|court|pier|dock|"
    r"wharf|harbor|harbour|water|river|fountain|statue|crosswalk|cross ?walk|median|island|sidewalk|bus stop|loop|front|end of the road|dead end)\b"
    r"|酒店|饭店|飯店|宾馆|赌场|商场|购物中心|停车场|车库|加油站|博物馆|大楼|门口|入口|正门|大门|大堂|落客区|下客区|上客区|下车点", re.I)
COMMON = set("the this that these those stop red green yellow left right turn go take make when after before at in on for to wait look yield follow pull merge "
             "continue keep drive slow then and next first second third upcoming behind front once until let be get head enter exit drop pick park move "
             "switch change stay proceed back straight forward ahead here there now please do not you your".split())
# A place named on a turn or lane change only says where it happens. "hold" keeps the step in the queue (default);
# "proceed" does the maneuver at the next possible spot and says the place was not checked. Destinations
# (go to, pull over at, stop at a place) are always held.
import os
LOCATOR_POLICY = os.environ.get("ECE191_PLACE_LOCATOR", "hold")
LOCATED_ACTIONS = {"turn_left", "turn_right", "u_turn", "go_straight", "keep_lane", "lane_change_left", "lane_change_right", "select_lane", "resume", "slow_down", "speed_up"}
REMOVED_ACTIONS = {"follow_vehicle", "yield", "overtake"}
NO_USERS = "this simulator has no other road users"


def clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().strip(".,;:!").strip()


def junction_kind(text):
    t = text.lower()
    if re.search(r"stop[- ]?sign|停车标志", t): return "stop_sign"
    if re.search(r"light|signal|红绿灯|信号灯", t): return "traffic_light"
    if re.search(r"intersection|junction|crossroad|路口", t): return "intersection"
    return None


def is_junction_echo(text):
    """Only junction words, determiners and (for lights) a colour: 'the stop sign', 'red traffic light', 'at the upcoming light'."""
    t = re.sub(rf"\b{COLOUR}\b", " ", text.lower())
    t = re.sub(JUNCTION, " ", t)
    t = re.sub(rf"\b{FILLER}\b", " ", t)
    return bool(re.search(JUNCTION, text.lower())) and not re.sub(r"[^a-z一-鿿]", "", t)


def kind_of(text, action=None):
    t = clean(text)
    if not t: return "empty"
    low = t.lower()
    if PARSER_NOTE.match(low) or POLITE.match(low): return "manner"
    if is_junction_echo(low): return "signal" if SIGNAL_STATE.search(low) and action not in ("stop", "hold_stopped") else "junction"
    if LANE_ECHO.match(low) or LANE_ECHO.match(LANE_VERB.sub("", low)): return "lane"
    if MANNER.match(low): return "manner"
    if low in HERE: return "here"
    if ROAD_ECHO.match(low): return "road"
    if SIDE.match(low) and low not in ("", "the", "your"): return "side"
    without_junction = re.sub(JUNCTION, " ", low)
    if ROAD_USER.search(without_junction): return "road_user"
    if SIGNAL_STATE.search(low) and re.search(JUNCTION, low): return "signal"
    if HAZARD.search(low): return "hazard"
    if PURPOSE.match(low) and not PLACE.search(low) and not any(w.lower() not in COMMON for w in re.findall(r"\b[A-Z][a-z]{2,}", t)): return "purpose"
    if PLACE.search(low) or any(w.lower() not in COMMON for w in re.findall(r"\b[A-Z][a-z]{2,}", t)):
        return "origin" if ORIGIN.match(low) and action in LOCATED_ACTIONS else "place"
    return "other"


NOTE = {
    "road_user": 'Assumed clear: "{t}" ({why}).',
    "signal": 'Assumed satisfied: "{t}" (signal colours are not simulated).',
    "hazard": 'Not simulated: "{t}".',
    "purpose": 'Not checked: "{t}".',
    "origin": 'Not checked: "{t}" (where the car is coming from).',
}
DROP = {"junction", "lane", "manner", "road", "side", "empty"}


def apply_stage(s, first=True):
    """Sort one stage's leftover words. Returns the stage (modified in place)."""
    from . import places
    # Typing slips in the words this policy reads ("the stop sgin", "the cubr") are put right first.
    for field in ("target_text", "completion_text", "trigger_text"):
        if s.get(field): s[field] = places.respell(s[field])
    if s.get("constraints"): s["constraints"] = [places.respell(c) for c in s["constraints"]]
    action = s.get("action")
    notes = list(s.get("notes") or [])
    held = []

    def place(text, field):
        """v50: a phrase that names a mapped place gets a role in the step instead of holding it."""
        from . import places
        ref = places.match(text)
        if not ref:
            return False
        if s.get("place_text") and s["place_text"] != clean(text):
            # The same place said twice ("the entrance" / "next to the entrance") is one place, and so is its arrival
            # side beside its name ("the Paris hotel" / "at the front"). A second place is not.
            first = places.match(s["place_text"]) or {}
            if "arrival" in (first.get("how"), ref["how"]) and first.get("how") != ref["how"]:
                if first.get("how") == "arrival":       # keep the more specific one
                    s["place_text"] = clean(text)
                    notes[:] = [n for n in notes if not n.startswith("Place: ")] + [f'Place: "{clean(text)}" is {places.describe(ref)}.']
                return True
            return {k: v for k, v in first.items() if k != "tail"} == {k: v for k, v in ref.items() if k != "tail"}
        r = places.role(action, s.get("source_clause") or "", text, field)
        if r is None:
            return False
        if r == "origin":
            n = f'Not checked: "{clean(text)}" (where the car is coming from).'
        elif s.get("trigger") in ("traffic_light", "intersection", "stop_sign"):
            n = f'Not checked: "{clean(text)}" (the named intersection decides where).'
        else:
            s["place_text"], s["place_role"] = clean(text), r
            n = f'Place: "{clean(text)}" is {places.describe(ref)}.'
            if r == "destination" and action in ("stop", "hold_stopped"):
                s["action"] = "navigate_to"      # "stop at the Luxor" is a drive to it, not a stop where the car is
        if n not in notes: notes.append(n)
        return True

    def sort(text, field):
        k = kind_of(text, action)
        if k in DROP: return False
        if k == "here": return action == "u_turn"   # the planner keeps "U-turn here" strict
        if k in NOTE:
            n = NOTE[k].format(t=clean(text), why=NO_USERS)
            if n not in notes: notes.append(n)
            return False
        if k in ("place", "other") and place(text, field):
            return False        # also a name written without a capital or a place word ("luxor", "卢克索")
        if k == "place" and LOCATOR_POLICY == "proceed" and action in LOCATED_ACTIONS and field != "trigger":
            n = f'Place not checked: "{clean(text)}" (the map has no named places yet); doing the maneuver at the next possible spot.'
            if n not in notes: notes.append(n)
            return False
        held.append((k, clean(text)))
        return True

    # A trigger said in the wrong field: "stop" + target "the stop sign" means stop at that stop sign.
    if s.get("trigger") in ("now", "after_previous") and action in ("stop", "hold_stopped", "turn_left", "turn_right", "u_turn", "go_straight", "pull_over"):
        for field in ("target_text", "completion_text"):
            text = clean(s.get(field))
            if text and is_junction_echo(text.lower()):
                s["trigger"], s["trigger_value"], s["trigger_text"] = junction_kind(text), None, text
                s[field] = ""
                break
        else:
            for c in list(s.get("constraints") or []):
                if is_junction_echo(clean(c).lower()):
                    s["trigger"], s["trigger_value"], s["trigger_text"] = junction_kind(c), None, clean(c)
                    s["constraints"] = [x for x in s["constraints"] if x is not c]
                    break
    if s.get("trigger") == "object_event":
        k = kind_of(s.get("trigger_text"), action)
        if k in ("road_user", "signal", "hazard", "manner", "empty"):
            if k in NOTE:
                n = NOTE[k].format(t=clean(s.get("trigger_text")), why=NO_USERS)
                if n not in notes: notes.append(n)
            s["trigger"], s["trigger_value"], s["trigger_text"] = ("now" if first else "after_previous"), None, ""
        elif k == "junction":
            s["trigger"], s["trigger_value"] = junction_kind(s.get("trigger_text")), None
        elif k in ("place", "other") and place(s.get("trigger_text"), "trigger"):
            s["trigger"], s["trigger_value"], s["trigger_text"] = ("now" if first else "after_previous"), None, ""
        else:
            held.append((k, clean(s.get("trigger_text"))))
    elif s.get("trigger") == "unknown" and s.get("trigger_text") and kind_of(s["trigger_text"], action) in ("place", "other") \
            and place(s["trigger_text"], "trigger"):
        s["trigger"], s["trigger_value"], s["trigger_text"] = ("now" if first else "after_previous"), None, ""
    elif s.get("trigger") == "unknown" and kind_of(s.get("trigger_text"), action) in ("manner", "empty"):
        # "merge left when you get a chance": no condition at all
        s["trigger"], s["trigger_value"], s["trigger_text"] = ("now" if first else "after_previous"), None, ""
    for field in ("target_text", "completion_text"):
        if s.get(field) and not sort(s[field], field):
            s[field] = ""
    if s.get("constraints"):
        s["constraints"] = [c for c in s["constraints"] if sort(c, "constraints")]
    if s.get("trigger") in ("traffic_light", "intersection", "stop_sign") and action not in ("stop", "hold_stopped") \
            and SIGNAL_STATE.search(str(s.get("trigger_text") or "")):
        n = NOTE["signal"].format(t=clean(s["trigger_text"]), why=NO_USERS)
        if n not in notes: notes.append(n)
    # "the bus" and "behind the bus" are one remark: keep the fuller phrase.
    quoted = lambda n: (re.search(r'"([^"]*)"', n) or [None, n])[1].lower()
    notes = [n for n in notes if not any(m is not n and quoted(n) != quoted(m) and quoted(n) in quoted(m) and n.split('"')[0] == m.split('"')[0] for m in notes)]
    if notes: s["notes"] = notes
    else: s.pop("notes", None)
    s.pop("held_reason", None)
    if held:
        places = [t for k, t in held if k == "place" or (k == "other" and action == "navigate_to")]   # a destination is a place
        s["held_reason"] = (f'Needs a place the map does not know yet: "{places[0]}".' if places else
                            f'Not understood well enough to drive: "{held[0][1]}".') + " This step was not executed; it stays in the queue."
    elif action == "navigate_to" and not s.get("place_text"):
        s["held_reason"] = "Needs a destination the map does not know yet. This step was not executed; it stays in the queue."
    return s


def ROOT_USER_CLAUSE(s):
    return bool(ROAD_USER.search(" ".join([s.get("source_clause", ""), s.get("target_text", "")] + list(s.get("constraints") or []))))


def absorb_preparation(stages):
    """"Merge right and turn right at the light": the turn's own preparation already changes lanes, and doing the
    lane change as a separate step first can end inside the very intersection the turn names. One step, with a note."""
    out = []
    for i, s in enumerate(stages):
        nxt = stages[i + 1] if i + 1 < len(stages) else None
        side = ("left" if s.get("action") == "lane_change_left" or s.get("lane_reference") in ("relative_left", "leftmost") else
                "right" if s.get("action") == "lane_change_right" or s.get("lane_reference") in ("relative_right", "rightmost") else None)
        lane_step = s.get("action") in ("lane_change_left", "lane_change_right", "select_lane") and side and s.get("trigger") in ("now", "after_previous") \
            and not s.get("held_reason") and (s.get("lane_number") in (None, 1)) and not s.get("place_text")   # a lane change timed by a place is its own step
        turn = nxt and nxt.get("action") in ({"left": ("turn_left", "u_turn"), "right": ("turn_right",)}.get(side, ())) \
            and nxt.get("trigger") in ("after_previous", "intersection", "traffic_light", "stop_sign") and not nxt.get("held_reason")
        if lane_step and turn:
            note = f'The lane change to the {side} is done as part of preparing this turn.'
            nxt["notes"] = [n for n in s.get("notes", [])] + [note] + [n for n in nxt.get("notes", []) if n != note]
            if nxt["trigger"] == "after_previous" and s["trigger"] == "now": nxt["trigger"] = "now"
            continue
        out.append(s)
    return out


def apply(plan, single=False):
    """Whole-plan policy. single=True (the planner re-normalising one stage) never removes a stage."""
    stages, carried = [], []
    for i, s in enumerate(plan.get("stages", [])):
        action = s.get("action")
        about_users = action in REMOVED_ACTIONS or (
            action == "unsupported" and ROAD_USER.search(" ".join([s.get("source_clause", ""), s.get("target_text", "")] + list(s.get("constraints") or [])))
            and not re.search(r"\b(?:turn|lane|merge|stop|park|pull|reverse|exit|leave|enter|drive|go)\b", s.get("source_clause", "").lower())) or (
            action == "unsupported" and LOOKING.match(clean(s.get("source_clause")) or " ".join(s.get("constraints") or [])))
        if about_users and not single:
            carried.append(f'Skipped "{clean(s.get("source_clause")) or action.replace("_", " ")}": ' + (
                "looking and checking are not simulated." if action == "unsupported" and not ROOT_USER_CLAUSE(s) else NO_USERS + "."))
            continue
        apply_stage(s, first=not stages)
        if carried:
            s["notes"] = carried + [n for n in s.get("notes", []) if n not in carried]; carried = []
        stages.append(s)
    if carried:
        if stages:
            stages[-1]["notes"] = [n for n in stages[-1].get("notes", [])] + carried
        else:
            plan["explanation"] = " ".join(carried) + " Nothing else in this instruction can be driven on the map."
    if not single:
        stages = absorb_preparation(stages)
        if stages and stages[0].get("trigger") == "after_previous": stages[0]["trigger"] = "now"
        plan["stages"] = stages
        notes = [n for s in stages for n in s.get("notes", [])]
        if notes: plan["notes"] = notes
        # Caveats the parser wrote next to a complete plan do not hold it; an unrepresented clause is an 'unsupported' stage.
        if plan.get("status") == "parsed" and stages and plan.get("unresolved_text"):
            plan["parser_notes"] = plan["unresolved_text"]; plan["unresolved_text"] = []
    return plan
