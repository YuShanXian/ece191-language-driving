"""Audit executed samples against map surfaces, independent of planner status."""
import json, pickle, sys, math
from pathlib import Path
from functools import lru_cache
import numpy as np
from shapely.geometry import Polygon, LineString, Point
from shapely.prepared import prep
from shapely.ops import unary_union
root=Path(__file__).parents[1];sys.path.insert(0,str(root))
from engine.safety import validate_route
from engine.planner import _plan
from engine.normalize import normalize
from engine.planner import stage
import engine.planner as planner

@lru_cache(maxsize=7)
def scene(number):
    s=pickle.loads((root/'tests/results' / f'scene{number}-safe.pkl').read_bytes())
    from engine.topology import RoadTopology
    s.topology=RoadTopology(s.graph);s.forward=s.topology.forward
    return s

@lru_cache(maxsize=7)
def native_surface(number):
    s=scene(number)
    return unary_union([s.nodes[k].polygon for k in s.graph.native_ids]).buffer(.05)

@lru_cache(maxsize=7)
def merge_surface(number):
    s=scene(number)
    return prep(unary_union([native_surface(number),*s.graph.junction_shapes]).buffer(.05))

def uturn_key(route,action):
    """The one permitted U-turn connector a route may use (v46: also inside a detour)."""
    goal=route.get('task_goal') or {}
    if goal.get('kind') in ('detour','destination'):return goal.get('uturn')   # v50: a route to a place may hold one too
    return route.get('authorized_maneuver') if action=='u_turn' else None

def dead_end(s,state):
    # Independent of the planner's own test: the lane corridor ahead ends within
    # 61 m at a lane end with no successor movement of any kind.
    k,o=s.locate(state);left=0.
    while True:
        n=s.nodes[k];left+=n.baseline.length-o
        if left>61:return False
        nxt=s.topology.forward.get(k) or []
        if s.topology.by_lane.get(k):return False
        if not nxt:return True
        k,o=nxt[0],0.

def raw_steps(s,k):
    # The map's own connections out of a lane or connector, read from the raw graph and not from the planner: what it
    # runs on into, and the lanes beside it. A U-turn connector that safe mode forbids is not a connection.
    ok=lambda o:o in s.nodes and o not in s.graph.disallowed_uturns and (o in s.graph.native_ids or o in s.graph.safe_uturns)
    return [(o,r!='forward') for o,r in s.graph.edges.get(k,{}).items() if r in ('forward','left','right') and ok(o)]

def leads_nowhere(s):
    # v53, independent of the planner's own reckoning: the lanes and connectors from which driving on never gets back
    # to the road network. The road network is the largest set of lanes that can all be driven to from one another.
    cached=s.__dict__.get('audit_leads_nowhere')
    if cached is not None:return cached
    out={k:[o for o,_ in raw_steps(s,k)] for k in s.nodes if k not in s.graph.disallowed_uturns};back={}
    for a,bs in out.items():
        for b in bs:back.setdefault(b,[]).append(a)
    order,seen=[],set()
    for first in out:
        if first in seen:continue
        seen.add(first);stack=[(first,iter(out[first]))]
        while stack:
            k,rest=stack[-1]
            for o in rest:
                if o not in seen:seen.add(o);stack.append((o,iter(out.get(o,[]))));break
            else:order.append(k);stack.pop()
    network,placed=[],set()
    for first in reversed(order):
        if first in placed:continue
        placed.add(first);members,stack=[],[first]
        while stack:
            k=stack.pop();members.append(k)
            for o in back.get(k,[]):
                if o not in placed:placed.add(o);stack.append(o)
        if len(members)>len(network):network=members
    leads,stack=set(network),list(network)
    while stack:
        for o in back.get(stack.pop(),[]):
            if o not in leads:leads.add(o);stack.append(o)
    cached=s.__dict__['audit_leads_nowhere']=frozenset(out)-leads
    return cached

def nothing_ahead(s,state,reach=400.):
    # v53, independent of the planner's own test: the car's lane leads nowhere (leads_nowhere), and everything that can
    # still be driven to from the car ends within `reach` metres. A road that goes on for longer is not a dead end.
    import heapq
    k,o=s.locate(state)
    if k not in leads_nowhere(s):return False
    begins={k:-o};heap=[(-o,k)]
    while heap:
        far,k=heapq.heappop(heap)
        if far>begins[k]:continue
        end=far+s.nodes[k].baseline.length
        if end>reach:return False
        for other,beside in raw_steps(s,k):
            value=far if beside else end
            if value<begins.get(other,math.inf):begins[other]=value;heapq.heappush(heap,(value,other))
    return True

