"""Did a drive satisfy an instruction?  Parsed stages x observed events -> per-stage verdicts.

The drive can be the real car's (nuPlan log) or our planner's. Stages are checked in order; each satisfied stage
moves the cursor to where it was satisfied. Stages that need perception (other vehicles, signal colour, named
places) are 'uncheckable' on the map alone and do not move the cursor.

For a turn at a named intersection the record keeps both where the drive turned and which intersection the
engine's own rule (junction_index.resolve) names from the pose where the stage became active, so grounding
rules can be compared without re-running anything.
"""
import math
import numpy as np
from common import scene
from match import events, lane_info, junction

TURN = {'turn_left', 'turn_right', 'u_turn'}
NEEDS_PERCEPTION = {'follow_vehicle', 'yield', 'overtake', 'navigate_to'}
SLACK_BEFORE, SLACK_AFTER = 10, 25   # frames (2 s, 5 s)
KIND = {'traffic_light': 'light', 'stop_sign': 'stop', 'intersection': 'intersection'}


def kind_ok(e, kind):
    return e['counted'] and (kind == 'intersection' or (kind == 'light' and e['jtype'] == 1) or (kind == 'stop' and e['jtype'] == 2))


def turn_possible(e, action):
    """Could a car on this approach road make this movement at this intersection (per the map)?"""
    s = scene()
    if not e.get('source'):
        return None
    group = s.graph.lane_groups.get(s.nodes[e['source']].lane_group, [])
    return any(m.action == action and not m.road_bend and junction(m.connector) == e['fid']
               for lane in group for m in s.topology.by_lane.get(lane.key, []))


def state_at(tr, i, key=None):
    return dict(xy=[tr['x'][i], tr['y'][i]], heading=tr['h'][i], speed=tr['v'][i], node_id=key)


def engine_target(tr, i, stage):
    from engine.junction_index import resolve
    keys = tr['_lanes']
    try:
        t = resolve(scene(), state_at(tr, i, keys[i]), stage)
        return dict(fid=t['fid'], ordinal=t.get('ordinal'), mode=t.get('mode'), entry_m=round(t.get('entry_m', 0), 1)) if t else None
    except ValueError as e:
        return dict(error=str(e))
    except Exception as e:  # locate failures etc.
        return dict(error=f'{type(e).__name__}: {e}')


def place_check(st, tr, cursor, hi, ev, keys):
    """Did the drive stop at the place this stage names?  Uses the engine's own place index and arrival lanes."""
    from engine import places as P
    ref = P.match(st['place_text'])
    if not ref:
        return dict(checkable=False, why='place not on the map')
    try:
        p = P.locate(scene(), state_at(tr, cursor, keys[cursor]), ref)
    except Exception as e:
        return dict(checkable=False, why=f'place not located: {e}')
    stops = [e for e in ev if e['type'] == 'stop' and e['i_end'] >= cursor]
    v = np.asarray(tr['v'])
    spots = [e['i'] for e in stops]
    if not spots and hi >= cursor and float(v[hi]) < 1.:
        spots = [hi]                                  # the drive ends rolling to a stop
    best = None
    for i in spots:
        xy = (tr['x'][i], tr['y'][i])
        d = min(math.dist(xy, a['xy']) for a in p['arrivals'])
        on = keys[i] in {a['lane'] for a in p['arrivals']}
        if best is None or (on, -d) > (best[1], -best[2]):
            best = (i, on, d, xy)
    if best is None:
        return dict(satisfied=False, why='never stopped', place=p['name'])
    i, on, d, xy = best
    return dict(satisfied=bool(on or d <= 25.), at=max(i, cursor), place=p['name'], on_arrival_lane=bool(on), arrival_error_m=round(d, 1),
                at_xy=[round(xy[0], 1), round(xy[1], 1)], why=None if (on or d <= 25.) else f'stopped {d:.0f} m from the nearest arrival point of {p["name"]}')


