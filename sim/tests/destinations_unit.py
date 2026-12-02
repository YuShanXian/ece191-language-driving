"""v52 destination list: the catalog the page shows, and a step that carries the id of the place chosen from it.

- the catalog: every place of the places file whose arrival lane is on this map, each once, with a position;
  `near` names a big place the entry sits in or beside, never the entry itself
- a chosen id means that place and no other, for every entry; an id that is not on the map is refused, not guessed
- planner: a list step plans the same route as the spoken name; of several places with one name, the chosen one is
  reached, not the nearest; the language policy leaves the step alone; the contract accepts the field
    python tests/destinations_unit.py   -> tests/results/destinations-unit.json
"""
import collections, json, math, pickle, sys, time
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
import engine.scene as S, engine.planner as P
from engine.topology import RoadTopology
from engine.normalize import normalize
from engine.contract import validate_stage
from engine.test_starts import start as test_start
from engine import places as PL, destinations as D
cache = root / 'tests/results/scene1-safe.pkl'
t0 = time.perf_counter()
if cache.exists():
    scene = pickle.loads(cache.read_bytes()); scene.topology = RoadTopology(scene.graph); scene.forward = scene.topology.forward
    S.get_scene = P.get_scene = lambda number, mode='safe': scene
else:
    scene = S.get_scene(1, 'safe')
loaded = round(time.perf_counter() - t0, 1)

cases = []
def case(name, ok, **info):
    cases.append(dict(name=name, passed=bool(ok), **info)); print(('PASS ' if ok else 'FAIL ') + name, json.dumps(info, ensure_ascii=False)[:300], flush=True)


def stage(place, **extra):
    """The step the page queues when a row of the destination list is clicked (web/destinations.js, destinationStage)."""
    return dict(action='navigate_to', source_clause=f'Take me to {place["name"]}.', trigger='now', trigger_text='', trigger_value=None,
                target_text='', lane_reference='none', lane_number=None, completion_text='', constraints=[], travel_distance_m=None,
                stop_at_end=False, target_speed_mps=None, place_text=place['name'], place_role='destination', place_id=place['id'],
                notes=['Chosen from the destination list.'], **extra)


idx = PL.index()
listed = PL.catalog(scene)
strip = dict(test_start(scene, 'strip'), target_speed_mps=8)
ask = lambda st, state=strip: P.plan(dict(scene=1, mode='safe', state=state, stage=st, remaining=20, elapsed=0))

# ---- the catalog
reachable = [p for p in idx['places'] if any(a['lane'] in scene.nodes for a in p['arrivals'])]
# The same place held twice by OpenStreetMap (same name, same spot, same arrival lanes) is one row of the list.
same_place = lambda p: (p['name'], tuple(round(v, 1) for v in p['center']), tuple(sorted((a['lane'], a['offset']) for a in p['arrivals'])))
distinct = {same_place(p) for p in reachable}
case('the catalog lists every place that has an arrival lane on this map, each once',
     len(listed) == len(distinct) > 500 and len({c['id'] for c in listed}) == len(listed)
     and {same_place(idx['by_id'][c['id']]) for c in listed} == distinct,
     listed=len(listed), places=len(idx['places']), doubles=len(reachable) - len(distinct))
case('every entry has a name, a kind and a position in this scene', all(c['name'] and c['kind'] and len(c['xy']) == 2 and all(map(math.isfinite, c['xy'])) for c in listed))
big = {PL.short_name(p['name']) for p in idx['places'] if p['kind'] in PL.LABEL_KINDS and p['area_m2'] >= 2000}
near = [c for c in listed if c.get('near')]
case('"near" names a big place, never the entry itself', near and all(c['near'] in big and c['near'] != PL.short_name(c['name']) for c in near),
     with_near=len(near), examples=[(c['name'], c['near']) for c in near[:4]])
