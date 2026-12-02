"""Set G: does the real car's drive satisfy the parsed instruction?  (No planning involved.)

usage: eval_real.py <parses.jsonl> <tag>   -> results/real-<tag>.jsonl + summary printed
"""
import collections, json, sys
from pathlib import Path
from common import EVAL, eval_set
from match import load, lanes, events
from check import check
from plans import load_parses, plan_for, stage_class

def main(parses_path, tag):
    parses = load_parses(parses_path)
    tracks = {}; rows = []
    for r in eval_set():
        if r['clip'] not in tracks:
            tr = load(r['clip']); tr['_lanes'] = lanes(tr); tracks[r['clip']] = (tr, events(tr))
        tr, ev = tracks[r['clip']]
        row = dict(id=r['id'], clip=r['clip'], i0=r['start_frame'], i1=r['end_frame'], text=r['text'], referential=r['referential'])
        p = parses.get(r['text'])
        if p is None:
            row.update(verdict='no_parse'); rows.append(row); continue
        plan, gate = plan_for(p)
        row.update(gate=gate, stages=[dict(action=s['action'], trigger=s['trigger'], value=s.get('trigger_value'), lane=s.get('lane_reference'), lane_number=s.get('lane_number'), notes=s.get('notes'), held=s.get('held_reason'), place=s.get('place_text'), place_role=s.get('place_role'),
                                           dist=s.get('travel_distance_m'), cls=stage_class(s), trigger_text=s.get('trigger_text'),
                                           constraints=s.get('constraints')) for s in plan.get('stages', [])],
                   unresolved=plan.get('unresolved_text'))
        if not plan.get('stages'):
            row.update(verdict='held', check=None)
        else:
            c = check(plan['stages'], tr, r['start_frame'], min(r['end_frame'], tr['frames'] - 1), ev)
            row.update(verdict=c['verdict'], check=c['stages'], partial=c['partial'])
        rows.append(row)
    out = EVAL / f'results/real-{tag}.jsonl'
    out.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n', encoding='utf-8')
    print('annotations', len(rows))
    print('gate', dict(collections.Counter(str(r.get('gate')) for r in rows)))
    print('verdict', dict(collections.Counter(r['verdict'] for r in rows)))
    print('verdict when queued', dict(collections.Counter(r['verdict'] for r in rows if r.get('gate') is None)))
    g = [s for r in rows for s in (r.get('check') or []) if 'engine' in s and s.get('satisfied')]
    print('junction-referenced movements found in the drive', len(g), 'engine names the same intersection', sum(bool(s.get('grounded')) for s in g))
    return rows

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
