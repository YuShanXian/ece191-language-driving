"""Parser output -> the plan the demo would queue (same normalize step, same whole-plan gate as pipeline.js)."""
import json
from pathlib import Path
from common import scene  # noqa: F401  (puts the engine on sys.path)

MAP_ACTIONS = {'go_straight', 'keep_lane', 'turn_left', 'turn_right', 'u_turn', 'lane_change_left', 'lane_change_right', 'select_lane',
               'stop', 'hold_stopped', 'pull_over', 'park', 'slow_down', 'speed_up', 'set_speed', 'resume', 'continuous_drive',
               'reverse', 'reverse_continuous', 'emergency_stop', 'cancel'}
PERCEPTION = {'follow_vehicle', 'yield', 'overtake'}


def load_parses(path, model=None, prompt_sha=None):
    out = {}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        r = json.loads(line)
        if r.get('error') or (model and r['model'] != model) or (prompt_sha and r['prompt_sha'] != prompt_sha):
            continue
        out[r['text']] = r
    return out


def plan_for(parse):
    """(plan, gate) - gate is None when the demo would queue the stages, else why the whole instruction is held."""
    from engine.normalize import normalize
    plan = normalize(json.loads(json.dumps(parse['canonical'])))
    gate = None
    if plan.get('status') != 'parsed': gate = 'needs_clarification'
    elif plan.get('unresolved_text'): gate = 'unresolved_text'
    elif not plan.get('stages'): gate = 'no_stages'
    return plan, gate


def stage_class(st):
    a = st['action']
    if a == 'unsupported': return 'unsupported'
    if a == 'navigate_to': return 'map' if st.get('place_text') else 'place'
    if a in PERCEPTION or st.get('trigger') == 'object_event': return 'perception'
    if st.get('trigger') == 'unknown': return 'unknown_trigger'
    return 'map' if a in MAP_ACTIONS else 'other'
