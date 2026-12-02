// v49: cases taken from doPlan instructions, from the pose of the recorded car where the annotation starts.
// Stages are the parser's own output (claude-haiku-5-5, v49 prompt); they go through the server's normalize
// step (language policy) and then the production queue, vehicle and planner.
// The second argument of run() is only a label. doPlan's sentences are not copied here (its repository has no
// license file): the label describes the request and gives one annotation id that carries the wording.
import {writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInteraction} from './interaction_runner.mjs';
import {directStage} from '../web/pipeline.js';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const summary=[];const only=process.argv.slice(2);
const st=(action,{clause,...extra}={})=>({...directStage(action),source_clause:clause||action.replace(/_/g,' '),...extra});
const normalize=stages=>worker.request({op:'normalize',plan:{status:'parsed',stages,unresolved_text:[],explanation:''}});
async function run(name,instruction,state,stages,expected,check,{limit=400}={}){
 if(only.length&&!only.some(x=>name.startsWith(x)))return;
 const plan=await normalize(stages);
 let r={spec:{name,scene:1,state,inputs:[]},outcomes:[],findings:[],events:[],requests:[]};
 if(plan.stages.length){
  r=await runInteraction(worker,{name,scene:1,state,latency:.1,limit,afterCompletionSeconds:4,
    inputs:plan.stages.map((stage,k)=>({at:k*.05,stage,timeout:20}))});
  await writeFile(new URL(`./results/${name}.json`,import.meta.url),JSON.stringify(r));
 }
 const statuses=r.outcomes.map(x=>x.status);
 const extra=check?check(r,plan):true;
 const passed=JSON.stringify(statuses)===JSON.stringify(expected)&&!r.findings.length&&extra===true;
 summary.push({name,instruction,passed,expected,statuses,queued:plan.stages.map(s=>s.action),notes:plan.notes||[],explanation:plan.stages.length?undefined:plan.explanation,
   reasons:r.outcomes.map(x=>x.reason),check:extra,findings:r.findings});
 console.log(JSON.stringify(summary.at(-1)));
}
const stopped=r=>Math.abs(r.state?.speed||0)<.05||'the car is still moving';
const reason=(i,re)=>r=>re.test(r.outcomes[i]?.reason||'')||`reason ${i}: ${r.outcomes[i]?.reason}`;
const both=(...f)=>(r,p)=>f.map(x=>x(r,p)).find(x=>x!==true)??true;
try{
 await run('doplan-stop-for-red-light-after-merge','doplan_000264: go straight, one lane to the right, follow a bus, stop for the red light',
  {xy:[87.766,710.193],heading:1.542,speed:0,node_id:'L63486',target_speed_mps:11.51},
  [st('go_straight'),st('lane_change_right',{trigger:'after_previous',lane_reference:'relative_right',lane_number:1}),
   st('follow_vehicle',{trigger:'after_previous',target_text:'the brown bus',clause:'Follow the brown bus'}),
   st('stop',{trigger:'traffic_light',trigger_text:'for the red traffic light'})],
  ['completed','completed','completed'],both(stopped,reason(2,/stop at the stop line of .*traffic light/),(r,p)=>p.notes.some(n=>/Skipped "Follow the brown bus"/.test(n))||'no skip note'));
 await run('doplan-stop-behind-bus-red-light','doplan_001702: stop behind a bus at the red light',
  {xy:[125.989,1439.841],heading:1.5271,speed:7.01,node_id:'L63192',target_speed_mps:5},
  [st('stop',{trigger:'traffic_light',trigger_text:'during the red light',target_text:'the bus',constraints:['behind the bus']})],
  ['completed'],both(stopped,reason(0,/Assumed clear: "behind the bus"/)));
 await run('doplan-light-turns-green-left','doplan_000384: a left turn once the light is green',
  {xy:[686.528,3333.295],heading:2.6138,speed:.004,node_id:'L63369',target_speed_mps:6.79},
  [st('turn_left',{trigger:'traffic_light',trigger_text:'when the light turns green'})],['completed']);
 await run('doplan-merge-right-turn-right-intersection','doplan_001677: one lane to the right, then a right turn at the intersection',
  {xy:[24.81,103.997],heading:-1.6133,speed:9.244,node_id:'C68624',target_speed_mps:7.43},
  [st('lane_change_right',{lane_reference:'relative_right',lane_number:1}),st('turn_right',{trigger:'intersection',trigger_text:'at the intersection'})],
  ['completed'],(r,p)=>p.notes.some(n=>/part of preparing this turn/.test(n))||'lane change not absorbed');
 await run('doplan-make-a-left-here','doplan_000640: a left turn, with no intersection named',
  {xy:[-185.484,11.118],heading:3.0936,speed:5.737,node_id:'C69171',target_speed_mps:5},[st('turn_left')],['completed']);
 await run('doplan-after-third-stoplight-right-lane','doplan_004853: after the third light, one lane to the right',
  {xy:[66.28,317.766],heading:1.5204,speed:0,node_id:'L67633',target_speed_mps:11.46},
  [st('lane_change_right',{trigger:'traffic_light',trigger_value:3,trigger_text:'after passing the third stoplight',lane_reference:'relative_right',lane_number:1})],
  ['completed'],undefined,{limit:500});
 await run('doplan-right-at-stop-sign-then-left-lane','doplan_006457: a right turn at the stop sign, then one lane to the left',
  {xy:[-185.175,-3.3],heading:1.224,speed:2.092,node_id:'L63423',target_speed_mps:5.24},
  [st('turn_right',{trigger:'stop_sign',trigger_text:'at the stop sign'}),st('lane_change_left',{trigger:'after_previous',lane_reference:'relative_left',lane_number:1})],
  ['completed','completed']);
 await run('doplan-this-light-while-approaching','doplan_000148: a left turn at this light, said while approaching it',
  {xy:[711.718,3319.714],heading:2.776,speed:6.012,node_id:'C69608',target_speed_mps:5.32},
  [st('turn_left',{trigger:'traffic_light',trigger_value:0,trigger_text:'at this light'})],['completed']);
 // v50 knows the Luxor (tests/places_regression.mjs); a place that is not on the map is still held.
 await run('doplan-unknown-place-held','Drop me off at the Goodwill.',
  {xy:[87.766,710.193],heading:1.542,speed:0,node_id:'L63486',target_speed_mps:8},
  [st('pull_over',{target_text:'the Goodwill',lane_reference:'rightmost',clause:'Drop me off at the Goodwill.'})],['unsupported'],
  reason(0,/place the map does not know yet: "the Goodwill"/));
 await run('doplan-follow-only-nothing-to-drive','doplan_000605: only follow the vehicle in front',
  {xy:[87.766,710.193],heading:1.542,speed:0,node_id:'L63486',target_speed_mps:8},
  [st('follow_vehicle',{target_text:'the white vehicle in front of you',clause:'follow the white vehicle in front of you'})],[],
  (r,p)=>(!p.stages.length&&/no other road users/.test(p.explanation))||'plan should be empty with a reason');
}finally{worker.close();await writeFile(new URL('./results/doplan-regression-summary.json',import.meta.url),JSON.stringify(summary,null,2));}
if(summary.some(x=>!x.passed))process.exitCode=1;