def back_out_problems(s,route):
    # v53: the one reverse that may cross an intersection. Checked on the route alone: the map's own lanes and
    # connectors; from a lane that leads nowhere; past no lane it could have stopped on (a lane it passes is either
    # too short to stand on, or leads nowhere itself); onto a lane that leads back to the road network; and a stop
    # with the whole body clear of every intersection and crosswalk.
    areas=list(s.graph.junction_shapes)+list(getattr(s.graph,'crosswalk_shapes',[]))
    keys=[x['node_id'] for x in route['segments']];problems=[]
    if any(k not in s.nodes or k not in s.graph.native_ids for k in keys):return ['a connection the map does not have']
    kinds=[s.nodes[k].kind for k in keys];nowhere=leads_nowhere(s)
    if kinds[-1]!='lane' or 'connector' not in kinds:return problems+['does not end on a lane beyond an intersection']
    if keys[0] not in nowhere:problems.append('starts on a lane that leads back to the road network')
    first,last=kinds.index('connector'),len(kinds)-1-kinds[::-1].index('connector')
    if any(s.nodes[k].baseline.length>=8 and k not in nowhere for k,kind in list(zip(keys,kinds))[first:last] if kind=='lane'):
        problems.append('passes a lane long enough to stop on')
    if keys[-1] in nowhere:problems.append('stops on a lane that leads nowhere')
    for a,b in zip(keys,keys[1:]):
        # each piece is the map's own connection, driven backward: b runs on into a
        if s.graph.edges.get(b,{}).get(a)!='forward':problems.append('backs along something that is no mapped connection');break
    pts=np.asarray(route['points'],float);end=pts[-1]
    back=next((p for p in pts[::-1] if np.hypot(*(p-end))>=.5),pts[0])   # the body faces against the reverse travel
    stop=body(end,math.atan2(back[1]-end[1],back[0]-end[0])).buffer(.25)
    if any(a.intersects(stop) for a in areas):problems.append('stops touching an intersection or crosswalk')
    if route['length']>300:problems.append('longer than 300 m')
    return problems

def reverse_hits(s,points,start_touching=True):
    areas=list(s.graph.junction_shapes)+list(getattr(s.graph,'crosswalk_shapes',[]))
    pts=np.asarray(points,float);d=np.r_[0,np.cumsum(np.hypot(*np.diff(pts,axis=0).T))]
    t=np.r_[np.arange(0,d[-1],.5),d[-1]];xy=np.column_stack([np.interp(t,d,pts[:,i]) for i in (0,1)])
    g=np.gradient(xy,axis=0);hd=np.arctan2(g[:,1],g[:,0])+math.pi  # body faces opposite to travel
    touched={i for i,a in enumerate(areas) if a.intersects(body(xy[0],hd[0]))}
    return [i for i,a in enumerate(areas) if i not in touched and any(a.intersects(body(p,h)) for p,h in zip(xy[1:],hd[1:]))]

def body(xy,h):
    # Independent rectangle construction from actual driven orientation.
    c,s=math.cos(h),math.sin(h)
    return Polygon([(xy[0]+dx*c-dy*s,xy[1]+dx*s+dy*c) for dx,dy in [(2.4,1),(2.4,-1),(-2.4,-1),(-2.4,1)]])

summary=json.loads((root/'tests/results/regression-summary.json').read_text())+json.loads((root/'tests/results/uturn-regression-summary.json').read_text())+json.loads((root/'tests/results/turn-task-regression-summary.json').read_text())+json.loads((root/'tests/results/safe-steps-regression-summary.json').read_text())+json.loads((root/'tests/results/junction-regression-summary.json').read_text())
# v50: the drives of real doPlan instructions and of every step that names a place get the same independent audit.
# v51: and so do the drives of the carelessly worded requests.
# v52: and the trips chosen from the destination list.
# v53: and the drives out of a dead end and to places chosen on the map.
summary+=[c for name in ('doplan-regression-summary','places-regression-summary','wording-regression-summary','destinations-regression-summary',
                         'backout-regression-summary') for c in json.loads((root/'tests/results' / (name+'.json')).read_text())
          if (root/'tests/results' / (c['name']+'.json')).exists()]
