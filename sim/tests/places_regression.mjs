// v50: steps that name a mapped place, through the server's normalize step and the production queue, vehicle and planner.
// Poses marked doPlan are the recorded car's pose where that annotation starts; `let_out` is where that passenger was let out.
// Run all, or some by name prefix (the summary keeps the other rows):  node tests/places_regression.mjs [prefix ...]
import {readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInteraction} from './interaction_runner.mjs';
import {directStage} from '../web/pipeline.js';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const summary=[];const only=process.argv.slice(2);
const st=(action,clause,extra={})=>({...directStage(action),source_clause:clause,...extra});
const normalize=stages=>worker.request({op:'normalize',plan:{status:'parsed',stages,unresolved_text:[],explanation:''}});
async function run(name,instruction,state,stages,expected,check,{limit=400}={}){
 if(only.length&&!only.some(x=>name.startsWith(x)))return;
 const plan=await normalize(stages);
 const r=await runInteraction(worker,{name,scene:1,state,latency:.1,limit,afterCompletionSeconds:4,
   inputs:plan.stages.map((stage,k)=>({at:k*.05,stage,timeout:20}))});
 await writeFile(new URL(`./results/${name}.json`,import.meta.url),JSON.stringify(r));
 const statuses=r.outcomes.map(x=>x.status);
 const extra=check?check(r,plan):true;
 const passed=JSON.stringify(statuses)===JSON.stringify(expected)&&!r.findings.length&&extra===true;
 summary.push({name,instruction,passed,expected,statuses,queued:plan.stages.map(s=>s.action),notes:plan.notes||[],
   reasons:r.outcomes.map(x=>x.reason),plans:r.outcomes.map(x=>x.plan_reason),check:extra,findings:r.findings,end:r.state?.xy?.map(v=>+v.toFixed(1)),distance:+(r.distance||0).toFixed(1)});
 console.log(JSON.stringify(summary.at(-1)));
}
const stopped=r=>Math.abs(r.state?.speed||0)<.05||'the car is still moving';
const moving=r=>Math.abs(r.state?.speed||0)>.5||'the car stopped although only a turn was asked';
const within=(xy,m)=>r=>{const d=Math.hypot(r.state.xy[0]-xy[0],r.state.xy[1]-xy[1]);return d<=m||`ended ${d.toFixed(1)} m from the recorded let-out point`;};
// the planner's own summary of the step (the status line later shows the step in progress)
const reason=(i,re)=>r=>re.test(r.outcomes[i]?.plan_reason||r.outcomes[i]?.reason||'')||`plan ${i}: ${r.outcomes[i]?.plan_reason||r.outcomes[i]?.reason}`;
const pinned=(i,name)=>r=>r.outcomes[i]?.destination?.name===name||`destination ${i}: ${JSON.stringify(r.outcomes[i]?.destination)}`;
const note=re=>(r,p)=>p.notes.some(n=>re.test(n))||`no note matching ${re}: ${JSON.stringify(p.notes)}`;
const both=(...f)=>(r,p)=>f.map(x=>x(r,p)).find(x=>x!==true)??true;
const let_out=[-226.7,-28.7];       // doPlan clip 2021.06.14.18.42.45_veh-12_01065_01152: where the car stopped for 26 s
const origin={xy:[0,0],heading:0,speed:0,target_speed_mps:8};
const boulevard={xy:[87.766,710.193],heading:1.542,speed:0,node_id:'L63486',target_speed_mps:8};
try{
 await run('places-go-to-the-luxor','Go to the Luxor.',   // doPlan
  {xy:[-170.087,10.269],heading:3.097,speed:1.191,node_id:'L63401',target_speed_mps:5},
  [st('navigate_to','Go to the Luxor.',{target_text:'the Luxor'})],['completed'],
  both(stopped,within(let_out,20),reason(0,/Route to Luxor Las Vegas: .* Stop at its arrival point/),pinned(0,'Luxor Las Vegas'),note(/"the Luxor" is Luxor Las Vegas on the map/)));
 await run('places-let-me-out-in-front-of-the-luxor','Let me out in front of the Luxor.',   // doPlan
  {xy:[-170.087,10.269],heading:3.097,speed:1.191,node_id:'L63401',target_speed_mps:5},
  [st('pull_over','Let me out in front of the Luxor.',{target_text:'the Luxor',lane_reference:'rightmost',lane_number:1,stop_at_end:true})],['completed'],
  both(stopped,within(let_out,20)));
 await run('places-drop-me-off-at-the-front-doors','Drop me off at the front doors.',   // doPlan
  {xy:[-245.025,-25.497],heading:-.688,speed:3.178,node_id:'C68780',target_speed_mps:5},
  [st('pull_over','Drop me off at the front doors.',{target_text:'the front doors',lane_reference:'rightmost',lane_number:1,stop_at_end:true})],['completed'],
  both(stopped,within(let_out,20),note(/arrival point of the nearest mapped building/)));
 await run('places-stop-at-the-drop-off-zones','Make a stop at the drop off zones.',   // doPlan
  {xy:[-257.152,-8.382],heading:-1.266,speed:3.019,node_id:'L67831',target_speed_mps:5},
  [st('stop','Make a stop at the drop off zones.',{target_text:'the drop off zones'})],['completed'],
  both(stopped,within(let_out,20),(r,p)=>p.stages[0].action==='navigate_to'||'a stop at a place should be queued as a drive to it'));
 await run('places-turn-left-into-the-building-then-drop-off','doplan_003247: yield, turn left into the building, enter the drop-off zone and stop',   // doPlan; label only, the sentence is not copied
  {xy:[-226.766,12.578],heading:3.118,speed:6.267,node_id:'L67707',target_speed_mps:5},
  [st('yield','Yield to the oncoming vehicles',{target_text:'the oncoming vehicles'}),
   st('turn_left','turn left into the building',{trigger:'after_previous',target_text:'the building'}),
   st('navigate_to','Enter the drop off zone',{trigger:'after_previous',target_text:'the drop off zone'}),
   st('stop','stop',{trigger:'after_previous'})],['completed','completed','applied'],
  both(stopped,within(let_out,20),reason(0,/Turn left into /),note(/Skipped "Yield to the oncoming vehicles"/)));
 await run('places-exit-paris-is-only-noted','Take a left to exit Paris Las Vegas',   // doPlan
  {xy:[145.231,1584.647],heading:3.063,speed:4.257,node_id:'L63281',target_speed_mps:6.77},
  [st('turn_left','Take a left to exit Paris Las Vegas',{target_text:'Paris Las Vegas'})],['completed'],
  both(moving,note(/Not checked: "Paris Las Vegas" \(where the car is coming from\)/)));
 await run('places-take-me-to-the-luxor-from-the-street','Take me to the Luxor.',
  origin,[st('navigate_to','Take me to the Luxor.',{target_text:'the Luxor'})],['completed'],
  both(stopped,reason(0,/Route to Luxor Las Vegas: .*one U-turn/),r=>r.distance>300||'route too short for the trip'));
 await run('places-go-to-the-gas-station','Go to the gas station.',
  origin,[st('navigate_to','Go to the gas station.',{target_text:'the gas station'})],['completed'],
  both(stopped,reason(0,/Route to Arco/),note(/nearest mapped gas station within 300 m/)));
 await run('places-take-me-to-the-mgm-grand','Take me to the MGM Grand.',
  origin,[st('navigate_to','Take me to the MGM Grand.',{target_text:'the MGM Grand'})],['completed'],
  both(stopped,reason(0,/Route to (Hotel )?MGM Grand/),r=>r.distance>600||'route too short for the trip'),{limit:600});
 await run('places-at-the-arte-museum-switch-right','At the Arte Museum switch one lane to the right.',
  boulevard,[st('lane_change_right','At the Arte Museum switch one lane to the right.',{trigger:'object_event',trigger_text:'At the Arte Museum',lane_reference:'relative_right',lane_number:1})],
  ['completed'],both(reason(0,/Timed to Arte Museum Las Vegas: where the road reaches it/),r=>r.distance>450||`the lane change came too early (${r.distance} m driven)`),{limit:500});
 await run('places-unknown-place-held','Take me to the Goodwill.',
  origin,[st('navigate_to','Take me to the Goodwill.',{target_text:'the Goodwill'})],['unsupported'],reason(0,/place the map does not know yet: "the Goodwill"/));
 await run('places-turn-into-from-the-wrong-side-refused','Turn right into the Luxor.',
  origin,[st('turn_right','Turn right into the Luxor.',{target_text:'the Luxor'})],['unsupported'],reason(0,/starts with a U-turn, not a right turn/));
 // The five place examples in the page's example list, from the "Multi-light road" start, with the stages the parser
 // returned for them (claude-haiku-5-5, parser prompt v49b; the stages are written out below).
 const strip={xy:[576.4799398938118,3221.2370774935666],heading:-2.112183393907158,speed:0,node_id:'L63094',target_speed_mps:8};
 await run('places-example-take-me-to-treasure-island','Take me to Treasure Island.',
  strip,[st('navigate_to','Take me to Treasure Island.',{target_text:'Treasure Island'})],['completed'],
  both(stopped,reason(0,/Route to Treasure Island/),r=>r.distance>400||'route too short for the trip'));
 await run('places-example-drop-me-off-at-the-forum-shops','Drop me off at the Forum Shops.',     // no forecourt on the map: the kerb lane beside it
  strip,[st('pull_over','Drop me off at the Forum Shops.',{target_text:'the Forum Shops'})],['completed'],
  both(stopped,pinned(0,'The Forum Shops at Caesars'),reason(0,/30 mph lane, 9 m from the building/)),{limit:500});
 await run('places-example-after-you-pass-treasure-island-right-lane','After you pass Treasure Island, move over to the right lane.',
  strip,[st('lane_change_right','After you pass Treasure Island, move over to the right lane.',
    {trigger:'object_event',trigger_text:'After you pass Treasure Island',target_text:'Treasure Island'})],['completed'],
  both(reason(0,/Timed to Treasure Island: after the road has passed it/),r=>r.distance>440||`the lane change came too early (${r.distance} m driven)`),{limit:500});
 await run('places-example-turn-right-into-treasure-island','Turn right into Treasure Island.',
  strip,[st('turn_right','Turn right into Treasure Island.',{target_text:'Treasure Island'})],['completed'],
  both(moving,reason(0,/Turn right into Treasure Island/)),{limit:500});
 await run('places-example-take-me-to-caesars-palace','Take me to Caesars Palace.',
  strip,[st('navigate_to','Take me to Caesars Palace.',{target_text:'Caesars Palace'})],['completed'],
  both(stopped,reason(0,/Route to Caesars Palace Hotel and Casino/),r=>r.distance>1000||'route too short for the trip'),{limit:700});
}finally{
 worker.close();
 const file=new URL('./results/places-regression-summary.json',import.meta.url);
 let kept=[];try{kept=JSON.parse(await readFile(file,'utf8')).filter(x=>!summary.some(y=>y.name===x.name));}catch{}
 await writeFile(file,JSON.stringify([...kept,...summary],null,2));
}
if(summary.some(x=>!x.passed))process.exitCode=1;
