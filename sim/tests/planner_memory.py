"""v53: does the planner process grow with every trip to a place?

The planner (worker.py) lives as long as the service. Up to v52 every checked lane change of every search stayed in a
memo (safe_task._transition) and nothing dropped it: about 47 MB more with every trip to a place. v53 bounds the memo
(safe_task.TRANSITION_MEMO). This plans one trip to each key place from one standing start, in one process, and records
the process size (resident set, from /proc/self/status) after each. Nothing is driven. Linux (WSL) only.
    python tests/planner_memory.py [start]        -> tests/results/planner-memory.json
The check: over the second half of the trips the process grows by less than 100 MB, and it ends under 1 GB.
"""
import gc, json, pickle, sys, time
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
import engine.scene as S, engine.planner as P, engine.safe_task as T
from engine.topology import RoadTopology
from engine.test_starts import start as test_start
from engine import places as PL

def rss():
    with open('/proc/self/status') as f:
        return round(next(int(line.split()[1]) for line in f if line.startswith('VmRSS')) / 1024., 1)

scene = pickle.loads((root / 'tests/results' / 'scene1-safe.pkl').read_bytes())
scene.topology = RoadTopology(scene.graph); scene.forward = scene.topology.forward
S.get_scene = P.get_scene = lambda number, mode='safe': scene
name = sys.argv[1] if len(sys.argv) > 1 else 'strip'
state = dict(test_start(scene, name), target_speed_mps=8)
loaded, rows = rss(), []
for place in PL.labels(scene):
    stage = dict(action='navigate_to', source_clause=f"Take me to {place['full']}.", trigger='now', trigger_text='', trigger_value=None,
                 target_text='', lane_reference='none', lane_number=None, completion_text='', constraints=[], travel_distance_m=None,
                 stop_at_end=False, target_speed_mps=None, place_text=place['full'], place_role='destination', place_id=place['id'])
    started = time.perf_counter()
    answer = P.plan(dict(scene=1, mode='safe', state=state, stage=stage, remaining=20, elapsed=0))
    rows.append(dict(place=place['name'], status=answer['status'], seconds=round(time.perf_counter() - started, 2), rss_mb=rss(),
                     lane_changes_kept=len(scene.__dict__.get('task_transitions', {}))))
gc.collect()
half = len(rows) // 2
report = dict(start=name, trips=len(rows), found=sum(r['status'] == 'ready' for r in rows), memo_limit=T.TRANSITION_MEMO,
              rss_mb=dict(scene_loaded=loaded, after_first_trip=rows[0]['rss_mb'], after_half=rows[half - 1]['rss_mb'], at_the_end=rss(),
                          highest=max(r['rss_mb'] for r in rows)),
              most_lane_changes_kept=max(r['lane_changes_kept'] for r in rows), slowest_s=max(r['seconds'] for r in rows))
report['grew_over_the_second_half_mb'] = round(report['rss_mb']['at_the_end'] - report['rss_mb']['after_half'], 1)
report['passed'] = bool(report['grew_over_the_second_half_mb'] < 100 and report['rss_mb']['highest'] < 1000
                        and report['most_lane_changes_kept'] <= T.TRANSITION_MEMO)
report['rows'] = rows
(root / 'tests/results' / 'planner-memory.json').write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
print(json.dumps({k: v for k, v in report.items() if k != 'rows'}, ensure_ascii=False))
sys.exit(0 if report['passed'] else 1)