reports=[]
for case in summary:
    if case['name']=='legacy-straight-preserved':continue
    data=json.loads((root/'tests/results' / (case['name']+'.json')).read_text());s=scene(data['spec'].get('scene',1))
    assert case['passed'],case['name']
    native=native_surface(data['spec'].get('scene',1))
    permitted=native
    # Only executed permitted U-turns may use their one mapped junction surface:
    # a U-turn instruction, or the one U-turn a v46 detour declares.
    turn_ids=set();back_outs=0;side_entries=set()
    for r in data['requests']:
        if r['response']['status']!='ready':continue
        action=r['request']['stage']['action']
        for phase in r['response'].get('phases') or [{'route':r['response'].get('route')}]:
            key=uturn_key(phase.get('route') or {},action)
            if key:turn_ids.add(key)
        # v46: automatic reverse only at a dead end, and never into an intersection or crosswalk.
        # v53: one declared exception. Where nothing at all can be reached by driving on, a reverse may back out
        # along the map's own way into the dead end, across the intersection behind it, and stop clear of it.
        assist=r['response'].get('reverse_assist')
        if assist and not assist.get('back_out'):
            assert dead_end(s,r['request']['state']),(case['name'],'automatic reverse away from a dead end')
        standing=s.locate(r['request']['state'])        # where the car is when the route is planned
        standing=standing and standing[0]
        for phase in r['response'].get('phases') or [{'route':r['response'].get('route')}]:
            route=phase.get('route') or {}
            if route.get('reverse') and route.get('back_out'):
                assert action not in ('lane_change_left','lane_change_right','select_lane'),(case['name'],'a lane change backed out')
                assert nothing_ahead(s,r['request']['state']),(case['name'],'backed out although the road ahead goes on')
                problems=back_out_problems(s,route)
                assert not problems,(case['name'],'back-out',problems)
                back_outs+=1
            elif route.get('reverse'):
                assert not reverse_hits(s,route['points']),(case['name'],'reverse backs into an intersection or crosswalk')
            # v53: a native connector that is no movement of ordinary driving (it comes out a lane to the side) may
            # only carry a trip to a place, as a declared step of that trip. A drive may begin on one: a recorded
            # doPlan start is where the real car was, and that can be on such a connector.
            for i,x in enumerate(route.get('segments') or []):
                k=x['node_id']
                if s.nodes[k].kind=='lane' or k in s.topology.by_connector or k.startswith('J_'):continue
                if i==0 and k==standing:continue
                assert k in s.graph.native_ids,(case['name'],'a connector the map does not have',k)
                if route.get('reverse') and route.get('back_out'):
                    # backing out of a lane whose only mapped way in is such a connector: declared as the way in
                    assert k in route['back_out']['connectors'] and any(st.get('connector')==k for st in route.get('task_steps') or []),(case['name'],'an undeclared side entry in a back-out',k)
                    side_entries.add(k);continue
                assert (route.get('task_goal') or {}).get('kind')=='destination',(case['name'],'a side entry outside a trip to a place',k)
                assert any(st.get('branch')==k and st.get('side') in ('left','right') for st in route.get('task_steps') or []),(case['name'],'an undeclared side entry',k)
                side_entries.add(k)
            if route.get('segments'):standing=route['segments'][-1]['node_id']    # the next phase starts where this one ends
        if assist and assist.get('back_out'):
            assert (r['response'].get('phases') or [{}])[0].get('route',{}).get('back_out'),(case['name'],'a back-out that is not the first phase')
    for key in turn_ids:
        proof=s.graph.safe_uturns[key];n=s.nodes[proof['source']]
        assert n.lane_index==min(x.lane_index for x in s.graph.lane_groups[n.lane_group])
        assert any(e['type']=='completed' for e in data['events'])
    exceptional=prep(unary_union([native,*[s.graph.uturn_surfaces[k] for k in turn_ids]]))
    # v47 late merges may cross intersection area the lane wireframe leaves
    # uncovered: lanes plus mapped intersection polygons, and never an opposing lane.
    merging=merge_surface(data['spec'].get('scene',1))
    opposing_bad=[]
    normal=prep(native)
    bad=[]
    installed=[e for e in data['events'] if e['type']=='route_installed']
    records={str(r['id']):r for r in data['requests']}
    event_index=-1;active_route=None;phase_count={}
    for sample in data['motion_samples']:
        while event_index+1<len(installed) and installed[event_index+1]['sim_time']<=sample['time']+.0001:
            event_index+=1;response=records[installed[event_index]['request_id']]['response']
            # A multi-phase answer (reverse, then forward) installs each phase in turn.
            phase_count[installed[event_index]['request_id']]=phase_count.get(installed[event_index]['request_id'],-1)+1
            phases=response.get('phases') or []
            k=phase_count[installed[event_index]['request_id']]
            active_route=phases[k]['route'] if k<len(phases) else response['route']
        active_action=records[installed[event_index]['request_id']]['request']['stage']['action'] if active_route else None
        segment=next((x for x in (active_route or {}).get('segments',[]) if x['node_id']==uturn_key(active_route or {},active_action)),None)
        use_exception=bool(active_route and active_route.get('safety',{}).get('uturn') and segment and segment['start']-2.5<=sample['distance']<=segment['end']+2.5)
        in_merge=bool(active_route and any(p.get('kind')=='merge' and p['start']-.1<=sample['distance']<=p['end']+2.5
            for p in active_route.get('preparations') or []))
        surface=exceptional if use_exception else (merging if in_merge else normal)
        shape=body(sample['xy'],sample['heading'])
        if in_merge:
            for i in s.tree.query(shape,predicate='intersects'):
                other=s.nodes[s.keys[int(i)]]
                if other.kind!='lane' or not other.polygon.intersects(shape):continue
                at=other.baseline.project(Point(sample['xy']))
                c=other.baseline.interpolate(max(0.,at-.5));d=other.baseline.interpolate(min(other.baseline.length,at+.5))
                lane_h=math.atan2(d.y-c.y,d.x-c.x)
                if abs(math.atan2(math.sin(lane_h-sample['heading']),math.cos(lane_h-sample['heading'])))>math.radians(120):
                    opposing_bad.append(dict(time=sample['time'],lane=other.key))
        if not surface.covers(shape):bad.append(dict(time=sample['time'],node=sample['node_id'],xy=sample['xy']))
    assert not bad,(case['name'],'executed footprint outside mapped space',bad[:3])
    assert not opposing_bad,(case['name'],'merge over an opposing lane',opposing_bad[:3])
    for event in data['events']:
        if event['type']!='completed' or event.get('action')!='u_turn':continue
        response=records[event['request_id']]['response']
        route=(response.get('phases') or [{'route':response['route']}])[-1]['route']
        preps=route.get('preparations',[])
        steps=[e for e in data['events'] if e['type']=='task_step_completed' and e['stage_id']==event['stage_id']]
        changed=[e for e in steps if e['task_action'] in ('lane_change_left','lane_change_right')]
        assert len(changed)==len(preps),(case['name'],len(changed),len(preps))
        for completed,prep_info in zip(changed,preps):
            assert prep_info['lane_delta']==(-1 if completed['task_action']=='lane_change_left' else 1)
            assert s.nodes[prep_info['target']].baseline.distance(Point(completed['state']['xy']))<.35
        turn_entry=next(e for e in data['events'] if e['type']=='task_step_started' and e['stage_id']==event['stage_id'] and e['task_action']=='u_turn')
        proof=s.graph.safe_uturns[event['route_source']]
        assert s.nodes[proof['source']].baseline.distance(Point(turn_entry['state']['xy']))<.35
        assert not changed or changed[-1]['sim_time']<turn_entry['sim_time']
        assert steps[-1]['task_action']=='u_turn' and steps[-1]['sim_time']<=event['sim_time']
    reports.append(dict(name=case['name'],samples=len(data['motion_samples']),footprint_violations=0,
        outcomes=data['outcomes'],uturn_ids=sorted(turn_ids),back_outs=back_outs,side_entries=sorted(side_entries),
        merges=sum(1 for r in data['requests'] if r['response'].get('status')=='ready' and any(p.get('kind')=='merge'
            for ph in (r['response'].get('phases') or [{'route':r['response'].get('route')}]) for p in ((ph.get('route') or {}).get('preparations') or [])))))

