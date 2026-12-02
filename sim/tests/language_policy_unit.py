"""v49 language policy: which leftover words are dropped, noted as assumed, or keep a stage held.

Cases are shaped like real parser output for doPlan passenger instructions. Run from the VM or WSL:
    python tests/language_policy_unit.py     -> tests/results/language-policy-unit.json
"""
import copy, json, sys
from pathlib import Path
root = Path(__file__).parents[1]; sys.path.insert(0, str(root))
from engine.normalize import normalize
from engine.language_policy import kind_of


def stage(action, **kw):
    s = dict(action=action, source_clause=kw.pop('clause', action.replace('_', ' ')), trigger='now', trigger_text='', trigger_value=None, target_text='',
             lane_reference='none', lane_number=None, completion_text='', constraints=[], travel_distance_m=None, stop_at_end=False, target_speed_mps=None)
    s.update(kw); return s


def plan(*stages, unresolved=()):
    return dict(status='parsed', stages=list(stages), unresolved_text=list(unresolved), explanation='')


cases = []
def case(name, p, test):
    out = normalize(copy.deepcopy(p))
    again = normalize(copy.deepcopy(out))
    ok = bool(test(out)); same = json.dumps(out, sort_keys=True) == json.dumps(again, sort_keys=True)
    cases.append(dict(name=name, passed=ok and same, idempotent=same,
                      stages=[(s['action'], s['trigger'], s.get('target_text'), s.get('constraints'), s.get('held_reason'), s.get('notes')) for s in out['stages']]))

clean = lambda s: not (s.get('target_text') or s.get('completion_text') or s.get('constraints') or s.get('held_reason'))

case('stop for the red light: echo dropped, no hold',
     plan(stage('stop', trigger='traffic_light', trigger_text='for the red traffic light', target_text='red traffic light', constraints=['red traffic light'])),
     lambda o: len(o['stages']) == 1 and clean(o['stages'][0]) and o['stages'][0]['trigger'] == 'traffic_light')
case('stop + target "the stop sign" becomes a stop-sign trigger',
     plan(stage('stop', target_text='the stop sign')),
     lambda o: o['stages'][0]['trigger'] == 'stop_sign' and clean(o['stages'][0]))
case('yield then turn: yield skipped with a note, turn runs',
     plan(stage('yield', target_text='oncoming vehicles', clause='Yield to the oncoming vehicles'),
          stage('turn_left', trigger='traffic_light', trigger_text='at the light', clause='turn left at the light')),
     lambda o: [s['action'] for s in o['stages']] == ['turn_left'] and clean(o['stages'][0]) and 'Skipped' in o['stages'][0]['notes'][0])
case('only following another car: nothing to drive, reason given',
     plan(stage('follow_vehicle', target_text='the white vehicle in front of you')),
     lambda o: not o['stages'] and 'no other road users' in o['explanation'])
case('turn when the light turns green: assumed, not held',
     plan(stage('turn_left', trigger='traffic_light', trigger_text='when the light turns green', constraints=['wait for the light to turn green before turning'])),
     lambda o: clean(o['stages'][0]) and any('signal colours' in n for n in o['stages'][0]['notes']))
case('wait for pedestrians, then turn right: object event becomes a note',
     plan(stage('turn_right', trigger='object_event', trigger_text='Wait for the pedestrians to finish crossing', constraints=['wait for the pedestrians to finish crossing'])),
     lambda o: o['stages'][0]['trigger'] == 'now' and clean(o['stages'][0]) and o['stages'][0]['notes'])
# v50: places the map knows get a role; the rest stay held.
placed = lambda s, role, text=None: clean(s) and s.get('place_role') == role and (text is None or s.get('place_text') == text) \
    and any(n.startswith('Place: ') for n in s.get('notes', []))
case('drop me off at the Luxor: a destination on the map',
     plan(stage('pull_over', target_text='the Luxor', lane_reference='rightmost', clause='Drop me off at the Luxor.')),
     lambda o: placed(o['stages'][0], 'destination', 'the Luxor') and o['stages'][0]['action'] == 'pull_over')
case('drop me off at the Goodwill: an unknown place is still held',
     plan(stage('pull_over', target_text='the Goodwill', lane_reference='rightmost', clause='Drop me off at the Goodwill.')),
     lambda o: 'the Goodwill' in o['stages'][0]['held_reason'] and o['stages'][0]['target_text'] == 'the Goodwill' and not o['stages'][0].get('place_text'))
case('navigate_to the drop off zone: the arrival side of the building the car is at',
     plan(stage('navigate_to', target_text='the drop off zone', clause='Enter the drop off zone')),
     lambda o: placed(o['stages'][0], 'destination', 'the drop off zone'))
case('navigate_to the exit: not a place on the map, held',
     plan(stage('navigate_to', target_text='the exit', clause='head toward the exit')),
     lambda o: 'place' in o['stages'][0]['held_reason'] and not o['stages'][0].get('place_text'))
