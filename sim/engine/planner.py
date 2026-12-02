"""Single entry point for a stage. Failure never returns forced sideways motion."""

import math, time
import numpy as np
from .geometry import arc
from shapely.geometry import Point
from .scene import get_scene
from .routes import follow, trim
from .turns import turn
from .recovery import turnaround, reverse_history
from .reversing import reverse
from .lane_changes import lane_change
from .normalize import normalize
from .contract import validate_stage
from .intent import validate_intent

CONTROLS = {
    "continuous_drive",
    "resume",
    "set_speed",
    "speed_up",
    "slow_down",
    "stop",
    "hold_stopped",
    "emergency_stop",
    "cancel",
}
TURNS = {"turn_left", "turn_right", "u_turn", "go_straight"}
AT_LINE_M = 15.
LANES = {"lane_change_left", "lane_change_right", "select_lane"}


def stage(action):
    return dict(
        action=action,
        source_clause=action.replace("_", " "),
        trigger="now",
        trigger_text="",
        trigger_value=None,
        target_text="",
        lane_reference="none",
        lane_number=None,
        completion_text="",
        constraints=[],
        travel_distance_m=10 if action == "reverse" else None,
        stop_at_end=action == "reverse",
        target_speed_mps=None,
    )


def plan(request):
    from .safety import mode, validate_route
    selected_mode = mode(request.get('mode'))
    result = _plan(request, selected_mode)
    result['mode'] = selected_mode
    if request.get('stage') and result.get('status') in ('ready', 'control'):
        try:
            notes = normalize({"stages": [request["stage"]]}, single=True)["stages"][0].get('notes')
        except Exception:
            notes = None
        if notes:
            result['notes'] = notes
            result['reason'] = ((result.get('reason') or '') + ' ' + ' '.join(notes)).strip()
    if selected_mode != 'safe':
        return result
    scene = get_scene(int(request['scene']), selected_mode)
    try:
        # A reverse-assisted task was validated phase by phase while it was built.
        if result.get('reverse_assist'):
            return result
        if result.get('phases'):
            raise ValueError('Safety mode does not permit a free-form recovery turnaround')
        if result.get('route'):
            result['route'] = validate_route(scene, result['route'],
                result.get('action', 'keep_lane'), result.get('completion_m', 0))
            result['safety'] = result['route']['safety']
            # v47: a car stopped partway through a lateral move is angled between
            # lanes. A route that starts in another direction cannot be driven
            # from there; wait while the car finishes the move.
            state = request.get('state') or {}
            points = np.asarray(result['route']['points'], dtype=float)
            if len(points) > 1 and 'heading' in state and not result['route'].get('reverse'):
                ahead = points[min(len(points)-1, np.searchsorted(arc(points), 2.))]-points[0]
                if np.linalg.norm(ahead) > .2 and abs(math.atan2(math.sin(math.atan2(ahead[1], ahead[0])-state['heading']),
                        math.cos(math.atan2(ahead[1], ahead[0])-state['heading']))) > .35:
                    raise ValueError('The car is angled between lanes; finish the lateral move before this route')
        return result
    except ValueError as error:
        return dict(status='blocked' if request.get('op') == 'follow' else 'waiting',
            route=None, mode=selected_mode, action=result.get('action'), retry_after_s=1,
            reason='Safety mode: ' + str(error) + '. No substitute maneuver was executed.',
            diagnostics=dict(code='map_safety_rejection', rejected_source=result.get('route_source')))


def passes(scene, route, jt):
    """Does this route go through the named intersection (straight on)?"""
    if jt.get('landmark'):
        return route.get('length', 0) >= jt['exit_m']
    from .junction_index import junction_of
    return any(junction_of(scene, seg['node_id']) == jt['fid'] for seg in route.get('segments', []))


def clear_of_junctions(scene, route, completion, speed):
    """v48: a pull-over never ends inside an intersection.

    Continue through it and stop a few meters past the exit; if the mapped
    route ends first, stop before the entry when there is room to brake.
    """
    from .junction_index import junction_of
    segments = route.get('segments', [])
    original, entry = completion, None
    for _ in range(12):
        seg = next((x for x in segments if x['start'] <= completion < x['end']
                    and junction_of(scene, x['node_id']) is not None), None)
        if seg is None:
            break
        entry = seg['start'] if entry is None else entry
        completion = seg['end'] + 6.
    if entry is None:
        return original, None
    if completion <= route['length'] and not any(
            x['start'] <= completion < x['end'] and junction_of(scene, x['node_id']) is not None for x in segments):
        return completion, 'past'
    if entry - 3. >= speed ** 2 / 8 + 1:
        return entry - 3., 'before'
    return original, None