# Adversarial checks: generated ordinary junction routes and free-form recovery
# cannot be rebranded as native paths or accepted via the U-turn exception.
s=scene(1); negative=[]
for key in sorted(s.graph.disallowed_uturns):
    n=s.nodes[key]
    route=dict(points=list(n.baseline.coords),segments=[dict(node_id=key,start=0,end=n.baseline.length)],
               authorized_maneuver=key,movements=[dict(connector=key,action='u_turn')])
    try:validate_route(s,route,'u_turn',n.baseline.length)
    except ValueError:negative.append(key)
    else:raise AssertionError('Forbidden native U-turn was accepted: '+key)
f=next(x for x in json.loads((root/'tests/fixtures/feasible-fixtures.json').read_text()) if x['name']=='scene1-turn_left')
for kind in ('fake_connector','fabricated_curve','wrong_action_for_uturn'):
    r=json.loads(json.dumps(f['result']['route']))
    if kind=='fake_connector':r['segments'][1]['node_id']='J_FAKE'
    elif kind=='fabricated_curve':
        for i in range(30,min(70,len(r['points']))):r['points'][i][0]+=8
    else:
        u=next(x for x in json.loads((root/'tests/fixtures/feasible-fixtures.json').read_text()) if x['result'].get('route',{}).get('safety',{}).get('uturn',{}))
        r=u['result']['route']
    try:validate_route(s,r,'turn_left',f['result']['completion_m'])
    except ValueError:negative.append(kind)
    else:raise AssertionError('Adversarial path accepted: '+kind)
