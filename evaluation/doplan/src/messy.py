"""Does a messy rewrite of an instruction give the same plan as the clean one?

usage: messy.py <data/messy-sets.json> <parses-messy.jsonl> <parses-clean.jsonl> [detail]
For each kind of rewrite (LOWER: no capitals or punctuation, TYPO: one or two misspelt words, CHATTY: spoken filler
around the request) and each instruction: the plan the demo would queue for the rewrite vs for the original.
  same plan    every step agrees on action, timing (kind and count of intersection; "now" and "after the previous
               step" are the same thing to the queue), lane, distance, stop flag,
               the place it names (as resolved on the map) and whether it is held
Also writes results/parses/parses-messy-<kind>-haiku.jsonl keyed by the ORIGINAL text, so run.sh and lang_stats.py
can score the rewrites with the usual tools.
"""
import collections, json, sys
from pathlib import Path
from common import EVAL
from plans import load_parses, plan_for
import lang_stats

def place_key(text):
    from engine import places as P
    r = P.match(text or '')
    return None if r is None else (r['how'], tuple(sorted(r.get('ids', ()))) or r.get('label'))

def signature(plan, gate):
    steps = []
    for s in plan.get('stages', []):
        junction = s.get('trigger') in ('intersection', 'traffic_light', 'stop_sign')
        # "now" and "after_previous" are one thing to the queue (steps run in order), so they are not a difference
        steps.append((s['action'], 'next' if s.get('trigger') in ('now', 'after_previous') else s.get('trigger'), s.get('trigger_value') if junction else None,
                      s.get('lane_reference') if s['action'] in ('select_lane', 'lane_change_left', 'lane_change_right') else None,
                      s.get('lane_number') if s['action'] == 'select_lane' else None,
                      s.get('travel_distance_m'), bool(s.get('stop_at_end')), s.get('target_speed_mps'),
                      s.get('place_role'), place_key(s.get('place_text')) if s.get('place_text') else None, bool(s.get('held_reason'))))
    return (gate, tuple(steps))

def main(sets_path, messy_path, clean_path, detail=False):
    sets = json.loads(Path(sets_path).read_text(encoding='utf-8')); messy = load_parses(messy_path); clean = load_parses(clean_path)
    for kind, rows in sets.items():
        out, n, same, ok_clean, ok_messy, both_ok, diffs, missing = [], 0, 0, 0, 0, 0, [], 0
        by_set = collections.defaultdict(lambda: [0, 0, 0, 0])
        for r in rows:
            c, m = clean.get(r['orig']), messy.get(r['text'])
            if c is None or m is None:
                missing += 1; continue
            out.append(dict(m, text=r['orig'], messy_text=r['text']))
            if r['text'] == r['orig']:
                continue                      # the rewrite changed nothing (already lower case, no punctuation)
            n += 1
            kc, pc, _ = lang_stats.classify(c); km, pm, _ = lang_stats.classify(m)
            gc = None if kc in ('static_ok', 'stage_issue') else kc; gm = None if km in ('static_ok', 'stage_issue') else km
            eq = signature(pc, gc) == signature(pm, gm)
            same += eq; ok_clean += kc == 'static_ok'; ok_messy += km == 'static_ok'; both_ok += kc == 'static_ok' and km == 'static_ok'
            by_set[r['set']][0] += 1; by_set[r['set']][1] += eq; by_set[r['set']][2] += kc == 'static_ok'; by_set[r['set']][3] += km == 'static_ok'
            if not eq:
                diffs.append((r['set'], r['orig'], r['text'], [(s['action'], s.get('trigger'), s.get('place_text') or '', (s.get('held_reason') or '')[:30]) for s in pc.get('stages', [])],
                              [(s['action'], s.get('trigger'), s.get('place_text') or '', (s.get('held_reason') or '')[:30]) for s in pm.get('stages', [])], kc, km))
        (EVAL / f'results/parses/parses-messy-{kind.lower()}-haiku.jsonl').write_text('\n'.join(json.dumps(x, ensure_ascii=False) for x in out) + '\n', encoding='utf-8')
        print(f'{kind}: rewritten {n} (missing parses {missing}) | same plan {same} ({same / max(1, n):.0%}) | passes text-only checks: clean {ok_clean}, rewritten {ok_messy}, both {both_ok}'
              f' | by set (same plan; passes checks clean -> rewritten) ' + ', '.join(f'{k} {v[1]}/{v[0]}; {v[2]} -> {v[3]}' for k, v in by_set.items()))
        if detail:
            for d in diffs[:int(detail) if str(detail).isdigit() else 12]:
                print(f'   [{d[0]}] {d[1][:70]!r} -> {d[2][:80]!r}\n        clean {d[5]} {json.dumps(d[3])[:230]}\n        messy {d[6]} {json.dumps(d[4])[:230]}')

if __name__ == '__main__':
    main(*sys.argv[1:4], detail=sys.argv[4] if len(sys.argv) > 4 else False)