def check(stages, tr, i0, i1, all_events=None):
    ev = all_events if all_events is not None else events(tr)
    lo, hi = i0 - SLACK_BEFORE, min(len(tr['x']) - 1, i1 + SLACK_AFTER)
    ev = [e for e in ev if e.get('i_end', e['i']) >= lo and e['i'] <= hi]
    keys = tr['_lanes']; v = np.asarray(tr['v'])
    cursor = max(0, i0); out = []
    after = lambda e: e.get('i_end', e['i']) >= cursor - (SLACK_BEFORE if cursor == i0 else 0)
    for st in stages:
        a = st['action']; trig = st.get('trigger'); rec = dict(action=a, trigger=trig, value=st.get('trigger_value'), checkable=True, satisfied=False, at=None)
        out.append(rec)
        if st.get('place_text') and st.get('place_role') == 'destination':
            # v50: the drive ends at the named place - a stop on one of its arrival lanes, or within 25 m of an arrival point.
            rec.update(place_check(st, tr, cursor, hi, ev, keys))
            if rec['satisfied']: cursor = rec['at']
            continue
        if trig == 'object_event' or a in NEEDS_PERCEPTION or a in ('unsupported', 'cancel'):
            rec.update(checkable=False, why='needs perception' if a != 'unsupported' else 'unsupported'); continue
        junctions = [e for e in ev if e['type'] == 'junction' and after(e)]
        if a in TURN or (a == 'go_straight' and trig in KIND):
            kind = KIND.get(trig)
            real = [e for e in junctions if not e['road_bend'] or e['action'] == a]
            hit = next((e for e in real if e['action'] == a and (a != 'go_straight' or kind_ok(e, kind))), None)
            if kind:
                passed = [e for e in junctions if kind_ok(e, kind) and (hit is None or e['i'] <= hit['i'])]
                rec['passed'] = [dict(fid=e['fid'], jtype=e['jtype'], action=e['action'], possible=turn_possible(e, a)) for e in passed]
                rec['engine'] = engine_target(tr, cursor, st)
                if hit is not None:
                    rec['actual'] = dict(fid=hit['fid'], jtype=hit['jtype'], kind_ok=kind_ok(hit, kind), nth=len(passed) if kind_ok(hit, kind) else None)
                    eng = rec['engine'] or {}
                    if eng.get('mode') == 'after':
                        # "the first left after the stop sign": the named one is passed, then the movement happens later.
                        before = [e for e in junctions if e['i'] < hit['i']]
                        named = next((n for n, e in enumerate(before) if e['fid'] == eng.get('fid')), None)
                        inside = eng.get('entry_m', 1) <= 0
                        later = before[named + 1:] if named is not None else before if inside else None
                        rec['grounded'] = later is not None and not any(turn_possible(e, a) for e in later)
                    else:
                        rec['grounded'] = eng.get('fid') == hit['fid']
            if hit is not None:
                rec.update(satisfied=True, at=hit['i_end'], fid=hit['fid']); cursor = hit['i_end']
            else:
                rec['why'] = 'no such movement in the window'
                rec['seen'] = [e['action'] for e in real][:8]
        elif a in ('go_straight', 'keep_lane', 'continuous_drive', 'resume'):
            # Keeps to the road: the next real intersection is not a turn (or there is none), and the car moves.
            real = [e for e in junctions if e['counted'] and not e['road_bend']]
            moving = bool((v[cursor:hi + 1] > 1.).any())
            dist = st.get('travel_distance_m')
            if dist:
                d = np.r_[0, np.cumsum(np.hypot(np.diff(tr['x'][cursor:hi + 1]), np.diff(tr['y'][cursor:hi + 1])))]
                ok = d[-1] >= .8 * dist
                rec.update(satisfied=bool(ok), travelled=round(float(d[-1]), 1))
                if ok: cursor = cursor + int(np.searchsorted(d, .8 * dist))
            else:
                first = real[0] if real else None
                ok = moving and (first is None or first['action'] == 'go_straight')
                rec.update(satisfied=bool(ok), first=first['action'] if first else None)
                if not ok: rec['why'] = 'not moving' if not moving else f"next intersection was a {first['action']}"
        elif a in ('lane_change_left', 'lane_change_right') or (a == 'select_lane' and st.get('lane_reference') in ('relative_left', 'relative_right')):
            d = 'left' if a.endswith('left') or st.get('lane_reference') == 'relative_left' else 'right'
            changes = [e for e in ev if e['type'] == 'lane_change' and e['i'] >= cursor - (SLACK_BEFORE if cursor == i0 else 0)]
            hit = next((e for e in changes if e['direction'] == d), None)
            if hit:
                rec.update(satisfied=True, at=hit['i']); cursor = hit['i']
            else:
                rec.update(why='no lane change that way', seen=[e['direction'] for e in changes])
        elif a == 'select_lane':
            ref = st.get('lane_reference'); num = st.get('lane_number')
            side = 'from_right' if ref == 'rightmost' else 'from_left' if ref == 'leftmost' else None
            want = (num - 1) if num and ref in ('rightmost', 'leftmost') else 0
            hit = None
            for i in range(cursor, hi + 1):
                k = keys[i]
                if k and scene().nodes[k].kind == 'lane' and side and lane_info(k)[side] == want:
                    hit = i; break
            changes = [e for e in ev if e['type'] == 'lane_change' and e['i'] >= cursor - (SLACK_BEFORE if cursor == i0 else 0)]
            if side is None:
                rec.update(checkable=False, why='lane not specified')
            elif hit is not None:
                rec.update(satisfied=True, at=hit, already=hit == cursor); cursor = hit
            else:
                # Lane counts change along a road (pockets appear), so also accept the move the reference implies:
                # from the lane the car is in when the stage starts, which way is the requested lane?
                start = next((keys[i] for i in range(cursor, hi + 1) if keys[i] and scene().nodes[keys[i]].kind == 'lane'), None)
                need = None
                if start is not None:
                    delta = lane_info(start)[side] - want     # >0: move toward that side
                    need = None if delta == 0 else ('right' if (side == 'from_right') == (delta > 0) else 'left')
                move = next((e for e in changes if e['direction'] == need), None) if need else None
                if move is not None:
                    rec.update(satisfied=True, at=move['i'], by='lane change toward it'); cursor = move['i']
                else:
                    rec.update(why='never in that lane', seen=[e['direction'] for e in changes], needed=need)
        elif a in ('stop', 'hold_stopped', 'emergency_stop', 'pull_over', 'park'):
            stops = [e for e in ev if e['type'] == 'stop' and e['i_end'] >= cursor]
            hit = stops[0] if stops else None
            brief = None
            if hit is None:
                idx = np.where(v[cursor:hi + 1] < .5)[0]
                brief = cursor + int(idx[0]) if len(idx) else None
            where = hit['i'] if hit else brief
            if where is None:
                rec.update(why='never stopped', min_speed=round(float(v[cursor:hi + 1].min()), 1) if hi >= cursor else None)
            else:
                k = keys[where]; rec.update(satisfied=True, at=max(where, cursor), brief=hit is None)
                if trig in KIND:
                    # where the stop is relative to the next intersection of the kind named
                    nxt = next((e for e in ev if e['type'] == 'junction' and e['i'] >= where and kind_ok(e, KIND[trig])), None)
                    if nxt is not None:
                        d = float(np.hypot(np.diff(tr['x'][where:nxt['i'] + 1]), np.diff(tr['y'][where:nxt['i'] + 1])).sum())
                        rec['to_junction_m'] = round(d, 1); rec['fid'] = nxt['fid']
                        rec['engine'] = engine_target(tr, cursor, st)
                        rec['grounded'] = (rec['engine'] or {}).get('fid') == nxt['fid']
                if a in ('pull_over', 'park'):
                    rec['curb'] = k is None or (scene().nodes[k].kind == 'lane' and lane_info(k)['from_right'] == 0)
                cursor = max(where, cursor)
        elif a in ('slow_down', 'speed_up', 'set_speed'):
            before = float(v[max(0, cursor - 15):cursor + 1].mean()); seg = v[cursor:min(hi, cursor + 75) + 1]
            ok = (seg.min() <= .8 * before) if a == 'slow_down' else (seg.max() >= 1.2 * before + .5) if a == 'speed_up' else None
            if ok is None: rec.update(checkable=False, why='speed target not checked')
            else: rec.update(satisfied=bool(ok), before=round(before, 1))
        elif a in ('reverse', 'reverse_continuous'):
            rec.update(checkable=False, why='reverse not read from the log')
        else:
            rec.update(checkable=False, why='not checked')
    checkable = [r for r in out if r['checkable']]
    verdict = 'uncheckable' if not checkable else 'consistent' if all(r['satisfied'] for r in checkable) else 'inconsistent'
    return dict(verdict=verdict, stages=out, partial=bool(checkable) and len(checkable) < len(out))
