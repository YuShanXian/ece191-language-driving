"""Set G -> planner cases: the real car's pose at the annotation's first frame + the plan the demo would queue.

usage: make_cases.py <parses.jsonl> <tag>  -> results/cases-<tag>.json
"""
import json, sys
import numpy as np
from common import EVAL, scene, eval_set
from match import load, lanes
from plans import load_parses, plan_for

def main(parses_path, tag):
    parses = load_parses(parses_path); tracks = {}; cases = []
    for r in eval_set():
        if r['clip'] not in tracks:
            tr = load(r['clip']); tr['_lanes'] = lanes(tr); tracks[r['clip']] = tr
        tr = tracks[r['clip']]; i0 = min(r['start_frame'], tr['frames'] - 1); i1 = min(r['end_frame'], tr['frames'] - 1)
        p = parses.get(r['text'])
        if p is None: continue
        plan, gate = plan_for(p)
        v = np.asarray(tr['v'][i0:i1 + 1]); moving = v[v > 2.]
        target = float(np.clip(np.median(moving) if len(moving) else 8., 5., 15.))
        key = tr['_lanes'][i0]
        cases.append(dict(id=r['id'], text=r['text'], gate=gate, start_on_map=key is not None,
                          state=dict(xy=[tr['x'][i0], tr['y'][i0]], heading=tr['h'][i0], speed=float(tr['v'][i0]), node_id=key,
                                     target_speed_mps=round(target, 2)),
                          stages=plan.get('stages', []), window_seconds=round(tr['t'][i1] - tr['t'][i0], 1)))
    (EVAL / f'results/cases-{tag}.json').write_text(json.dumps(cases, ensure_ascii=False))
    print('cases', len(cases), 'queued', sum(c['gate'] is None for c in cases), 'start off map', sum(not c['start_on_map'] for c in cases))

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
