"""v50 named places: the place index, which phrase names which place, what the place does in a step, and the planner.

- the index: every arrival lane exists on the map, is long enough to stop on, and there are places to go to
- names as passengers say them (doPlan wording, misspellings, "this hotel", "the front entrance"); ordinary words are not places
- the role of a place in a step: destination, the place a turn leads into, a landmark passed, where the car comes from
- arrival points against the real pick-up/drop-off stops in the local nuPlan logs (scenario tag on_pickup_dropoff)
- planner: a route to a place ends on one of its arrival lanes; already there; unknown place; landmark timing; turn into
    python tests/places_unit.py   -> tests/results/places-unit.json
"""
import os, re
import json, math, pickle, sys
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
import engine.scene as S, engine.planner as P
from engine.topology import RoadTopology
from engine.normalize import normalize
from engine import places as PL
cache = root / 'tests/results/scene1-safe.pkl'
if cache.exists():
    scene = pickle.loads(cache.read_bytes()); scene.topology = RoadTopology(scene.graph); scene.forward = scene.topology.forward
    S.get_scene = P.get_scene = lambda number, mode='safe': scene
else:
    scene = S.get_scene(1, 'safe')

cases = []
def case(name, ok, **info):
    cases.append(dict(name=name, passed=bool(ok), **info))

# ---- the index
idx = PL.index()
lanes = [a['lane'] for p in idx['places'] for a in p['arrivals']]
case('the places file loads and is for this map', len(idx['places']) > 500 and PL.usable(scene), places=len(idx['places']))
case('every arrival lane is a mapped lane at least 8 m long',
     all(k in scene.nodes and scene.nodes[k].kind == 'lane' and scene.nodes[k].baseline.length >= 8 for k in lanes), arrival_lanes=len(set(lanes)))
case('every arrival offset lies on its lane', all(0 <= a['offset'] <= scene.nodes[a['lane']].baseline.length for p in idx['places'] for a in p['arrivals']))

# ---- which phrase names which place
def names(text):
    r = PL.match(text)
    return None if r is None else (r['how'], sorted({idx['by_id'][i]['name'] for i in r.get('ids', ())}) or r.get('label'))
