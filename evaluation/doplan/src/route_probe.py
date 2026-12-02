"""How often does the checked route search reach a named place?  Real start poses x well-known places.

usage: route_probe.py <tag> <place> [<place> ...]   appends to results/route-probe-<tag>.jsonl (one line per start x place)
Starts: the first annotated pose of each local doPlan clip (11 poses spread over the map), at rest.
"""
import json, sys, time
from common import EVAL, scene
from match import load
from engine import places as P
from engine.safe_task import plan_task

def main(tag, names):
    s = scene(); sets = json.loads((EVAL / 'data/sets.json').read_text()); starts = {}
    for r in sets['G']:
        if r['clip'] not in starts:
            tr = load(r['clip']); i = min(r['start_frame'], tr['frames'] - 1)
            st = dict(xy=[tr['x'][i], tr['y'][i]], heading=tr['h'][i], speed=0.)
            if s.locate(st): starts[r['clip']] = st
    out = EVAL / f'results/route-probe-{tag}.jsonl'
    done = {(json.loads(l)['clip'], json.loads(l)['asked']) for l in out.read_text().splitlines()} if out.exists() else set()
    with open(out, 'a') as f:
        for clip, st in starts.items():
            for n in names:
                if (clip, n) in done: continue
                p = P.locate(s, st, P.match(n)); d = {}; t = time.perf_counter()
                found = plan_task(s, st, d, action='navigate_to', detour=True, destination={a['lane']: a['offset'] for a in p['arrivals']})
                goal = found[0]['task_goal'] if found else {}
                row = dict(clip=clip, asked=n, place=p['name'], straight_line_m=p['distance_m'], found=bool(found), seconds=round(time.perf_counter() - t, 2),
                           route_m=round(found[0]['length']) if found else None, turns=goal.get('turns'), lane_changes=goal.get('preparatory_lane_changes'),
                           uturn=bool(goal.get('uturn')), reason=None if found else d.get('reason'), time_limited=bool(d.get('time_limited')))
                f.write(json.dumps(row) + '\n'); f.flush()
                print(clip[11:19], n, 'found' if found else 'none', row['route_m'], row['seconds'], flush=True)

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
