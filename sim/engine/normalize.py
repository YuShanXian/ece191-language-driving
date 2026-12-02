"""Normalize redundant descriptors without dropping real destinations or conditions."""

import copy, re


def normalize(plan, single=False):
    p = copy.deepcopy(plan)
    for s in p.get("stages", []):
        action = s.get("action")
        if (
            action == "reverse"
            and s.get("completion_text", "").strip().lower()
            in ("a little", "a bit", "slightly", "一点", "一点点")
            and s.get("travel_distance_m") is None
        ):
            s["completion_text"] = ""
            s["travel_distance_m"] = 2.0
            s["stop_at_end"] = True
        target = s.get("target_text", "").strip().lower()
        if action in ("set_speed", "speed_up", "slow_down") and re.fullmatch(
            r"(?:the )?(?:(?:highest|maximum|max|top|fastest)(?: possible)? speed|speed|最高速度|最快速度)",
            target,
        ):
            s["target_text"] = ""
        if action in ("speed_up", "slow_down"):
            soft = {"a little", "a bit", "slightly", "gently", "一点", "一点点", "稍微"}
            if any(c.strip().lower() in soft for c in s.get("constraints", [])):
                s["speed_delta_mps"] = 1.0
                s["constraints"] = [c for c in s["constraints"] if c.strip().lower() not in soft]
        if s.get("trigger") == "now" and action != 'u_turn':
            here = {
                "here",
                "right here",
                "at the current location",
                "在这里",
                "在这里 (at the current location)",
            }
            s["constraints"] = [
                c for c in s.get("constraints", []) if c.strip().lower() not in here
            ]
        if action == "continuous_drive" and s.get("completion_text", "").strip().lower() in {
            "until the road ends",
            "until you reach the end",
            "until the end",
            "to the end",
            "the end",
            "to the end of the road",
            "到路尽头",
        }:
            s["completion_text"] = ""  # Native follow-road control already stops at map end.
        if action in (
            "pull_over",
            "park",
            "reverse",
            "reverse_continuous",
            "go_straight",
            "keep_lane",
            "turn_left",
            "turn_right",
            "u_turn",
            "lane_change_left",
            "lane_change_right",
        ) and s.get("completion_text", "").strip().lower() in {
            "stop",
            "and stop",
            "then stop",
            "come to a stop",
            "停车",
            "停下",
        }:
            s["completion_text"] = ""
            s["stop_at_end"] = True
        if (
            action == "select_lane"
            and s.get("lane_number") is None
            and s.get("lane_reference") in ("leftmost", "rightmost")
        ):
            clause = s.get("source_clause", "").lower()
            if not re.search(r"\d|second|third|fourth|第五|第二|第三|第四", clause):
                s["lane_number"] = 1
    expanded = []
    for s in p.get("stages", []):
        count = s.get("lane_number")
        if (
            s["action"] in ("lane_change_left", "lane_change_right")
            and type(count) is int
            and 1 < count <= 4
        ):
            for i in range(count):
                expanded.append(
                    {
                        **s,
                        "lane_number": 1,
                        "trigger": s["trigger"] if i == 0 else "after_previous",
                        "source_clause": s["source_clause"]
                        + " (lane "
                        + str(i + 1)
                        + "/"
                        + str(count)
                        + ")",
                    }
                )
        else:
            expanded.append(s)
    p["stages"] = expanded
    for i, s in enumerate(expanded):
        if (
            i
            and expanded[i - 1]["action"] == "u_turn"
            and s["action"] == "go_straight"
            and s.get("completion_text", "").strip().lower() in ("head back", "go back", "return")
            and not s.get("target_text")
            and not s.get("constraints")
            and s.get("travel_distance_m") is None
        ):
            s["action"] = "continuous_drive"
            s["completion_text"] = ""
    for a, b in zip(expanded, expanded[1:]):
        if (
            a["action"] in ("go_straight", "keep_lane")
            and a.get("travel_distance_m") is not None
            and b["action"] == "stop"
            and b.get("trigger") == "after_previous"
            and not any(b.get(k) for k in ("target_text", "constraints", "completion_text"))
        ):
            a["stop_at_end"] = True
    _natural(p)
    from .language_policy import apply
    apply(p, single)
    return p