expect = {
    'the Luxor': ('name', ['Luxor Las Vegas']), 'Luxor Las Vegas': ('name', ['Luxor Las Vegas']), 'the Luxor entrance': ('name', ['Luxor Las Vegas']),
    'the entrance of the Luxor': ('name', ['Luxor Las Vegas']), 'Luxor drop off': ('name', ['Luxor Las Vegas']), 'the luxer': ('name', ['Luxor Las Vegas']),
    'the Paris hotel': ('name', ['Paris Las Vegas']), 'paris las vegas entrance': ('name', ['Paris Las Vegas']),
    'ceasars palace': ('name', ['Caesars Palace Complex', 'Caesars Palace Hotel and Casino']), 'the tour center': ('name', ['Tour Center']),
    'At the Arte Museum': ('name', ['Arte Museum Las Vegas']), 'veer towers': ('name', ['Veer Towers East', 'Veer Towers West']),
    'Bellagio': ('name', ['Bellagio']), 'the venetian': ('name', ['The Venetian Las Vegas']),
    'this hotel': ('kind', 'hotel'), 'the hotel driveway': ('kind', 'hotel'), 'the parking garage': ('kind', 'parking garage'),
    'the gas station': ('kind', 'gas station'), 'the building': ('kind', 'building'), 'the buildings drop off zone': ('kind', 'building'),
    'the building on the right': ('kind', 'building'),
    'the front entrance': ('arrival', 'front entrance'), 'at the front': ('arrival', 'front'), 'the front doors': ('arrival', 'front doors'),
    'the drop off zones': ('arrival', 'drop off zones'), 'the center of the entrance': ('arrival', 'entrance'), 'the enterence': ('arrival', 'enterence'),
    # not places on this map, or not places at all
    'the exit': None, 'the crosswalk': None, 'the roundabout': None, 'this sign': None, 'the water': None, 'the bridge': None, 'the strip': None,
    'the park': None, 'the driveway': None, 'the gate': None, 'the light': None, 'the curb': None, 'the Goodwill': None, 'Dry Dock Plaza Park': None,
    'the Washington Monument': None, 'the Envoy Hotel': None, 'the westbound road next to Luxor Las Vegas': None, 'the diamond seven star': None,
    'the airport': None, 'let passenger out': None, 'the pharmacy': None, 'the chapel': None, 'the corner': None,
    "Harrah's": ('name', ["Harrah's Las Vegas", "Harrah's Las Vegas Hotel & Casino"]), 'harrahs': ('name', ["Harrah's Las Vegas", "Harrah's Las Vegas Hotel & Casino"]),
    "the Luxor's entrance": ('name', ['Luxor Las Vegas']), 'new york new york': ('name', ['New York New York Hotel and Casino']),
    'mgm': ('name', ['Hotel MGM Grand Las Vegas', 'MGM Grand']), 'caesars': ('name', ['Caesars Palace Complex', 'Caesars Palace Hotel and Casino', 'Caesars Palace Poker Room']),
    'mcdonalds': ('name', ["McDonald's"]), 'starbucks': ('name', ['Starbucks']),
    # Chinese wording: a short table of names for the big resorts, kinds of place, the arrival side
    '卢克索酒店': ('name', ['Luxor Las Vegas']), '卢克索': ('name', ['Luxor Las Vegas']), '百乐宫酒店门口': ('name', ['Bellagio']), '威尼斯人': ('name', ['The Venetian Las Vegas']),
    '过了金银岛之后': ('name', ['Treasure Island', 'Treasure Island Hotel and Casino']), '这家酒店': ('kind', 'hotel'), '酒店门口': ('kind', 'hotel'),
    '最近的加油站': ('kind', 'gas station'), '门口': ('arrival', 'entrance'), '正门': ('arrival', 'front entrance'), '故宫': None, '这里': None, '右边': None,
}
wrong = {t: names(t) for t, want in expect.items() if names(t) != want}
case('phrases and the places they name', not wrong, wrong=wrong, checked=len(expect))
# ---- v51: typing slips
slips = {'the Lxor': 'Luxor Las Vegas', 'the Luxr': 'Luxor Las Vegas', 'Bellaggio': 'Bellagio', 'the Venitian': 'The Venetian Las Vegas',
         'tresure island': 'Treasure Island', 'Ceasars Palce': 'Caesars Palace Hotel and Casino', 'mandaly bay': 'Mandalay Bay', 'Exclibur': 'Excalibur Hotel'}
wrong = {t: names(t) for t, want in slips.items() if not (names(t) and names(t)[0] == 'name' and want in names(t)[1])}
case('a misspelt name is the place', not wrong, wrong=wrong, checked=len(slips))
words = {'the frnt entrance': ('arrival', 'front entrance'), 'the frront doors': ('arrival', 'front doors'), 'the drop off znoe': ('arrival', 'drop off zone'),
         'the hotle': ('kind', 'hotel'), 'the garge': ('kind', 'garage'),
         # a real word is never a slip
         'the hostel': None, 'the stoop': None, 'the pairs': None, 'the parks': None, 'the garbage': None, 'the font': None}
wrong = {t: names(t) for t, want in words.items() if names(t) != want}
case('a slip in an arrival or kind word is read; a real word is left alone', not wrong, wrong=wrong, checked=len(words))
respelt = {'the stop sgin': 'the stop sign', 'the rigth lane': 'the right lane', 'the cubr': 'the curb', 'at the trafic light': 'at the traffic light',
           'the stoop': 'the stoop', 'sing': 'sing', 'the Lxor': 'the Lxor', 'the hostel': 'the hostel', 'Go to the Luxor.': 'Go to the Luxor.'}
wrong = {t: PL.respell(t) for t, want in respelt.items() if PL.respell(t) != want}
case('slips of the words the engine reads are put right; names and other words are not touched', not wrong, wrong=wrong, checked=len(respelt))
# Optional: a JSON-lines file with a "text" field per doPlan instruction. The doPlan texts are not in this repository.
real = Path(os.environ.get('ECE191_DOPLAN_TEXTS') or root / 'tests/results/doplan-texts.jsonl')
if real.exists():
    texts = {json.loads(l)['text'] for l in real.read_text(encoding='utf-8').splitlines() if l.strip()}
    changed = sorted({a.lower() for t in texts for a, b in zip(re.findall(r'[A-Za-z]+', t), re.findall(r'[A-Za-z]+', PL.respell(t))) if a.lower() != b.lower()})
    case("on the real doPlan instructions the only words changed are the annotators' own typing slips",
         set(changed) <= {'intersectio', 'inersection', 'intersecction', 'bulidings', 'righ', 'riight'}, instructions=len(texts), changed=changed)
