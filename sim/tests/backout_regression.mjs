// v53: out of a dead end, and destinations chosen on the map, through the production queue, vehicle and planner.
// The dead end is the user's own of 2026-11-28 (a recorded session of the v52 demo): "Take me to
// Luxor" ends on lane L67839, 22 m long, entered through an intersection, no exit. There "Go straight" failed four times,
// "Reverse" went 9.9 m and the next "Reverse" was refused: the car could not leave.
// A step chosen on the map is built by the page's own function (web/destinations.js, destinationStage) from the 50 key
// places the server sends with the scene, so this drives exactly what a click on a pin queues.
// Run all, or some by name prefix (the summary keeps the other rows):  node tests/backout_regression.mjs [prefix ...]
import {readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInteraction} from './interaction_runner.mjs';
import {destinationStage} from '../web/destinations.js';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const summary=[];const only=process.argv.slice(2);
const wanted=name=>!only.length||only.some(x=>name.startsWith(x));
const KMH20=20/3.6;
const scene=await worker.request({op:'scene',scene:1,mode:'safe'});
const pins=scene.places;
const start=async name=>(await worker.request({op:'scene',scene:1,mode:'safe',start:name})).start;
const origin={...scene.start,target_speed_mps:KMH20};                                   // the Scene 01 default start, at the user's 20 km/h
const strip={...await start('strip'),target_speed_mps:8};
const midblock={...await start('midblock'),target_speed_mps:KMH20};
// Where the user's car stood when the second Reverse was refused.
const stuck={xy:[-111.93281565963704,-18.86785638405843],heading:4.668345471599139,node_id:'L67839',speed:0,target_speed_mps:KMH20};
const pin=name=>{const p=pins.find(q=>q.name===name);if(!p)throw Error('not a key place on the map: '+name);return p;};
const click=p=>destinationStage({id:p.id,name:p.full},false,'map');                     // what main.js queues for a clicked pin
async function run(name,what,inputs,expected,check,{limit=400,mode='safe',state=stuck,after=6}={}){
 if(!wanted(name))return;
 const r=await runInteraction(worker,{name,scene:1,mode,state:structuredClone(state),latency:.1,limit,afterCompletionSeconds:after,inputs});
 await writeFile(new URL(`./results/${name}.json`,import.meta.url),JSON.stringify(r));
 const statuses=r.outcomes.map(x=>x.status);
 const extra=check?check(r):true;
 const passed=JSON.stringify(statuses)===JSON.stringify(expected)&&!r.findings.length&&extra===true;
 const brief=seq=>seq.length>14?[...seq.slice(0,6),`… ${seq.length-12} more …`,...seq.slice(-6)]:seq;
 summary.push({name,instruction:what,passed,expected,statuses,queued:r.outcomes.map(x=>x.action),
   reasons:r.outcomes.map(x=>x.reason),plans:r.outcomes.map(x=>x.plan_reason),destinations:r.outcomes.map(x=>x.destination?.id||null),
   lanes:r.outcomes.map((x,i)=>brief(lanesOf(r,i))),check:extra,findings:r.findings,end:r.state?.xy?.map(v=>+v.toFixed(1)),end_lane:r.state?.node_id,
   distance:+(r.distance||0).toFixed(1),simulated:+r.simulated.toFixed(1)});
 console.log(JSON.stringify(summary.at(-1)));
}
// ---- what is read off a run. Positions and lanes come from the motion samples, not from what the planner said.
const samplesOf=(r,i)=>r.motion_samples.filter(m=>m.stage_id===r.outcomes[i]?.id);
const lanesOf=(r,i)=>{const seq=[];for(const m of samplesOf(r,i))if(m.node_id&&seq.at(-1)!==m.node_id)seq.push(m.node_id);return seq;};
const answer=(r,i)=>r.requests.find(q=>String(q.id)===String(r.outcomes[i]?.request_id))?.response;
const stopped=r=>Math.abs(r.state?.speed||0)<.05||'the car is still moving';
const reason=(i,re)=>r=>re.test(r.outcomes[i]?.plan_reason||r.outcomes[i]?.reason||'')||`plan ${i}: ${r.outcomes[i]?.plan_reason||r.outcomes[i]?.reason}`;
const not=(i,re)=>r=>!re.test(r.outcomes[i]?.plan_reason||r.outcomes[i]?.reason||'')||`plan ${i} should not say ${re}: ${r.outcomes[i]?.plan_reason||r.outcomes[i]?.reason}`;
const arrived=(i,p)=>r=>r.outcomes[i]?.destination?.id===p.id||`step ${i} ended at ${JSON.stringify(r.outcomes[i]?.destination?.id)}, not at ${p.id}`;
const at=(i)=>r=>{const d=r.outcomes[i]?.destination;if(!d)return `step ${i} has no destination`;const gap=Math.hypot(r.state.xy[0]-d.xy[0],r.state.xy[1]-d.xy[1]);return gap<=6||`stopped ${gap.toFixed(1)} m from the arrival point`;};
const endsOn=key=>r=>r.state?.node_id===key||`the car ended on ${r.state?.node_id}, not on ${key}`;
// Step i is one slow reverse: every moving sample is in reverse gear at walking pace, and the lanes are these.
const reverses=(i,lanes)=>r=>{const s=samplesOf(r,i).filter(m=>Math.abs(m.speed)>.02);
  if(!s.length)return `step ${i} did not move`;
  if(s.some(m=>!m.reverse))return `step ${i} drove forward`;
  if(s.some(m=>Math.abs(m.speed)>1.56))return `step ${i} reversed faster than 1.5 m/s`;
  return !lanes||JSON.stringify(lanesOf(r,i))===JSON.stringify(lanes)||`step ${i} went ${lanesOf(r,i).join(' > ')}`;};
