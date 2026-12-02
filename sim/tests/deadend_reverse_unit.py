"""Dead-end reverse assist (v46 rule) still works when no merge is possible.

No current scene fixture needs it any more (v47 merges instead), so this checks the
fallback directly: merges disabled at a real dead end -> reverse assist, never
into an intersection or crosswalk; and never reverse away from a dead end.
"""
import json, pickle, sys
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
from engine.topology import RoadTopology
import engine.scene as sc, engine.planner as pl, engine.merge as merge, engine.safe_task as T
from engine.reversing import check_reverse_area

def load(n):
    s = pickle.loads((root/'tests/results' / f'scene{n}-safe.pkl').read_bytes())
    s.topology = RoadTopology(s.graph); s.forward = s.topology.forward
    sc.get_scene = pl.get_scene = lambda a, b='safe': s
    return s

def no_merge(*a, **k):
    raise ValueError('merges disabled for this unit check')

checks = []
s = load(6)
dead = dict(xy=[12.397, 911.951], heading=1.7738, speed=0, node_id='L63335', target_speed_mps=5.555556)
assert T.at_dead_end(s, dead)
real = (merge.late_merge, merge.straight_merge, T.straight_merge)
merge.late_merge = lambda *a, **k: None; merge.straight_merge = no_merge; T.straight_merge = no_merge
try:
    r = pl.plan(dict(scene=6, mode='safe', state=dead, stage=pl.stage('go_straight')))
finally:
    merge.late_merge, merge.straight_merge, T.straight_merge = real
back = r['phases'][0]['route']
checks.append(dict(name='dead end, no merge: reverse assist', passed=r['status'] == 'ready' and bool(r.get('reverse_assist'))
    and back.get('reverse') and check_reverse_area(s, back) is None, reverse_m=(r.get('reverse_assist') or {}).get('reverse_m')))
s = load(3)
start = dict(xy=[0, 0], heading=0, speed=0, target_speed_mps=5.555556)
r = pl.plan(dict(scene=3, mode='safe', state=start, stage=pl.stage('u_turn')))
checks.append(dict(name='not a dead end: no automatic reverse', passed=not T.at_dead_end(s, start) and not r.get('reverse_assist'),
    status=r['status']))
(root/'tests/results/deadend-reverse-unit.json').write_text(json.dumps(checks, indent=1))
print(json.dumps(checks))
assert all(c['passed'] for c in checks)