def stop_at_junction(scene, state, st, jt, result, describe):
    """v49: "stop at the light / at the stop sign": drive the current road to that intersection's stop line and stop.

    The car's centre stops 3.4 m before the first connector (front bumper about 1 m short of it).
    "After the light" stops a few metres past the exit instead. Nothing is said about signal colour.
    """
    try:
        route = follow(scene, state)
    except ValueError as error:
        return result(status="blocked", reason=str(error))
    speed = float(state.get("speed", 0))
    if jt["mode"] == "after":
        if not passes(scene, route, jt):
            return result(status="unsupported", reason=f"This lane does not go straight through {describe(jt)}; stopping after it cannot be planned.")
        completion = jt["exit_m"] + 8.
        where = f"past {describe(jt)}"
    else:
        completion = jt["entry_m"] - 3.4
        where = f"at the stop line of {describe(jt)}"
        if completion < speed ** 2 / 8 + .5:
            if speed < .5 and jt["entry_m"] <= AT_LINE_M and jt["entry_m"] > -1.:
                return result(status="control", control={**st, "trigger": "now", "trigger_value": None, "trigger_text": ""}, route=None,
                              reason=f"Already stopped at {describe(jt)}.")
            return result(status="unsupported", reason=f"Too close to stop before {describe(jt)} ({max(0, jt['entry_m']):.0f} m). "
                          "Say \"stop\" to stop now. This step was not executed.")
    if route["length"] < completion:
        return result(status="unsupported", reason=f"The mapped lane ends before {describe(jt)}. This step was not executed.")
    route = trim(route, completion)
    return result(status="ready", route=route, maneuver_start_m=0, completion_m=route["length"], stop_at_end=True, route_source="stop_line",
                  reason=f"Drive {completion:.0f} m and stop {where}.", target_speed_mps=st.get("target_speed_mps"))


def junction_maneuver(scene, state, action, jt, diagnostics):
    """The maneuver at the named intersection, or (mode 'after') the first possible one after it."""
    from .safe_task import plan_task
    from .merge import late_merge
    from .junction_index import junction_of
    if jt['mode'] == 'after':
        after = jt['exit_m']
        return (plan_task(scene, state, diagnostics, action=action, after_m=after) or
                plan_task(scene, state, diagnostics, action=action, merges=True, after_m=after))
    fid = jt['fid']
    if action != 'u_turn':
        direct = turn(scene, state, action)
        if direct and junction_of(scene, direct[0].get('authorized_maneuver') or '') == fid:
            return direct
    reach = max(150., jt['exit_m']+80.)
    return (plan_task(scene, state, diagnostics, max_distance=reach, action=action, junction=fid) or
            late_merge(scene, state, action, diagnostics, junction=fid) or
            plan_task(scene, state, diagnostics, max_distance=reach, action=action, merges=True, junction=fid))


