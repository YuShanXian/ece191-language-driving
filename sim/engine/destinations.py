"""v50: steps that name a mapped place.

  to_place   "take me to the Luxor", "drop me off at this hotel", "pull up to the front entrance":
             a checked route to the place's nearest arrival lane, and stop there.
             "turn left into the Luxor": the one turn that the route to it starts with, nothing more.
  landmark   "when you pass the tour center", "at the Arte Museum": times a turn or lane change by where the
             road ahead passes the place, the way "after the light" does.

The route search is safe_task.plan_task with a destination: the same lane changes, turns and checks as any
other step. A place only chooses where the route ends; it never authorizes an unchecked move.
"""
from . import places
from .routes import follow, trim
from .intent import validate_intent

HELD = " This step was not executed; it stays in the queue."
PAST_M = 40.     # on an arrival lane, this far past the arrival point still counts as being there


def _resolve(scene, state, st):
    if st.get("place_id"):
        # v52: chosen from the destination list. That one place, whatever else carries the same name.
        chosen = places.index()["by_id"].get(st["place_id"]) if places.usable(scene) else None
        if not chosen:
            raise ValueError(f'The chosen destination is not on this map: "{st.get("place_text") or st["place_id"]}"')
        return places.locate(scene, state, dict(how="name", method="exact", ids=(chosen["id"],), tail=None))
    ref = places.match(st.get("place_text") or "")
    if not ref or not places.usable(scene):
        raise ValueError(f'Needs a place the map does not know: "{st.get("place_text")}"')
    return places.locate(scene, state, ref)


def _public(p, spot=None):
    spot = spot or p["arrivals"][0]
    return dict(name=spot["place"], asked=p["name"], kind=p["kind"], xy=spot["xy"], lane=spot["lane"], mph=spot["mph"], gap_m=spot["gap_m"],
                arrival_lanes=len(p["arrivals"]), candidates=p["names"], id=spot["place_id"])


def _where(p, spot):
    return f"{spot['mph']} mph lane, {spot['gap_m']} m from the {'building' if spot['is_building'] else 'place'}"


def to_place(scene, state, st, action, result, target_speed, assist=None):
    try:
        p = _resolve(scene, state, st)
    except ValueError as error:
        return result(status="unsupported", reason=str(error) + "." + HELD)
    if st.get("place_role") == "into" and action in ("turn_left", "turn_right"):
        return _turn_into(scene, state, st, action, p, result, target_speed)
    return _arrive(scene, state, st, action, p, result, assist)


def _arrive(scene, state, st, action, p, result, assist=None):
    from .safe_task import plan_task, DESTINATION_REACH_M
    name = p["name"]
    speed, located = float(state.get("speed", 0)), scene.locate(state)
    braking = max(1., speed ** 2 / 3 + 1)
    here = next((a for a in p["arrivals"] if located and located[0] == a["lane"] and -PAST_M <= a["offset"] - located[1] <= braking), None)
    if here:
        # On one of its arrival lanes, at the arrival point or just past it: this is the place.
        name = here["place"]
        if speed < .3:
            return result(status="control", route=None, destination=_public(p, here),
                          control={**st, "action": "stop", "trigger": "now", "trigger_value": None, "trigger_text": ""},
                          reason=f"Already at {name} ({_where(p, here)}).")
        route = follow(scene, state)
        route = trim(route, min(route["length"], braking))
        route["stop_context"] = dict(kind="destination", name=name, available_actions=[])
        return result(status="ready", route=route, maneuver_start_m=0, completion_m=route["length"], stop_at_end=True,
                      route_source="destination", destination=_public(p, here),
                      reason=f"{name} is right here ({_where(p, here)}): stopping in this lane.")
    diagnostics = {}
    goal_lanes = {a["lane"]: a["offset"] for a in p["arrivals"]}

    def search(pose):
        return plan_task(scene, pose, diagnostics, action=action, detour=True, destination=goal_lanes)

    def trip(found):
        route = trim(found[0], found[0]["length"])
        validate_intent(route, action, None)
        goal = route.get("task_goal") or {}
        spot = next((a for a in p["arrivals"] if a["lane"] == goal.get("target_lane")), p["arrivals"][0])
        place = spot["place"]      # of several that fit, the one whose arrival lane is the shortest drive
        route["stop_context"] = dict(kind="destination", name=place, available_actions=[])
        parts = [f"{goal.get('turns', 0) - bool(goal.get('uturn'))} turn(s)", f"{goal.get('preparatory_lane_changes', 0)} lane change(s)"]
        if goal.get("uturn"):
            parts.append("one U-turn")
        return route, spot, f"Route to {place}: {route['length']:.0f} m, {', '.join(parts)}. Stop at its arrival point ({_where(p, spot)})."

    found = search(state)
    if not found and assist:
        # v53: the car stands in a dead end (most arrival lanes are one: a forecourt lane the map ends in).
        # Back out of it first, then the same route search from the road.
        def finish(found):
            route, spot, reason = trip(found)
            return (dict(route=route, completion_m=route["length"], maneuver_start_m=0, stop_at_end=True,
                         target_speed_mps=st.get("target_speed_mps"), reason=reason),
                    dict(route_source="destination", task_steps=route.get("task_steps"), destination=_public(p, spot)))
        assisted = assist(search, "navigate_to:" + str(p["id"]), diagnostics, finish=finish, keep=tuple(goal_lanes))
        if assisted:
            return assisted
    if not found:
        return result(status="unsupported", diagnostics=diagnostics, destination=_public(p),
                      reason=(f"No checked route to {name} was found from here ({p['distance_m']} m away; lane changes, turns and one U-turn "
                              f"within {DESTINATION_REACH_M / 1000:g} km were tried)." + HELD))
    route, spot, reason = trip(found)
    return result(status="ready", route=route, maneuver_start_m=0, completion_m=route["length"], stop_at_end=True,
                  route_source="destination", task_steps=route.get("task_steps"), destination=_public(p, spot),
                  reason=reason, target_speed_mps=st.get("target_speed_mps"))