p=normalize(dict(stages=[{**stage('u_turn'), 'constraints':['right here']}]))
assert p['stages'][0]['constraints']==['right here']
# v53, adversarial: the back-out exception cannot be claimed by a reverse that has no right to it.
back=next(r['response']['route'] for r in json.loads((root/'tests/results/backout-user-trace-luxor-reverse-reverse.json').read_text())['requests']
          if r['response'].get('route',{}).get('back_out'))
assert not back_out_problems(s,back)
def cut_at(route,metres):
    # the same reverse, stopped early
    r=json.loads(json.dumps(route));pts=np.asarray(r['points'],float);d=np.r_[0,np.cumsum(np.hypot(*np.diff(pts,axis=0).T))]
    r['points']=pts[d<=metres].tolist();r['segments']=[dict(x,end=min(x['end'],metres)) for x in r['segments'] if x['start']<metres];r['length']=metres
    return r
for kind in ('stops_in_the_intersection','stops_with_the_nose_in_the_intersection','invented_connector','on_a_road_that_goes_on'):
    r=json.loads(json.dumps(back))
    crossing=next(x for x in r['segments'] if s.nodes[x['node_id']].kind!='lane')
    if kind=='stops_in_the_intersection':
        assert back_out_problems(s,cut_at(back,(crossing['start']+crossing['end'])/2))==['does not end on a lane beyond an intersection'],kind
    elif kind=='stops_with_the_nose_in_the_intersection':
        assert back_out_problems(s,cut_at(back,r['segments'][-1]['start']+1.))==['stops touching an intersection or crosswalk'],kind
    elif kind=='invented_connector':
        crossing['node_id']='J_FAKE'
        assert back_out_problems(s,r)==['a connection the map does not have'],kind
    else:
        # the start of the multi-light road: lanes beside the car go on for kilometres
        from engine.test_starts import start as test_start
        assert not nothing_ahead(s,test_start(s,'strip')) and not nothing_ahead(s,test_start(s,'midblock')),kind
    negative.append('back_out_'+kind)
# A dead end two intersections deep (a forecourt): the lane between the two leads nowhere either. Stopping on it is no
# way out, and neither is a reverse that begins on a lane from which the road network can still be reached.
deep=next(ph['route'] for r in json.loads((root/'tests/results/backout-deep-dead-end-bellagio.json').read_text())['requests']
          for ph in (r['response'].get('phases') or [r['response']]) if (ph.get('route') or {}).get('back_out',{}).get('lanes_between'))
assert not back_out_problems(s,deep) and deep['back_out']['intersections']>=2
inner=next(x for x in deep['segments'][1:-1] if s.nodes[x['node_id']].kind=='lane' and x['node_id'] in leads_nowhere(s))
assert back_out_problems(s,cut_at(deep,(inner['start']+inner['end'])/2))==['stops on a lane that leads nowhere']
negative.append('back_out_stops_on_a_lane_that_leads_nowhere')
# the same lanes in the other order: a "back-out" from the road into the forecourt
wrong=json.loads(json.dumps(deep));wrong['segments']=wrong['segments'][::-1]
found=back_out_problems(s,wrong)
assert {'starts on a lane that leads back to the road network','stops on a lane that leads nowhere','backs along something that is no mapped connection'}<=set(found),found
negative.append('back_out_from_a_lane_that_leads_back')
# The planner's set of lanes that lead nowhere (its own lane graph) and the audit's (the raw map graph) are the same lanes.
from engine.reversing import no_return
lanes_of=lambda keys:{k for k in keys if s.nodes[k].kind=='lane'}
assert lanes_of(leads_nowhere(s))==lanes_of(no_return(s)),('the planner and the audit disagree about which lanes lead nowhere',sorted(lanes_of(leads_nowhere(s))^lanes_of(no_return(s)))[:10])
report=dict(passed=True,cases=reports,adversarial_rejections=negative,
            exact_location_constraint_preserved=True)
(root/'tests/results/independent-audit.json').write_text(json.dumps(report,indent=2))
print(json.dumps(dict(passed=True,cases=len(reports),samples=sum(x['samples'] for x in reports),adversarial_rejections=len(negative),
                      back_outs=sum(x['back_outs'] for x in reports),drives_with_a_side_entry=sum(1 for x in reports if x['side_entries']))))