case('"this hotel" is one right here; "the nearest gas station" may be anywhere on the map',
     not PL.match('this hotel').get('anywhere') and PL.match('the nearest gas station').get('anywhere') and PL.match('最近的加油站').get('anywhere'))

# ---- the names printed on the map
shown = PL.labels(scene)
unknown = []
for x in shown:
    r = PL.match('the ' + x['name']) or PL.match(x['name'])
    if not r or r['how'] != 'name' or not any(PL.short_name(idx['by_id'][i]['name']) == x['name'] for i in r['ids']):
        unknown.append(x['name'])
case('the map prints the big places, each once', 30 <= len(shown) <= 60 and len({x['name'] for x in shown}) == len(shown)
     and {'Luxor', 'MGM Grand', 'Bellagio', 'Caesars Palace', 'The Venetian', 'Treasure Island'} <= {x['name'] for x in shown}, labels=len(shown))
case('every name printed on the map is a name the car understands', not unknown, unknown=unknown)

# ---- what the place does in the step
roles = [
    ('pull_over', 'Let me out in front of the Luxor.', 'the Luxor', 'target_text', 'destination'),
    ('navigate_to', 'Go to Paris Las Vegas, and prepare to exit immediately using the left lane', 'Paris Las Vegas', 'target_text', 'destination'),
    ('turn_left', 'Make a left turn into the Luxor Las Vegas', 'the Luxor Las Vegas', 'target_text', 'into'),
    ('turn_right', 'make the right turn into wynn las vegas', 'wynn las vegas', 'target_text', 'into'),
    ('turn_left', 'Take a left to exit Paris Las Vegas', 'Paris Las Vegas', 'target_text', 'origin'),
    ('lane_change_right', 'switch to the right lane when you pass the tour center', 'when you pass the tour center', 'trigger', 'pass'),
    ('turn_right', 'After passing the Excalibur, make the next right', 'after passing the Excalibur', 'trigger', 'pass'),
    ('lane_change_right', 'At the Arte Museum switch 1 lane to the right', 'Arte Museum', 'target_text', 'at'),
    ('turn_left', 'turn left Luxor', 'Luxor', 'target_text', None),
    ('slow_down', 'slow down near the Luxor', 'the Luxor', 'target_text', None),
    ('pull_over', '在卢克索酒店门口让我下车', '卢克索酒店门口', 'target_text', 'destination'),
    ('turn_left', '左转进入卢克索酒店', '卢克索酒店', 'target_text', 'into'),
    ('lane_change_right', '过了金银岛之后变到右车道', '过了金银岛之后', 'trigger', 'pass'),
    ('turn_right', '在威尼斯人那里右转', '威尼斯人', 'target_text', 'at'),
    ('turn_left', '左转离开巴黎酒店', '巴黎酒店', 'target_text', 'origin'),
]
wrong = [(a, c, PL.role(a, c, t, f)) for a, c, t, f, want in roles if PL.role(a, c, t, f) != want]
case('the role of a place in its step', not wrong, wrong=wrong, checked=len(roles))

# ---- arrival points against real pick-up/drop-off stops (nuPlan logs in data/nuplan/db, tag on_pickup_dropoff, stopped 20 s or more).
# These are the three such stops with no street between the stop and a named building. A fourth (687.7, 3332.6) is across a
# street from the nearest named building, Fashion Show Mall, and says nothing about the mall.
real = {'Aria Resort & Casino': (-196.0, 1127.9), 'Paris Las Vegas': (155.5, 1583.9), 'Luxor Las Vegas': (-228.2, -28.7)}
gaps = {}
for name, xy in real.items():
    p = PL.locate(scene, dict(xy=list(xy), heading=0., speed=0.), PL.match(name))
    gaps[name] = round(min(math.dist(xy, a['xy']) for a in p['arrivals'] if a['place'] == name), 1)
case('real pick-up/drop-off stops lie at the arrival points (all three within 15 m)', max(gaps.values()) <= 15, metres_from_nearest_arrival_point=gaps)
own = lambda name: {a['lane'] for p in idx['places'] if p['name'] == name for a in p['arrivals']}
case('the forecourt across the boulevard is not this resort\'s arrival lane', not own('The Venetian Las Vegas') & own('Treasure Island')
     and not own('The Palazzo') & own('Treasure Island'), venetian=sorted(own('The Venetian Las Vegas')))