// Step i backs out first, then drives forward; between the two the car stands still; it never comes back into the dead end.
const outThenOn=(i,entry,onto)=>r=>{const a=answer(r,i),s=samplesOf(r,i);
  if(a?.phases?.length!==2||a.reverse_assist?.back_out?.entry!==entry)return `step ${i}: expected a back-out along ${entry}, got ${JSON.stringify(a?.reverse_assist||null)}`;
  const moving=s.filter(m=>Math.abs(m.speed)>.02),turn=moving.findIndex(m=>!m.reverse);
  if(turn<=0)return `step ${i}: no reverse followed by forward driving`;
  if(moving.slice(turn).some(m=>m.reverse))return `step ${i}: reversed again after driving forward`;
  if(moving.slice(0,turn).some(m=>Math.abs(m.speed)>1.56))return `step ${i}: backed out faster than 1.5 m/s`;
  const seq=lanesOf(r,i),left=seq.findIndex(k=>k!=='L67839');
  if(seq[1]!==entry||seq[2]!==onto)return `step ${i} backed out along ${seq.slice(0,3).join(' > ')}`;
  const later=r.motion_samples.filter(m=>m.time>s[0].time).map(m=>m.node_id);
  return later.indexOf('L67839',later.findIndex(k=>k!=='L67839'))<0||`step ${i}: the car came back into the dead end`;};
// The same for any dead end: step i backs out along exactly these lanes and connectors, stands still, drives forward,
// and never drives into one of the `dead` lanes again.
const outAlong=(i,lanes,dead)=>r=>{const a=answer(r,i),s=samplesOf(r,i);
  if(a?.phases?.length!==2||!a.reverse_assist?.back_out)return `step ${i}: expected a back-out first, got ${JSON.stringify(a?.reverse_assist||null)}`;
  const moving=s.filter(m=>Math.abs(m.speed)>.02),turn=moving.findIndex(m=>!m.reverse);
  if(turn<=0)return `step ${i}: no reverse followed by forward driving`;
  if(moving.slice(turn).some(m=>m.reverse))return `step ${i}: reversed again after driving forward`;
  if(moving.slice(0,turn).some(m=>Math.abs(m.speed)>1.56))return `step ${i}: backed out faster than 1.5 m/s`;
  const back=[];for(const m of moving.slice(0,turn))if(m.node_id&&back.at(-1)!==m.node_id)back.push(m.node_id);
  if(JSON.stringify(back)!==JSON.stringify(lanes))return `step ${i} backed out along ${back.join(' > ')}`;
  return !moving.slice(turn).some(m=>dead.includes(m.node_id))||`step ${i}: the car drove back into the dead end`;};