case('stop at the Luxor is a drive to it',
     plan(stage('stop', target_text='the Luxor', clause='Stop at the Luxor.')),
     lambda o: placed(o['stages'][0], 'destination') and o['stages'][0]['action'] == 'navigate_to')
case('turn left into the Luxor: the place the turn leads into',
     plan(stage('turn_left', target_text='the Luxor Las Vegas', clause='Make a left turn into the Luxor Las Vegas')),
     lambda o: placed(o['stages'][0], 'into'))
case('take a left to exit Paris Las Vegas: where the car comes from is only noted',
     plan(stage('turn_left', target_text='Paris Las Vegas', clause='Take a left to exit Paris Las Vegas')),
     lambda o: clean(o['stages'][0]) and not o['stages'][0].get('place_text') and 'coming from' in o['stages'][0]['notes'][0])
case('after passing the Excalibur: a landmark times the lane change',
     plan(stage('lane_change_right', trigger='object_event', trigger_text='After passing the Excalibur', lane_reference='relative_right', lane_number=1,
                clause='After passing the Excalibur, switch one lane to the right')),
     lambda o: o['stages'][0]['trigger'] == 'now' and placed(o['stages'][0], 'pass', 'After passing the Excalibur'))
case('a place together with a named light: the light decides, the place is noted',
     plan(stage('turn_right', trigger='traffic_light', trigger_text='after the signal', target_text='the hotel driveway',
                clause='Take a right into the hotel driveway after the signal')),
     lambda o: clean(o['stages'][0]) and not o['stages'][0].get('place_text') and 'named intersection decides' in o['stages'][0]['notes'][0])
case('the same place said twice is one place',
     plan(stage('pull_over', target_text='the entrance', constraints=['next to the entrance'], clause='Pull up next to the entrance.')),
     lambda o: placed(o['stages'][0], 'destination', 'the entrance'))
case('a name without a capital letter or a place word is still a place',
     plan(stage('navigate_to', target_text='luxor', clause='go to luxor')),
     lambda o: placed(o['stages'][0], 'destination', 'luxor'))
case('Chinese: 带我去卢克索酒店',
     plan(stage('navigate_to', target_text='卢克索酒店', clause='带我去卢克索酒店')),
     lambda o: placed(o['stages'][0], 'destination', '卢克索酒店'))
case('Chinese: 过了金银岛之后变到右车道 (the place said in the trigger and again as the target)',
     plan(stage('lane_change_right', trigger='object_event', trigger_text='过了金银岛之后', target_text='金银岛', lane_reference='relative_right', lane_number=1,
                clause='过了金银岛之后变到右车道')),
     lambda o: o['stages'][0]['trigger'] == 'now' and placed(o['stages'][0], 'pass', '过了金银岛之后'))
case('an unknown destination is held as a place, in any language',
     plan(stage('navigate_to', target_text='故宫', clause='去故宫')),
     lambda o: 'place the map does not know yet: "故宫"' in o['stages'][0]['held_reason'])
case('pull into this hotel and let me out: the parser\'s "let passenger out" is the drop-off itself',
     plan(stage('pull_over', target_text='this hotel', constraints=['let passenger out'], clause='Pull into this hotel and let me out.')),
     lambda o: placed(o['stages'][0], 'destination', 'this hotel'))
case('two different places in one step: the second holds it',
     plan(stage('pull_over', target_text='the Luxor', constraints=['across from the Excalibur'], clause='Drop me off at the Luxor across from the Excalibur')),
     lambda o: o['stages'][0].get('place_text') == 'the Luxor' and 'Excalibur' in (o['stages'][0].get('held_reason') or ''))
case('pull over on the right, briefly: clean',
     plan(stage('pull_over', constraints=['on the right', 'briefly'], lane_reference='rightmost')),
     lambda o: clean(o['stages'][0]))
case('merge into the left lane: lane echo dropped',
     plan(stage('lane_change_left', target_text='left lane', lane_reference='relative_left', lane_number=1)),
     lambda o: clean(o['stages'][0]))
case('turn left here: "here" dropped for a turn',
     plan(stage('turn_left', constraints=['here'])),
     lambda o: clean(o['stages'][0]))
case('U-turn here: "here" kept for the planner',
     plan(stage('u_turn', constraints=['here'])),
     lambda o: o['stages'][0]['constraints'] == ['here'] and not o['stages'][0].get('held_reason'))
case('parser caveats do not hold a complete plan',
     plan(stage('turn_left', trigger='traffic_light', trigger_text='at the light'), unresolved=['The light is not numbered, so trigger_value is null.']),
     lambda o: o['unresolved_text'] == [] and o['parser_notes'])
case('an unsupported clause still holds at its place in the queue',
     plan(stage('turn_left'), stage('unsupported', clause='do a barrel roll')),
     lambda o: [s['action'] for s in o['stages']] == ['turn_left', 'unsupported'])