def _turn_into(scene, state, st, action, p, result, target_speed):
    from .safe_task import plan_task
    from .junction_index import junction_of
    name, side = p["name"], ("left" if action == "turn_left" else "right")
    diagnostics = {}
    way = plan_task(scene, state, diagnostics, action=action, detour=True,
                    destination={a["lane"]: a["offset"] for a in p["arrivals"]})
    if not way:
        return result(status="unsupported", diagnostics=diagnostics, destination=_public(p),
                      reason=f"No checked route into {name} was found from here, so the turn into it is not known." + HELD)
    # Of several places that fit ("the building"), the one this route reaches gives the name.
    spot = next((a for a in p["arrivals"] if a["lane"] == (way[0].get("task_goal") or {}).get("target_lane")), p["arrivals"][0])
    name = spot["place"]
    turns = [x for x in way[0].get("task_steps") or [] if x.get("connector")]
    if not turns:
        return result(status="unsupported", destination=_public(p, spot),
                      reason=f"The mapped way to {name} from here has no turn: it is reached on this road." + HELD)
    first = turns[0]
    if first["action"] != action:
        return result(status="unsupported", destination=_public(p, spot),
                      reason=(f"The mapped way into {name} from here starts with a "
                              f"{first['action'].replace('_', ' ').replace('u turn', 'U-turn')}, not a {side} turn." + HELD))
    after = max(0., first["start"] - 2.)
    found = (plan_task(scene, state, diagnostics, action=action, after_m=after) or
             plan_task(scene, state, diagnostics, action=action, merges=True, after_m=after))
    same = bool(found) and (found[3] == first["connector"] or (
        junction_of(scene, found[3]) is not None and junction_of(scene, found[3]) == junction_of(scene, first["connector"])))
    if not same:
        return result(status="unsupported", diagnostics=diagnostics, destination=_public(p, spot),
                      reason=f"The {side} turn into {name} ({first['start']:.0f} m ahead) could not be planned as one checked turn from this lane." + HELD)
    route, begin, completion, tag = found
    validate_intent(route, action, route.get("authorized_maneuver"))
    return result(status="ready", route=route, maneuver_start_m=begin, completion_m=min(completion, route["length"]), stop_at_end=False,
                  route_source=tag, approach_seconds=begin / target_speed, task_steps=route.get("task_steps"), destination=_public(p, spot),
                  reason=(f"Turn {side} into {name}: the {side} turn {begin:.0f} m ahead is the one the mapped way to it takes"
                          + (f", after {len(route.get('preparations') or [])} lane change(s)" if route.get("preparations") else "") + "."),
                  target_speed_mps=st.get("target_speed_mps"))


def landmark(scene, state, st):
    """A pseudo-intersection for timing: the step may begin once the road has passed (or reached) the place."""
    p = _resolve(scene, state, st)
    spot = places.abeam(scene, state, p)
    if not spot:
        raise ValueError(f"{p['name']} is not along the road ahead (this lane never comes within {places.ABEAM_M:.0f} m of it)")
    if spot["behind"]:
        raise ValueError(f"{p['name']} is already behind the car")
    role = st.get("place_role")
    start = spot["last"] if role == "pass" else max(0., spot["first"] - 30.)
    return dict(landmark=p["name"], role=role, mode="after", fid=None, type=None, entry_m=spot["first"], exit_m=start,
                until_m=spot["last"] + 80. if role == "at" else None, place=_public(p))