# ---- planner
def st(action, clause, **kw):
    s = P.stage(action); s.update(source_clause=clause, **kw)
    return normalize(dict(status='parsed', stages=[s], unresolved_text=[], explanation=''))['stages'][0]
def plan(state, stage):
    return P.plan(dict(scene=1, mode='safe', state=state, stage=stage))
def arrival_lanes(name):
    return {a['lane'] for i in PL.match(name)['ids'] for a in idx['by_id'][i]['arrivals']}
origin = dict(xy=[0, 0], heading=0, speed=0, target_speed_mps=8)
forecourt = dict(xy=[-170.087, 10.269], heading=3.097, speed=1.191, node_id='L63401', target_speed_mps=5.)      # doPlan "Go to the Luxor."
boulevard = dict(xy=[87.766, 710.193], heading=1.542, speed=0, node_id='L63486', target_speed_mps=8)

r = plan(forecourt, st('navigate_to', 'Go to the Luxor.', target_text='the Luxor'))
end = r['route']['points'][-1] if r.get('route') else None
case('"Go to the Luxor" from the recorded pose: a checked route that ends on a Luxor arrival lane',
     r['status'] == 'ready' and r['stop_at_end'] and r['route']['segments'][-1]['node_id'] in arrival_lanes('the Luxor') and r['route']['safety']['footprint_checked'],
     status=r['status'], reason=r.get('reason', '')[:160])
case('... and the stop is within 20 m of where the recorded passenger was let out', end is not None and math.dist(end, (-226.7, -28.7)) <= 20,
     metres=round(math.dist(end, (-226.7, -28.7)), 1) if end else None)
case('... with every turn declared and nothing unrequested', r['status'] == 'ready' and r['route']['intent']['unrequested_turns'] == 0
     and r['route']['task_goal']['kind'] == 'destination', goal=r.get('route', {}).get('task_goal'))
r = plan(origin, st('navigate_to', 'Take me to the Luxor.', target_text='the Luxor'))
case('"Take me to the Luxor" from the demo start: route with its U-turn and lane changes listed as steps',
     r['status'] == 'ready' and r['route']['segments'][-1]['node_id'] in arrival_lanes('the Luxor') and any(x['action'] == 'u_turn' for x in r['task_steps'])
     and r['destination']['name'] == 'Luxor Las Vegas', reason=r.get('reason', '')[:200])
r = plan(origin, st('stop', 'Stop at the Luxor.', target_text='the Luxor'))
case('"Stop at the Luxor" drives there instead of stopping on the spot', r['status'] == 'ready' and r['action'] == 'navigate_to' and r['route']['length'] > 100,
     status=r['status'], action=r.get('action'))
r = plan(origin, st('pull_over', 'Drop me off at this hotel.', target_text='this hotel', lane_reference='rightmost'))
case('"this hotel" is the nearest mapped hotel', r['status'] == 'ready' and r['destination']['kind'] == 'hotel', destination=r.get('destination'))
r = plan(boulevard, st('pull_over', 'Drop me off at the front doors.', target_text='the front doors'))
case('"the front doors" with no building within 300 m is refused with that reason... or routed to one that is',
     r['status'] in ('ready', 'unsupported') and (r['status'] == 'ready' or 'within 300 m' in r['reason']), status=r['status'], reason=r.get('reason', '')[:160])
r = plan(origin, st('navigate_to', 'Take me to the Goodwill.', target_text='the Goodwill'))
case('a place that is not on the map is held, by name', r['status'] == 'unsupported' and 'the Goodwill' in r['reason'] and not r.get('route'), reason=r['reason'][:140])
from engine.geometry import tangent
arrived = dict(xy=[-226.7, -28.7], heading=float(tangent(scene.nodes['L67793'].baseline, [-226.7, -28.7])), speed=0, node_id='L67793', target_speed_mps=5.)
r = plan(arrived, st('pull_over', 'Drop me off here at the Luxor.', target_text='the Luxor'))
case('already stopped on the arrival lane: nothing more to drive', r['status'] == 'control' and 'Already at Luxor Las Vegas' in r['reason'], status=r['status'], reason=r.get('reason', '')[:140])
r = plan(origin, st('turn_right', 'Turn right into the Luxor.', target_text='the Luxor'))
case('"turn right into the Luxor" when the way there starts with a U-turn: refused, nothing driven',
     r['status'] == 'unsupported' and 'starts with a U-turn' in r['reason'], reason=r.get('reason', '')[:160])