case('look for oncoming vehicles before merging: skipped, merge runs',
     plan(stage('unsupported', clause='Look for oncoming vehicles', target_text='oncoming vehicles'),
          stage('lane_change_left', trigger='after_previous', lane_reference='relative_left', lane_number=1, constraints=['look for oncoming vehicles before merging'])),
     lambda o: [s['action'] for s in o['stages']] == ['lane_change_left'] and o['stages'][0]['trigger'] == 'now' and clean(o['stages'][0]))
case('slow down for the speed bump: hazard noted',
     plan(stage('slow_down', target_text='the speed bump')),
     lambda o: clean(o['stages'][0]) and 'Not simulated' in o['stages'][0]['notes'][0])
case('unknown words stay held',
     plan(stage('turn_right', constraints=['westbound'])),
     lambda o: o['stages'][0]['constraints'] == ['westbound'] and 'Not understood' in o['stages'][0]['held_reason'])
case('v48 behaviour kept: pull over and let me out',
     plan(stage('pull_over', constraints=['let me out'])),
     lambda o: clean(o['stages'][0]) and o['stages'][0]['stop_at_end'])

# v51: careless wording. The fields are what the parser returned for such sentences: it copies the words it saw.
case('politeness is not a condition: "... if thats ok"',
     plan(stage('lane_change_left', lane_reference='relative_left', lane_number=1, constraints=['if thats ok'])),
     lambda o: clean(o['stages'][0]))
case('"when you get a chance" is not a trigger',
     plan(stage('turn_right', trigger='unknown', trigger_text='when you get a chance')),
     lambda o: o['stages'][0]['trigger'] == 'now' and not o['stages'][0]['trigger_text'] and clean(o['stages'][0]))
case('a real condition is still a condition: "when the bus has passed"',
     plan(stage('lane_change_left', lane_reference='relative_left', lane_number=1, trigger='unknown', trigger_text='when the bus has passed')),
     lambda o: o['stages'][0]['trigger'] == 'unknown')
case('a typing slip in a word the policy reads: "the cubr" is the curb',
     plan(stage('pull_over', target_text='the cubr', lane_reference='rightmost', lane_number=1)),
     lambda o: clean(o['stages'][0]))
case('"at the next ligth" is read as the light',
     plan(stage('u_turn', trigger='traffic_light', trigger_value=1, trigger_text='at the next ligth')),
     lambda o: o['stages'][0]['trigger_text'] == 'at the next light' and clean(o['stages'][0]))
case('a misspelt place is the place: "the lxor"',
     plan(stage('navigate_to', target_text='the lxor')),
     lambda o: o['stages'][0].get('place_text') == 'the lxor' and not o['stages'][0].get('held_reason')
     and any('despite the spelling' in n for n in o['stages'][0]['notes']))
case('texting: "after u pass tresure island" times the lane change by the place',
     plan(stage('lane_change_right', trigger='object_event', trigger_text='after u pass tresure island', target_text='tresure island',
                lane_reference='relative_right', lane_number=1)),
     lambda o: o['stages'][0].get('place_role') == 'pass' and not o['stages'][0].get('held_reason'))
case('a real word is not a slip: "the hostel" is not the hotel',
     plan(stage('navigate_to', target_text='the hostel')),
     lambda o: 'the hostel' in (o['stages'][0].get('held_reason') or ''))
case('the arrival side said beside the name is one place: "the Paris hotel" + "at the front"',
     plan(stage('pull_over', target_text='the Paris hotel', constraints=['at the front'])),
     lambda o: o['stages'][0].get('place_text') == 'the Paris hotel' and not o['stages'][0].get('held_reason') and not o['stages'][0]['constraints'])
case('two different places in one step are still held',
     plan(stage('navigate_to', target_text='the Luxor', constraints=['next to the Excalibur'])),
     lambda o: 'Excalibur' in (o['stages'][0].get('held_reason') or ''))

kinds = {"if that's ok": 'manner', 'when you get a chance': 'manner', 'pls': 'manner', 'thanks': 'manner', "when there's room": 'other',
         'the stop sign': 'junction', 'left turning lane': 'lane', 'temporarily': 'manner', 'the curb': 'side', 'the main road': 'road',
         'behind the bus': 'road_user', 'when the light turns green': 'signal', 'the speed bump': 'hazard', 'to avoid a crash': 'purpose',
         'the Luxor': 'place', 'Excalibur': 'place', 'the drop off zone': 'place', 'westbound': 'other', 'here': 'here'}
wrong = {t: kind_of(t) for t, k in kinds.items() if kind_of(t) != k}
cases.append(dict(name='phrase kinds', passed=not wrong, wrong=wrong))
(root / 'tests/results/language-policy-unit.json').write_text(json.dumps(cases, indent=1))
for c in cases:
    if not c['passed']: print('FAIL', json.dumps(c)[:500])
print(sum(c['passed'] for c in cases), '/', len(cases))
sys.exit(0 if all(c['passed'] for c in cases) else 1)