def _plan(request, selected_mode):
    started = time.perf_counter()
    scene = get_scene(int(request["scene"]), selected_mode)
    state = request["state"]
    if not all(math.isfinite(v) for v in [*state["xy"], state["heading"], state.get("speed", 0)]):
        raise ValueError("Invalid vehicle pose")
    if request.get("op") == "follow":
        return {
            "status": "ready",
            "route": follow(scene, state),
            "completion_m": 0,
            "maneuver_start_m": 0,
        }
    validate_stage(request["stage"])
    st = normalize({"stages": [request["stage"]]}, single=True)["stages"][0]
    action = st["action"]
    remaining = max(0, min(120, float(request.get("remaining", 20))))
    target = max(0.1, min(15, float(state.get("target_speed_mps", 20 / 3.6))))

    def result(**kwargs):
        return {
            **kwargs,
            "planning_ms": round((time.perf_counter() - started) * 1000, 2),
            "action": action,
            "origin": state["xy"],
        }

    def waiting(reason, diagnostics=None):
        try:
            route = validate_intent(follow(scene, state), 'keep_lane')
        except ValueError as e:
            if not scene.locate(state):
                return result(status="blocked", reason=str(e))
            route = None
        return result(status="waiting", reason=reason + " Stop before any unrequested turn; timeout continues to the next instruction.", route=route, retry_after_m=5.0, retry_after_s=1.0, diagnostics=diagnostics)

    def drive_after_preparation(found, meters, after=0.):
        # "Drive 15 m" counts from the end of the lane preparation that made it possible.
        route = found[0]
        start = max([p['end'] for p in route.get('preparations') or []] +
                    [x['end'] for x in route.get('task_steps') or [] if x.get('connector')] + [after], default=0.)
        finish = start + float(meters)
        if route['length'] < finish:
            return None
        route['task_steps'] = [x for x in route.get('task_steps', []) if x['end'] <= start + .01] + [
            dict(action='go_straight', start=start, end=finish, label=f'Drive {float(meters):g} m')]
        return route, 0., finish, 'distance'

    def reversed_first(search, label, diagnostics, finish=None, out=True, keep=()):
        # Last resort, after every forward sequence failed: make room, then the
        # same checked forward planning. Stop first if the car is still moving.
        # Only at a dead end: with any exit ahead, a forward detour is used instead.
        # v53: where the lane has no room behind it (it was entered through an intersection), back out of
        # the dead end along a mapped entry instead (`out`); `finish(found)` builds the forward phase of a
        # step that is not a plain maneuver (a trip to a place).
        from .safe_task import with_reverse, with_back_out, at_dead_end
        assisted = None
        if at_dead_end(scene, state):
            assisted = with_reverse(scene, state, search, label, diagnostics)
        else:
            diagnostics['reverse_assist'] = 'not_at_dead_end'
        backed_out = False
        if not assisted and out:
            assisted = with_back_out(scene, state, search, label, diagnostics, keep=keep)
            backed_out = bool(assisted)
        if not assisted:
            return None
        if state.get('speed', 0) > .02:
            return result(status='braking', reason='Stopping to reverse and make room for the requested maneuver.')
        back_route, back, found = assisted
        if backed_out:
            from .reversing import back_out_words
            info = back_route['back_out']
            words = back_out_words(info)
            first_reason = (f"Dead end: back out {back:.0f} m {words['crossing']} behind this lane, {words['entry']}, "
                            f"and stop clear of {words['it']}.{words['reason']}")
        else:
            first_reason = f'Reverse {back:g} m along the current lane to make room.'
        first = dict(route=back_route, completion_m=back_route['length'], maneuver_start_m=0, speed_limit_mps=1.5,
                     stop_at_end=True, reason=first_reason)
        if finish:
            final, extra = finish(found)
        else:
            route, begin, completion, tag = found
            stop = bool(st.get('stop_at_end'))
            if stop:
                route = trim(route, completion)
            validate_intent(route, action, route.get('authorized_maneuver'))
            final = dict(route=route, completion_m=min(completion, route['length']), maneuver_start_m=begin, stop_at_end=stop,
                         target_speed_mps=st.get('target_speed_mps'),
                         reason=f'Then {action.replace("_"," ")} with the checked lane preparation.')
            extra = dict(route_source=tag, safety=route.get('safety'), task_steps=route.get('task_steps'))
        summary = first_reason + ' ' + final['reason'] if backed_out or finish else first_reason
        return result(status='ready', phases=[first, final], route=back_route,
                      reverse_assist=dict(reverse_m=back, **({'back_out': back_route['back_out']} if backed_out else {})),
                      **extra, **{k: v for k, v in first.items() if k not in ('route', 'reason')}, reason=summary)

    # v48: a named intersection ("this", "the next", "the second light").
    jt = None
    if selected_mode == 'safe':
        from .junction_index import resolve, describe as describe_junction, HERE_WORDS
        try:
            jt = resolve(scene, state, st)
        except ValueError as error:
            return result(status="unsupported", reason=str(error) + ". This instruction was not executed.")
        # v50: a mapped place the road passes ("when you pass the tour center") times the step like "after the light".
        if jt is None and st.get("place_text") and st.get("place_role") in ("pass", "at"):
            from .destinations import landmark
            try:
                jt = landmark(scene, state, st)
            except ValueError as error:
                return result(status="unsupported", reason=str(error) + ". This step was not executed; it stays in the queue.")
        if jt and action in ("stop", "hold_stopped"):
            return stop_at_junction(scene, state, st, jt, result, describe_junction)
        if jt and action not in TURNS | LANES | {"pull_over", "park"} and not (
                action == "keep_lane" and st.get("travel_distance_m") is not None):
            return result(status="unsupported",
                reason=f"Timing '{action.replace('_', ' ')}' to {'a place' if jt.get('landmark') else 'an intersection'} is not supported yet. This instruction was not executed.")
        if jt:
            st = {**st, "trigger": "now", "trigger_value": None, "trigger_text": "",
                  "constraints": [c for c in st.get("constraints") or [] if c.strip().lower() not in HERE_WORDS]}
    # v50: a step that ends at a mapped place, or turns into one.
    if st.get("place_text") and st.get("place_role") in ("destination", "into"):
        if selected_mode != 'safe':
            return result(status="unsupported", reason="Named places are only planned in safety mode. This step was not executed.")
        from .destinations import to_place
        try:
            return to_place(scene, state, st, action, result, target, assist=reversed_first)
        except ValueError as error:
            return result(status="unsupported", reason=f"The route to the place was rejected: {error}. This step was not executed; it stays in the queue.")
    if action in ("follow_vehicle", "yield", "overtake"):
        return result(status="unsupported",
            reason="This simulator has no other road users, so there is nothing to " + action.split("_")[0] + ". This step was not executed.")
    if st.get("constraints") or st.get("target_text") or st.get("completion_text") or st.get("held_reason") or (
            st.get("place_text") and jt is None):
        return result(
            status="unsupported",
            reason=st.get("held_reason") or "This instruction includes an unresolved condition; it has been kept in the queue.",
        )
    if st.get("trigger") not in ("now", "after_previous", "intersection", "elapsed_time"):
        return result(
            status="unsupported", reason="This trigger needs additional scene information."
        )
    if st.get("trigger") == "elapsed_time" and request.get("elapsed", 0) < (
        st.get("trigger_value") or 0
    ):
        return waiting("Waiting for the requested delay")
    if st.get("trigger") == "intersection" and st.get("trigger_value") not in (None, 1):
        return result(
            status="unsupported", reason="Counting later intersections is not supported yet."
        )
    if action in CONTROLS:
        route = None
        if action in ("continuous_drive", "resume"):
            try:
                route = follow(scene, state)
            except ValueError as e:
                return result(status="blocked", reason=str(e))
        return result(status="control", control=st, route=route)
    if action in ("reverse", "reverse_continuous"):
        route, refused = None, None
        try:
            route = reverse(scene, state, float(st.get("travel_distance_m") or 10), shorten=selected_mode == 'safe')
        except ValueError as e:
            refused = e
        if selected_mode == 'safe' and (route is None or route.get('reverse_limited')):
            # v53: in a dead end the lane behind the car ends at the intersection it was entered through.
            # Stopping short of it leaves the car there for good, so the reverse backs out of the dead end:
            # along the mapped way in, across the intersection behind (and the next, while the lane between
            # still leads nowhere), to a stop clear of it on the first lane that leads back to the road
            # network. Only where nothing that can be driven to leads anywhere, lane changes and turns
            # included; anywhere else the v46 rule stands.
            from .reversing import back_out, no_way_forward, back_out_words, room_to_leave
            from .safety import validate_route
            if no_way_forward(scene, state):
                rejected = []
                # Onto a turn bay whose turn leads back in, stop far enough back for the lane changes out of it.
                for way in back_out(scene, dict(state, speed=0), room=lambda lane: (room_to_leave(scene, lane), 0.), rejections=rejected):
                    try:
                        way = validate_route(scene, way, 'reverse', way['length'])
                    except ValueError as error:
                        rejected.append(str(error))
                        continue
                    info = way['back_out']
                    words = back_out_words(info)
                    return result(status="ready", route=way, maneuver_start_m=0, completion_m=way["length"], speed_limit_mps=1.5,
                                  route_source='dead_end_back_out', task_steps=way['task_steps'], back_out=info,
                                  reason=(f"Dead end: the lane behind the car ends at the intersection, so this reverse backs out "
                                          f"{way['length']:.0f} m {words['entry']}, {words['crossing']}, "
                                          f"and stops clear of {words['it']} on the road before {words['it']}.{words['reason']}"))
                if route is None and rejected:
                    refused = ValueError(f"{refused}. No checked way to back out of this dead end was found ({rejected[0]})")
        if route is None:
            # Do not drive forward to satisfy a reverse, and do not strand
            # later queued commands behind an unavailable distance.
            return result(status="waiting", route=None, retry_after_s=1,
                          reason=str(refused) + '. Waiting at the current pose; timeout continues to the next instruction.')
        return result(
            status="ready",
            route=route,
            maneuver_start_m=0,
            completion_m=route["length"],
            speed_limit_mps=1.5,
            reason=("Reverse along the current lane, following its bends without undoing earlier maneuvers."
                    + (f" Stopping after {route['reverse_limited']['allowed_m']:.1f} m of the requested "
                       f"{route['reverse_limited']['requested_m']:g} m: farther would back into {route['reverse_limited']['behind']}."
                       if route.get('reverse_limited') else '')),
        )
    distance = st.get("travel_distance_m")
    stop = bool(st.get("stop_at_end"))
    if action == 'select_lane':
        located = scene.locate(state)
        if (located and located[0] in scene.topology.lateral_options(located[0], st)
                and scene.nodes[located[0]].baseline.distance(Point(state['xy'])) < .2):
            return result(status='control', control=st, route=None,
                reason='Already in the requested lane; no lane change is needed.')
    try:
        if action in ("go_straight", "keep_lane") and distance is not None and jt is not None:
            route = follow(scene, state)
            if not passes(scene, route, jt):
                return result(status="unsupported", reason=f"This lane does not go straight through {describe_junction(jt)}; change lanes first.")
            completion = jt['exit_m'] + float(distance)
            if route["length"] < completion:
                return result(status="unsupported", reason="The road ends before that distance after the intersection.")
            begin, tag = 0, "distance"
        elif action in ("go_straight", "keep_lane") and distance is not None:
            route = follow(scene, state)
            completion = float(distance)
            begin = 0
            tag = "distance"
            if route["length"] < distance:
                task_diagnostics = {}
                found = None
                if selected_mode == 'safe':
                    from .safe_task import plan_task, lane_exit_actions
                    from .merge import late_merge
                    def search(pose):
                        task = plan_task(scene, pose, task_diagnostics, action='go_straight')
                        if not task:
                            merged = late_merge(scene, pose, 'go_straight', task_diagnostics)
                            if merged:
                                # Count the distance from the end of the merge, as after a lane change.
                                merged_route = merged[0]
                                end = merged_route['preparations'][0]['end']
                                finish = end+float(distance)
                                if merged_route['length'] >= finish:
                                    merged_route['task_steps'] = [merged_route['task_steps'][0],
                                        dict(action='go_straight', start=end, end=finish, label=f'Drive {float(distance):g} m')]
                                    return merged_route, 0., finish, 'distance'
                        if not task:
                            # A turn-only lane: follow its own mapped turn, then count
                            # the distance. A long detour is not a way to drive 15 m.
                            for exit_action in lane_exit_actions(scene, pose):
                                task = plan_task(scene, pose, task_diagnostics, action=exit_action)
                                if task:
                                    lane_route, _, finish, connector = task
                                    # The lane's own turn is declared, completed, then counted from.
                                    lane_route['lane_exit'] = exit_action
                                    lane_route['approach_turns'] = [*lane_route.get('approach_turns', []), connector]
                                    for step in lane_route.get('task_steps') or []:
                                        if step['action'] == exit_action and not step.get('connector'):
                                            step['connector'] = connector
                                            step['label'] = f"Follow this lane's mapped {exit_action.replace('_', ' ')}"
                                    return drive_after_preparation(task, distance, finish)
                        return drive_after_preparation(task, distance) if task else None
                    found = search(state)
                    if not found:
                        assisted = reversed_first(search, 'drive', task_diagnostics)
                        if assisted:
                            return assisted
                if not found:
                    return waiting("Requested distance extends past the end of this lane", task_diagnostics)
                route, begin, completion, tag = found
        elif action == "keep_lane":
            route = follow(scene, state)
            completion = min(10, route["length"])
            begin = 0
            tag = "keep lane"
        elif action in TURNS:
            task_diagnostics = {}
            if jt is not None:
                found = junction_maneuver(scene, state, action, jt, task_diagnostics)
                if found and jt.get('until_m') is not None and found[1] > jt['until_m']:
                    return result(status="unsupported", diagnostics=task_diagnostics,
                        reason=(f"No {action.replace('_', ' ')} is mapped within 80 m of {jt['landmark']}; the first one is "
                                f"{found[1]:.0f} m ahead. Nothing was executed."))
                if not found:
                    verb = action.replace('_', ' ').replace('u turn', 'U-turn').replace('go straight', 'going straight')
                    return result(status="unsupported", diagnostics=task_diagnostics,
                        reason=(f"No safe {verb} is possible at {describe_junction(jt)} from here, even with lane changes. "
                                "Nothing was executed. Without a named intersection the car takes the next possible one."
                                if jt['mode'] == 'at' else
                                f"No safe {verb} was found after {describe_junction(jt)}. Nothing was executed."))
            elif action == 'u_turn' and selected_mode == 'safe':
                from .safe_task import plan_task
                found = (plan_task(scene, state, task_diagnostics) or
                         plan_task(scene, state, task_diagnostics, detour=True))
                if not found:
                    assisted = reversed_first(lambda pose: plan_task(scene, pose, task_diagnostics) or
                                              plan_task(scene, pose, task_diagnostics, detour=True),
                                              'u_turn', task_diagnostics)
                    if assisted:
                        return assisted
            else:
                found = turn(scene, state, action)
                if not found and selected_mode == 'safe':
                    # No direct exit from this lane: find a safe sequence to the
                    # requested exit instead of rejecting it, under the same checks.
                    # Order: lane changes before the junction; a late merge into an
                    # adjacent lane's mapped exit (the map may lack this lane's link);
                    # only then a detour around the block.
                    from .safe_task import plan_task
                    from .merge import late_merge
                    found = (plan_task(scene, state, task_diagnostics, action=action) or
                             late_merge(scene, state, action, task_diagnostics) or
                             (action != 'go_straight' and plan_task(scene, state, task_diagnostics, action=action, merges=True)) or
                             plan_task(scene, state, task_diagnostics, action=action, detour=True))
                    if not found:
                        assisted = reversed_first(lambda pose: plan_task(scene, pose, task_diagnostics, action=action) or
                                                  plan_task(scene, pose, task_diagnostics, action=action, detour=True),
                                                  action, task_diagnostics)
                        if assisted:
                            return assisted
            if not found:
                if action == 'u_turn' and selected_mode != 'safe':
                    if state.get('speed',0) > .02:
                        return result(status='braking',reason='Stopping to plan a turnaround with reverse assistance if needed.')
                    recovery = turnaround(scene,state,reverse_history)
                    if recovery:
                        return result(**recovery)
                return waiting(
                    ("No complete safe U-turn route found after searching mapped travel and adjacent lane changes. Middle-of-road and dead-end turns remain disabled."
                     if action == 'u_turn' and selected_mode == 'safe' else
                     "No matching maneuver on the reachable mapped corridor."), task_diagnostics
                )
            route, begin, completion, tag = found
        elif action in LANES or action in ("pull_over", "park"):
            desired = (
                st
                if action in LANES
                else {
                    **st,
                    "action": "select_lane",
                    "lane_reference": "rightmost",
                    "lane_number": 1,
                }
            )
            diagnostics = {}
            after = 0.
            if jt is not None:
                if not passes(scene, follow(scene, state), jt):
                    return result(status="unsupported", reason=f"This lane does not go straight through {describe_junction(jt)}; the change after it cannot be planned.")
                after = jt['exit_m'] + 2.
            found = lane_change(scene, state, desired, max_approach=1200, diagnostics=diagnostics, start_after=after)
            if not found and selected_mode == 'safe' and action in ('lane_change_left', 'lane_change_right'):
                # No room before the stop line: merge into the adjacent lane's own
                # mapped path, possibly inside the intersection.
                from .merge import late_merge
                found = late_merge(scene, state, action, diagnostics)
            if not found and selected_mode == 'safe' and action in LANES and diagnostics.get('code') != 'opposing_lane_only':
                # A lane change is about this road: backing out onto another road would not be one (out=False).
                assisted = reversed_first(lambda pose: lane_change(scene, pose, desired, max_approach=1200),
                                          action, diagnostics, out=False)
                if assisted:
                    return assisted
            if not found:
                return waiting(
                    diagnostics['reason'] if diagnostics.get('code')=='opposing_lane_only' else
                    "Waiting for a continuous adjacent lane with enough room for the requested maneuver.", diagnostics
                )
            route, begin, completion, tag = found
            if action in ("pull_over", "park"):
                stop = True
                # Already in the requested curb lane: allow a braking distance in that lane.
                if completion < 0.05:
                    completion = min(route["length"], max(1.0, state.get("speed", 0) ** 2 / 3 + 1))
        else:
            return result(
                status="unsupported",
                reason=f"Action {action} is not supported by this map-only planner.",
            )
        # The waiting budget bounds finding a route, not traveling to its entry.
        # Once a connected maneuver exists, commit to it and show the approach
        # distance. Rejecting a 31-second approach on every 20-second retry made
        # a perfectly valid turn impossible forever.
        if distance is not None and action not in ("go_straight", "keep_lane"):
            completion += float(distance)
        # v49: a turn the car is already inside (instruction given mid-intersection) is not an unrequested one.
        underway = scene.locate(state)
        if underway and scene.nodes[underway[0]].kind == 'connector' and underway[1] > .5:
            route['underway_turn'] = underway[0]
        moved = None
        if stop and action in ("pull_over", "park"):
            completion, moved = clear_of_junctions(scene, route, completion, state.get("speed", 0))
        if stop:
            route = trim(route, completion)
        validate_intent(route, action, route.get('authorized_maneuver'))
        return result(
            status="ready",
            route=route,
            maneuver_start_m=begin,
            completion_m=min(completion, route["length"]),
            stop_at_end=stop,
            route_source=tag,
            approach_seconds=begin / target,
            task_steps=route.get('task_steps'),
            reason=(('Replan this junction from the current pose to the requested exit. ' if route.get('junction_replan') else '')
                    + (f'This lane only continues as a {route["lane_exit"].replace("_"," ")}; follow that mapped turn first, then count the distance. '
                       if route.get('lane_exit') else '')
                    + ((f'Late merge across {route["late_merge"]["lanes"]} lane(s) into the adjacent lane\'s mapped path'
                        + (' (this lane has no mapped link for it here). ' if route['late_merge']['connector'] else ', continuing into the junction because there is no room before it. '))
                       if route.get('late_merge') else '')
                    + ((f'Planned detour: {route["task_goal"]["turns"]} turn(s) and {len(route["preparations"])} lane change(s) to reach the road this instruction is about. ')
                       if (route.get('task_goal') or {}).get('kind') == 'detour' else '')
                    + ((f'Planned task: {len(route["preparations"])} adjacent lane change(s){", one turn to a road with a permitted U-turn" if route.get("approach_turns") else ""}, then U-turn from the innermost lane at the intersection. '
                        if action == 'u_turn' else
                        f'Planned task: {len(route["preparations"])} adjacent lane change(s), follow mapped lanes, then {action.replace("_"," ")} at the junction. ')
                       if route.get('task_goal') and route['task_goal'].get('kind') != 'detour' and not route.get('lane_exit') else '')
                    + (f'Prepare: {route["preparation"]["action"].replace("_"," ")} once before the junction. ' if route.get('preparation') else '')
                    + f'Continue {begin:.1f} m, then {action.replace("_"," ")}; follow the connected destination lane.'
                    + ((f" Timed to {jt['landmark']}: " + ('after the road has passed it.' if jt.get('role') == 'pass' else 'where the road reaches it.'))
                       if jt and jt.get('landmark') else '')
                    + (' The stop is moved past the intersection, not inside it.' if moved == 'past' else
                       ' The stop is moved before the intersection, not inside it.' if moved == 'before' else '')
                    + (' This is a continuous road bend, not a junction branch.'
                       if action == 'go_straight' and tag in scene.topology.by_connector and scene.topology.by_connector[tag].road_bend else '')),
            target_speed_mps=st.get("target_speed_mps"),
        )
    except ValueError as e:
        return waiting("Maneuver geometry rejected: " + str(e))