r = plan(dict(xy=[-226.766, 12.578], heading=3.118, speed=6.267, node_id='L67707', target_speed_mps=5.),
         st('turn_left', 'turn left into the building', target_text='the building'))
case('"turn left into the building" (doPlan pose): the one left turn that leads in, not a drive to the door',
     r['status'] == 'ready' and not r['stop_at_end'] and r['route'].get('authorized_maneuver') and 'Turn left into' in r['reason'], reason=r.get('reason', '')[:180])
lane = st('lane_change_right', 'At the Arte Museum switch one lane to the right', trigger='object_event', trigger_text='At the Arte Museum',
          lane_reference='relative_right', lane_number=1)
r = plan(boulevard, lane)
spot = PL.abeam(scene, boulevard, PL.locate(scene, boulevard, PL.match('the Arte Museum')))
case('a lane change "at the Arte Museum" begins where the road reaches it, not at once',
     r['status'] == 'ready' and spot and r['maneuver_start_m'] >= spot['first'] - 31 and r['maneuver_start_m'] <= spot['last'] + 80 and 'Arte Museum' in r['reason'],
     maneuver_start_m=r.get('maneuver_start_m'), passes=spot and [round(spot['first']), round(spot['last'])], reason=r.get('reason', '')[-120:])
r = plan(origin, st('lane_change_left', 'change to the left lane after passing the Luxor', trigger='object_event', trigger_text='after passing the Luxor',
                    lane_reference='relative_left', lane_number=1))
case('a landmark that the road ahead does not pass: refused with that reason', r['status'] == 'unsupported' and 'not along the road ahead' in r['reason'], reason=r.get('reason', '')[:140])
strip = dict(xy=[576.4799398938118, 3221.2370774935666], heading=-2.112183393907158, speed=0, node_id='L63094', target_speed_mps=8)
r = plan(strip, st('navigate_to', 'Go to the nearest gas station.', target_text='the nearest gas station'))
case('"the nearest gas station" 3 km away is still routed to', r['status'] == 'ready' and r['destination']['kind'] == 'gas station' and r['route']['length'] > 1000,
     reason=r.get('reason', '')[:140])
r = plan(strip, st('navigate_to', 'Pull into this gas station.', target_text='this gas station'))
case('"this gas station" with none within 300 m is refused with that reason', r['status'] == 'unsupported' and 'within 300 m' in r['reason'], reason=r.get('reason', '')[:140])
r = plan(origin, st('navigate_to', '带我去卢克索酒店', target_text='卢克索酒店'))
case('"带我去卢克索酒店" is the same trip as "Take me to the Luxor"', r['status'] == 'ready' and r['destination']['name'] == 'Luxor Las Vegas', reason=r.get('reason', '')[:140])
two = normalize(dict(status='parsed', unresolved_text=[], explanation='', stages=[
    dict(P.stage('lane_change_right'), source_clause='Switch to the right lane when you pass the Arte Museum', trigger='object_event',
         trigger_text='when you pass the Arte Museum', target_text='Arte Museum', lane_reference='relative_right', lane_number=1),
    dict(P.stage('turn_right'), source_clause='then turn right at the next light', trigger='traffic_light', trigger_value=1, trigger_text='at the next light')]))
case('a lane change timed by a place stays its own step before a turn (it is not folded into the turn\'s preparation)',
     [s['action'] for s in two['stages']] == ['lane_change_right', 'turn_right'] and two['stages'][0].get('place_role') == 'pass'
     and not two['stages'][0].get('target_text'), stages=[(s['action'], s.get('place_text')) for s in two['stages']])
r = P.plan(dict(scene=1, mode='exploration', state=origin, stage=st('navigate_to', 'Take me to the Luxor.', target_text='the Luxor')))
case('places are planned in safety mode only', r['status'] == 'unsupported' and 'safety mode' in r['reason'], reason=r.get('reason', '')[:120])

(root / 'tests/results/places-unit.json').write_text(json.dumps(cases, indent=1))
for c in cases:
    if not c['passed']: print('FAIL', json.dumps(c)[:600])
print(sum(c['passed'] for c in cases), '/', len(cases))
sys.exit(0 if all(c['passed'] for c in cases) else 1)