DISTANCE = re.compile(r"^(?:after |for |go |drive )?(?:about |around |roughly |approximately |maybe |like )?[\d.]+ ?(?:m|meters?|metres?|km|kilometers?|ft|feet|yards?)(?: or so)?$")
DROP_OFF = re.compile(r"^(?:and |then |so (?:i|we) can |to )?(?:drop (?:me|us|(?:the )?passengers?) off|let (?:me|us|(?:the )?passengers?|him|her|them) (?:out|off)|drop off|get out|i'?ll get out|放我下车|让我下车)(?: here| there| now| right there)?$")
SOFT = {"quick", "quickly", "a quick", "up here", "up ahead", "right away", "carefully", "gently", "smoothly", "please"}
JUNCTION_WORDS = re.compile(r"(?:through|past|at|across) (?:this|the|the next|that) (?:intersection|light|traffic light|stop sign|junction)s?$")
PAST_N = re.compile(r"^(?:go |keep going |drive |continue )?(?:straight )?(?:past|through) the next (two|three|four|2|3|4) (intersections|lights|traffic lights)$")
NUMBER = {"two": 2, "three": 3, "four": 4, "2": 2, "3": 3, "4": 4}


def _natural(p):
    """v48: wording passengers add that carries no extra condition."""
    stages = p.get("stages", [])
    for s in stages:
        text = s.get("completion_text", "").strip().lower().rstrip(".")
        if s.get("travel_distance_m") is not None:
            s["constraints"] = [c for c in s.get("constraints", []) if not DISTANCE.match(c.strip().lower())]
            if DISTANCE.match(text):
                s["completion_text"] = text = ""
        if s.get("action") in ("pull_over", "park"):
            # "pull over and let me out": the drop-off IS the pull-over, wherever the parser put it.
            for key in ("completion_text", "target_text"):
                if DROP_OFF.match(s.get(key, "").strip().lower().rstrip(".")):
                    s[key] = ""
            s["constraints"] = [c for c in s.get("constraints", []) if not DROP_OFF.match(c.strip().lower().rstrip("."))]
            s["stop_at_end"] = True
        if s.get("trigger") in ("intersection", "traffic_light", "stop_sign") and JUNCTION_WORDS.search(text):
            s["completion_text"] = ""
        if s.get("action") in ("turn_left", "turn_right", "u_turn", "go_straight", "lane_change_left", "lane_change_right", "pull_over", "park"):
            s["constraints"] = [c for c in s.get("constraints", []) if c.strip().lower() not in SOFT]
    kept = []
    for s in stages:
        # "... pull over and let me out": the drop-off is the pull-over itself.
        if (s.get("action") == "unsupported" and kept and kept[-1].get("action") in ("pull_over", "park")
                and DROP_OFF.match(s.get("source_clause", "").strip().lower().rstrip("."))):
            continue
        kept.append(s)
    merged = []
    for s in kept:
        # "Go straight past the next two lights, then turn left": the turn comes after them.
        prev = merged[-1] if merged else None
        if (prev and prev.get("action") in ("go_straight", "keep_lane") and prev.get("travel_distance_m") is None
                and s.get("action") in ("turn_left", "turn_right", "u_turn") and s.get("trigger") in ("now", "after_previous")):
            m = PAST_N.match(prev.get("completion_text", "").strip().lower().rstrip("."))
            if m and not prev.get("constraints") and not prev.get("target_text"):
                n = NUMBER[m.group(1)]
                merged[-1] = {**s, "trigger": "traffic_light" if "light" in m.group(2) else "intersection", "trigger_value": n,
                              "trigger_text": f"after the next {m.group(1)} {m.group(2)}",
                              "source_clause": prev.get("source_clause", "") + ", " + s.get("source_clause", "")}
                continue
        merged.append(s)
    p["stages"] = merged