again = PL.catalog(scene)
case('the catalog is built once per scene and comes back in the same order', again is listed and [c['name'].lower() for c in listed] == sorted(c['name'].lower() for c in listed))
repeated = {n: k for n, k in collections.Counter(c['name'] for c in listed).items() if k > 1}
apart = all(len({(c.get('near'), tuple(c['xy'])) for c in listed if c['name'] == n}) == k for n, k in repeated.items())
case('entries that share a name sit at different positions, so the list can tell them apart', apart, names=len(repeated), most=sorted(repeated.items(), key=lambda x: -x[1])[:4])

# ---- an id means that place
wrong = []
for c in listed:
    p = D._resolve(scene, strip, stage(c))
    if p['id'] != c['id'] or p['name'] != c['name'] or not p['arrivals'] or any(a['place_id'] != c['id'] for a in p['arrivals']):
        wrong.append(c['id'])
case('every entry of the list resolves to itself: its id, its name, only its own arrival lanes', not wrong, checked=len(listed), wrong=wrong[:5])
try:
    D._resolve(scene, strip, stage(dict(id='way/0', name='Treasure Island'))); refused = False
except ValueError as e:
    refused = 'not on this map' in str(e)
case('an id that is not in the places file is refused, even when the text beside it names a real place', refused)
r = ask(stage(dict(id='way/0', name='Treasure Island')))
case('... and the planner keeps that step in the queue with the reason', r['status'] == 'unsupported' and 'not on this map' in r['reason'], reason=r['reason'][:140])

# ---- the contract and the language policy
try:
    validate_stage(stage(listed[0])); accepted = True
except ValueError as e:
    accepted = str(e)
case('the contract accepts a step with place_id', accepted is True, detail=str(accepted))
try:
    validate_stage(dict(stage(listed[0]), place_id=7)); bad = False
except ValueError:
    bad = True
case('... and rejects a place_id that is not text', bad)
ti = next(c for c in listed if c['name'] == 'Treasure Island')
n = normalize(dict(stages=[stage(ti)]), single=True)['stages'][0]
case('the language policy leaves a list step as it is', n.get('place_id') == ti['id'] and n.get('place_text') == 'Treasure Island' and n.get('place_role') == 'destination'
     and not n.get('held_reason') and n['action'] == 'navigate_to', notes=n.get('notes'))

# ---- planner
spoken = normalize(dict(stages=[dict(stage(ti), place_id='', place_text='', notes=[], target_text='Treasure Island')]), single=True)['stages'][0]
spoken.pop('place_id')
by_text, by_id = ask(spoken), ask(stage(ti))
same = by_text['status'] == by_id['status'] == 'ready' and abs(by_text['route']['length'] - by_id['route']['length']) < .01 \
    and by_text['destination']['lane'] == by_id['destination']['lane']
case('"Treasure Island" from the list plans the same route as the spoken name', same and by_id['destination']['id'] == ti['id'] and by_id['route_source'] == 'destination',
     length=round(by_id.get('route', {}).get('length', 0), 1), reason=by_id.get('reason', '')[:160])
case('the note of the list step is shown with the plan', 'Chosen from the destination list.' in by_id.get('reason', ''))

# several places, one name: each id reaches its own place
name = max(repeated, key=repeated.get)
dist = lambda c: math.dist(c['xy'], strip['xy'])
twins, reached = sorted((c for c in listed if c['name'] == name), key=dist), []
for c in twins:
    r = ask(stage(c))
    if r['status'] == 'ready':
        reached.append((c['id'], r['destination']['id'], r['destination']['lane'], round(r['route']['length'])))
    if len(reached) == 3:
        break
case(f'of the {len(twins)} places called "{name}", a chosen one is reached and not simply the nearest',
     len(reached) >= 2 and all(a == b for a, b, _, _ in reached) and len({lane for _, _, lane, _ in reached}) >= 2, reached=reached)

out = root / 'tests/results/destinations-unit.json'
out.write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(dict(passed=all(c['passed'] for c in cases), cases=len(cases), failed=[c['name'] for c in cases if not c['passed']], scene_load_s=loaded)))
sys.exit(0 if all(c['passed'] for c in cases) else 1)