const both=(...f)=>r=>f.map(x=>x(r)).find(x=>x!==true)??true;
try{
 // ---- the key places, as the page receives them, and the step a clicked pin becomes
 if(wanted('backout-map-catalog')){
  const listed=new Set((scene.destinations||[]).map(p=>p.id));
  const ok=pins.length>=45&&pins.length<=55&&new Set(pins.map(p=>p.id)).size===pins.length&&pins.every(p=>p.id&&listed.has(p.id)&&p.name&&p.full&&p.xy?.length===2);
  const s=click(pin('Luxor'));
  const shape=s.action==='navigate_to'&&s.place_id===pin('Luxor').id&&s.place_role==='destination'&&s.source_clause==='Take me to Luxor Las Vegas.'&&s.notes[0]==='Chosen on the map.';
  const explore=await worker.request({op:'scene',scene:1,mode:'exploration'});
  const plain=explore.places.length>0&&explore.places.every(p=>!p.id)&&!(explore.destinations||[]).length;
  summary.push({name:'backout-map-catalog',instruction:'the key places the scene reply carries, and the step a clicked pin becomes',passed:ok&&shape&&plain,
    pins:pins.length,step:s.source_clause,exploration_names_only:plain,findings:[]});
  console.log(JSON.stringify(summary.at(-1)));}
 const luxor=pin('Luxor'),mgm=pin('MGM Grand'),palazzo=pin('The Palazzo'),ti=pin('Treasure Island');
 // ---- the user's own run, with the pin instead of the list row: Luxor, Reverse, Reverse
 await run('backout-user-trace-luxor-reverse-reverse','click Luxor on the map, then Reverse, then Reverse again',
  [{at:0,stage:click(luxor),timeout:20},{at:.5,action:'reverse',timeout:20},{at:1,action:'reverse',timeout:20}],['completed','completed','completed'],
  both(stopped,arrived(0,luxor),reason(0,/Route to Luxor Las Vegas: 3\d\d m, .* Chosen on the map\./),
       reason(1,/Reverse along the current lane/),not(1,/Dead end/),reverses(1,['L67839']),
       reason(2,/Dead end: .* backs out \d+ m along the mapped right-turn entry, across the intersection, and stops clear of it/),
       reverses(2,['L67839','C68753','L67823']),endsOn('L67823'),
       r=>answer(r,2)?.route?.back_out?.intersections===1||'the back-out should cross one intersection'),{state:origin,limit:400});
 // ---- every button that failed for the user in that lane, from the pose where the car was left
 await run('backout-go-straight-from-the-dead-end','Go straight at the end of the dead-end lane',[{at:0,action:'go_straight',timeout:20}],['completed'],
  both(reason(0,/Dead end: back out \d+ m across the intersection behind this lane, along the mapped right-turn entry, and stop clear of it\. Then go straight/),
       outThenOn(0,'C68753','L67823')));
 await run('backout-turn-left-from-the-dead-end','Turn left at the end of the dead-end lane',[{at:0,action:'turn_left',timeout:20}],['completed'],
  both(reason(0,/Dead end: back out .* Then turn left/),outThenOn(0,'C68753','L67823')));
 // Backing out along the right-turn entry and then turning right would be that same entry again, back into the dead end.
 await run('backout-turn-right-takes-the-other-entry','Turn right at the end of the dead-end lane',[{at:0,action:'turn_right',timeout:20}],['completed'],
  both(reason(0,/Dead end: back out \d+ m across the intersection behind this lane, along the mapped left-turn entry/),outThenOn(0,'C64483','L67651'),
       r=>!r.motion_samples.some(m=>m.node_id==='C68753')||'the car drove the right-turn entry'));
 await run('backout-u-turn-from-the-dead-end','U-turn at the end of the dead-end lane',[{at:0,action:'u_turn',timeout:20}],['completed'],
  both(reason(0,/Dead end: back out .* Then u turn/),outThenOn(0,'C68753','L67823')),{limit:500});
 // A lane change is no reason to back out across an intersection: it waits (the car rolls on to the end of the lane) and
 // times out, and the steps after it still run: an ordinary reverse of 10 m, then the reverse that backs out.
 await run('backout-lane-change-waits-then-reverse-leaves','Lane change left (5 s), then Reverse, then Reverse',
  [{at:0,action:'lane_change_left',timeout:5},{at:.5,action:'reverse',timeout:20},{at:1,action:'reverse',timeout:20}],['timed_out','completed','completed'],
  both(stopped,r=>!r.requests.some(q=>q.request.stage.action==='lane_change_left'&&(q.response.reverse_assist||q.response.phases))||'the lane change backed out by itself',
       r=>samplesOf(r,0).every(m=>!m.reverse&&m.node_id==='L67839')||'the waiting lane change left the lane or reversed',
       reason(1,/Reverse along the current lane/),not(1,/Dead end/),reverses(1,['L67839']),
       reason(2,/Dead end: .* backs out/),reverses(2,['L67839','C68753','L67823']),endsOn('L67823')));
 // ---- one place after the other on the map: the second trip starts in the dead end the first one ends in
 await run('backout-two-places-one-after-the-other','click Luxor on the map, then MGM Grand',
  [{at:0,stage:click(luxor),timeout:20},{at:.5,stage:click(mgm),timeout:30}],['completed','completed'],
  both(stopped,arrived(0,luxor),arrived(1,mgm),at(1),reason(1,/Dead end: back out .* Route to MGM Grand: \d+ m/),
       r=>answer(r,1)?.reverse_assist?.back_out?.from_lane==='L67839'||'the second trip did not start by backing out of the Luxor lane'),{state:origin,limit:700});
 // ---- a place that had no route before v53: its kerb lane is entered by a connector that comes out a lane to the side
 await run('backout-map-palazzo-through-the-side-entry','click The Palazzo on the map (Multi-light road start)',[{at:0,stage:click(palazzo),timeout:30}],['completed'],
  both(stopped,arrived(0,palazzo),at(0),endsOn('L67534'),reason(0,/Route to The Palazzo: 1[0-2]\d\d m, .* Chosen on the map\./),
       r=>lanesOf(r,0).includes('C69558')||'the trip did not use the mapped side entry C69558',
       r=>(answer(r,0)?.route?.task_steps||[]).some(x=>x.branch==='C69558'&&x.side==='right'&&/Keep right through the intersection/.test(x.label))||'the side entry is not a declared step'),
  {state:strip,limit:600});
 // ---- arriving there is arriving in a dead end: the kerb lane runs on through two road joins into stubs. Its only
 // mapped way in is that side connector, out of a 3.7 m lane that leads nowhere else. The next trip backs out along both.
 await run('backout-side-entry-out-of-the-palazzo-kerb-lane','click The Palazzo on the map, then Treasure Island (Multi-light road start)',
  [{at:0,stage:click(palazzo),timeout:30},{at:.5,stage:click(ti),timeout:30}],['completed','completed'],
  both(stopped,arrived(0,palazzo),arrived(1,ti),at(1),
       reason(1,/Dead end: back out \d+ m across the intersection behind this lane, along the mapped way in, and stop clear of it\. The lane on the way only leads into this dead end\. Route to Treasure Island: \d+ m/),
       outAlong(1,['L67534','C69558','L67512','C69847','L64381'],['L67534','L67512','L67308','L67377']),
       r=>{const o=answer(r,1)?.reverse_assist?.back_out;return o?.entry==='C69558'&&o.entry_kind==='side'&&o.intersections===1||`back-out: ${JSON.stringify(o)}`;}),
  {state:strip,limit:1500});
 // ---- a dead end two intersections deep: a kerb lane of the Bellagio forecourt. Three lanes turn in from the boulevard
 // and fan out into five kerb lanes that all end, so the lane the car turned in on leads nowhere either. The way out is
 // back across both intersections onto the left-turn bay, with room for the three lane changes to a through lane.
 const caesars=pin('Caesars Palace'),forecourt={...await start('forecourt'),target_speed_mps:KMH20};
 const kerbs=['L67241','L67507','L67234','L67463','L67246','L67208','L67480','L67321'];
 await run('backout-deep-dead-end-bellagio','click Caesars Palace on the map, the car in a Bellagio kerb lane',[{at:0,stage:click(caesars),timeout:30}],['completed'],
  both(stopped,arrived(0,caesars),at(0),
       reason(0,/Dead end: back out 1\d\d m across 2 intersections behind this lane, along the mapped way in, and stop clear of them\. The lane on the way only leads into this dead end\. It stops \d+ m farther back, to leave room for the lane changes out of that lane\. Route to Caesars Palace Complex: \d+ m/),
       outAlong(0,['L67241','C69249','L67208','C64126','L63198'],kerbs),
       r=>{const o=answer(r,0)?.reverse_assist?.back_out;return o?.intersections===2&&o.onto_lane==='L63198'&&o.lanes_between?.[0]?.lane==='L67208'&&o.lanes_between[0].why==='leads_nowhere'||`back-out: ${JSON.stringify(o)}`;}),
  {state:forecourt,limit:1200});
 // The Reverse button there: under 10 m of lane behind the car, so it is the same way out, as one reverse. It stops far
 // enough back on the turn bay for what comes next: three lane changes to a through lane, then straight on.
 await run('backout-deep-dead-end-reverse','Reverse in a Bellagio kerb lane, then Go straight',[{at:0,action:'reverse',timeout:20},{at:.5,action:'go_straight',timeout:30}],['completed','completed'],
  both(reason(0,/Dead end: .* backs out 1\d\d m along the mapped way in, across 2 intersections, and stops clear of them on the road before them\. The lane on the way only leads into this dead end\. It stops 66 m farther back, to leave room for the lane changes out of that lane\./),
       reverses(0,['L67241','C69249','L67208','C64126','L63198']),
       reason(1,/Planned task: 3 adjacent lane change\(s\), follow mapped lanes, then go straight at the junction/),
       r=>!samplesOf(r,1).some(m=>Math.abs(m.speed)>.02&&m.reverse)||'going straight afterwards reversed',
       r=>!samplesOf(r,1).some(m=>kerbs.includes(m.node_id))||'going straight afterwards drove back into the forecourt',
       r=>lanesOf(r,1).includes('C68694')||`going straight did not take the through lane's exit: ${lanesOf(r,1).join(' > ')}`),
  {state:forecourt,limit:900});
 // ---- a long trip the v52 search gave up on: Treasure Island from the Scene 01 default start
 await run('backout-map-long-trip-treasure-island','click Treasure Island on the map (Scene 01 default start)',[{at:0,stage:click(ti),timeout:30}],['completed'],
  both(stopped,arrived(0,ti),at(0),reason(0,/Route to Treasure Island: 3\d\d\d m, .* Chosen on the map\./),r=>r.distance>3000||`only ${r.distance.toFixed(0)} m driven`),
  {state:{...origin,target_speed_mps:8},limit:1200});
 // ---- away from a dead end nothing changes. This road is cut off by the map 96 m after its next light, so the car's own
 // lane leads nowhere; another lane can still turn at the light. Reverse must not back out across the intersection behind.
 await run('backout-not-on-a-road-that-goes-on','Reverse (5 s), then Go straight, mid-block before the last light of a cut-off road',
  [{at:0,action:'reverse',timeout:5},{at:.5,action:'go_straight',timeout:20}],['timed_out','completed'],
  both(not(0,/Dead end/),r=>!answer(r,0)?.back_out&&!answer(r,0)?.route?.back_out||'the reverse backed out although the road goes on',
       r=>lanesOf(r,0).every(k=>k==='L63251')||`the reverse left its lane: ${lanesOf(r,0).join(' > ')}`,
       r=>['completed','timed_out'].includes(r.outcomes[0].status)||`reverse: ${r.outcomes[0].status}`,
       r=>r.outcomes[1].status==='completed'||`go straight: ${r.outcomes[1].status}`,
       r=>{const s=samplesOf(r,0).filter(m=>m.reverse);const back=s.length?Math.hypot(s.at(-1).xy[0]-midblock.xy[0],s.at(-1).xy[1]-midblock.xy[1]):0;return back<4||`reversed ${back.toFixed(1)} m`;}),
  {state:midblock,limit:300});
}finally{
 worker.close();
 const file=new URL('./results/backout-regression-summary.json',import.meta.url);
 let kept=[];try{kept=JSON.parse(await readFile(file,'utf8')).filter(x=>!summary.some(y=>y.name===x.name));}catch{}
 await writeFile(file,JSON.stringify([...kept,...summary],null,2));
}
if(summary.some(x=>!x.passed))process.exitCode=1;
