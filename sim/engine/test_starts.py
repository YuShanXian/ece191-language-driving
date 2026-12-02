"""Explicit, reproducible test starts on real mapped lanes (not routing rules)."""
from .geometry import tangent
PRESETS = {
    'uturn-two': ('L68057',3.,'Scene 01: outer lane, two changes before a native U-turn'),
    'uturn-three': ('L63192',3.,'Scene 01: outer lane, three changes before a junction U-turn'),
    'uturn-one': ('L63308',3.,'Scene 01: one change before a junction U-turn'),
    'turn-prepare': ('L67730',3.,'Scene 01: middle lane; left needs two changes, right needs three'),
    'straight-prepare': ('L67791',3.,'Scene 01: turn-only lane; straight needs one change'),
    # v48: every scene holds the whole map, so a start can sit anywhere on it.
    'midblock': ('L63251',3.,'Mid-block on a 6-lane road, lane 4, 78 m before a traffic light'),
    'strip': ('L63094',5.,'Middle lane, 100 m before a light, four more lights ahead'),
    # v53: where the user's car stood on 2026-11-28 after "Take me to Luxor": the end of a 22 m lane that is entered
    # by a turn and leads nowhere. Nothing is ahead; behind it is the intersection.
    'dead-end': ('L67839',15.8,'Dead-end lane entered through an intersection (the Luxor arrival point)'),
    # v53: a kerb lane of the Bellagio forecourt, at its arrival point. Three lanes turn in from the boulevard and fan
    # out into five kerb lanes that all end: the lane the car turned in on leads nowhere either, so the way out is
    # back across two intersections.
    'forecourt': ('L67241',11.2,'Forecourt kerb lane, a dead end two intersections deep (the Bellagio arrival point)'),
}

def start(scene,name):
    if not name or name=='default':return dict(xy=[0,0],heading=0,speed=0)
    if name not in PRESETS or PRESETS[name][0] not in scene.nodes:raise ValueError('Unknown test starting point for this scene')
    key,offset,label=PRESETS[name];lane=scene.nodes[key]
    xy=list(lane.baseline.interpolate(offset).coords[0])
    return dict(xy=xy,heading=tangent(lane.baseline,xy),node_id=key,speed=0,test_start=name,test_label=label)
