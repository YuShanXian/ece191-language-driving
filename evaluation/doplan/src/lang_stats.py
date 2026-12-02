"""Language-only view of a set: would the demo queue and execute each instruction, judging from the parse alone?

usage: lang_stats.py <parses.jsonl> <set> [detail]
static_ok   every stage is a map action with nothing left unresolved (it can still be refused at run time by the map)
"""
import collections, json, sys
from common import EVAL
from plans import load_parses, plan_for, stage_class

def stage_issue(st, engine_rules):
    c = stage_class(st)
    if c != 'map': return c
    return engine_rules(st)

def v48_rules(st):
    """planner.py v48 pre-checks that do not depend on the pose."""
    a = st['action']; trig = st.get('trigger')
    junction = trig in ('intersection', 'traffic_light', 'stop_sign')
    if junction and a not in ('turn_left', 'turn_right', 'u_turn', 'go_straight', 'lane_change_left', 'lane_change_right', 'select_lane', 'pull_over', 'park') \
            and not (a == 'keep_lane' and st.get('travel_distance_m') is not None):
        return 'junction_timing_unsupported'
    here = {'here', 'right here', 'at this intersection', 'this intersection'}
    cons = [x for x in st.get('constraints') or [] if not (junction and x.strip().lower() in here)]
    if cons or st.get('target_text') or st.get('completion_text'):
        return 'text_left:' + ('target' if st.get('target_text') else 'completion' if st.get('completion_text') else 'constraint')
    if trig not in ('now', 'after_previous', 'intersection', 'traffic_light', 'stop_sign', 'elapsed_time'):
        return 'trigger:' + str(trig)
    return None

def v49_rules(st):
    """planner.py v49 pre-checks that do not depend on the pose."""
    a = st['action']; trig = st.get('trigger')
    junction = trig in ('intersection', 'traffic_light', 'stop_sign')
    if st.get('held_reason'):
        return 'place' if 'place' in st['held_reason'] or 'destination' in st['held_reason'] else 'text_left'
    here = {'here', 'right here', 'at this intersection', 'this intersection'}
    if [x for x in st.get('constraints') or [] if x.strip().lower() not in here] or st.get('target_text') or st.get('completion_text'):
        return 'text_left'
    if junction and a not in ('turn_left', 'turn_right', 'u_turn', 'go_straight', 'lane_change_left', 'lane_change_right', 'select_lane', 'pull_over', 'park',
                              'stop', 'hold_stopped') and not (a == 'keep_lane' and st.get('travel_distance_m') is not None):
        return 'junction_timing_unsupported'
    if trig not in ('now', 'after_previous', 'intersection', 'traffic_light', 'stop_sign', 'elapsed_time'):
        return 'trigger:' + str(trig)
    return None

import os
# EVAL_RULES=v48 scores a plan by what the v48 engine accepted (the baseline column of the report).
DEFAULT_RULES = v48_rules if os.environ.get('EVAL_RULES') == 'v48' else v49_rules

def classify(parse, rules=None):
    rules = rules or DEFAULT_RULES
    plan, gate = plan_for(parse)
    if gate: return gate, plan, []
    issues = [stage_issue(s, rules) for s in plan['stages']]
    return ('static_ok' if not any(issues) else 'stage_issue'), plan, issues

def main(parses_path, name, detail=False, rules=None):
    from common import SETS_FILE   # data/sets.json unless EVAL_SETS names another file (set G2)
    sets = json.loads(SETS_FILE.read_text(encoding='utf-8')); parses = load_parses(parses_path)
    rows = []
    for r in sets[name]:
        p = parses.get(r['text'])
        if p is None: continue
        kind, plan, issues = classify(p, rules)
        rows.append(dict(id=r['id'], text=r['text'], kind=kind, issues=issues, plan=plan))
    n = len(rows)
    print(name, 'instructions', n, {k: f'{v} ({v / n:.0%})' for k, v in collections.Counter(r['kind'] for r in rows).most_common()})
    print('  first blocking issue', dict(collections.Counter(next(i for i in r['issues'] if i) for r in rows if r['kind'] == 'stage_issue').most_common()))
    if detail:
        for r in rows:
            if r['kind'] != 'static_ok':
                st = [(s['action'], s['trigger'], s.get('target_text') or '', s.get('completion_text') or '', s.get('constraints') or '') for s in r['plan'].get('stages', [])]
                print(f"- [{r['kind'][:8]}] {r['text'][:100]} || {[i for i in r['issues'] if i]} {json.dumps(st)[:330] if r['kind']=='stage_issue' else json.dumps(r['plan'].get('unresolved_text'))[:330]}")
    return rows

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], len(sys.argv) > 3)
