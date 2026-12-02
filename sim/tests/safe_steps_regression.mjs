// Safe mode reaches the goal through several checked steps instead of timing out.
import {writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInteraction} from './interaction_runner.mjs';
import {directStage} from '../web/pipeline.js';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const summary=[];const only=process.argv.slice(2);
const stop10={...directStage('go_straight'),travel_distance_m:10,stop_at_end:true};
const drive15={...directStage('go_straight'),source_clause:'Drive 15 m, then stop.',travel_distance_m:15,stop_at_end:true};
async function run(name,scene,inputs,expected,mustSee,goal,{state,limit=240,mustNot=[]}={}){
 if(only.length&&!only.some(x=>name.startsWith(x)))return;
 const r=await runInteraction(worker,{name,scene,state,latency:.1,limit,afterCompletionSeconds:5,inputs});
 await writeFile(new URL(`./results/${name}.json`,import.meta.url),JSON.stringify(r));
 const done=r.events.find(e=>e.type==='completed'&&e.action===goal);
 const seen=r.events.filter(e=>e.type==='task_step_completed'&&e.stage_id===done?.stage_id).map(e=>e.task_action);
 // Automatic reverse is only for dead ends: any reverse step in a run that forbids it fails.
 const everything=r.events.filter(e=>e.type==='task_step_completed').map(e=>e.task_action);
 const forbidden=mustNot.filter(a=>everything.includes(a));
 const passed=JSON.stringify(r.outcomes.map(x=>x.status))===JSON.stringify(expected)&&!r.findings.length&&mustSee.every(a=>seen.includes(a))
  &&!forbidden.length&&(goal==='none'||name.startsWith('drive')||seen.at(-1)===goal);
 summary.push({name,passed,expected,steps:seen,forbidden,outcomes:r.outcomes,findings:r.findings,reasons:r.outcomes.map(x=>x.reason)});
 console.log(JSON.stringify({name,passed,seconds:Math.round(r.simulated),statuses:r.outcomes.map(x=>x.status),sources:r.outcomes.map(x=>x.source),steps:seen,forbidden,findings:r.findings.map(f=>f.kind)}));
}
const noReverse={mustNot:['reverse']};
const deadEnd6={xy:[12.397,911.951],heading:1.7738,speed:0,node_id:'L63335',target_speed_mps:5.555556};
const deadEnd3={xy:[1375.316,118.956],heading:3.02578,speed:0,node_id:'L68081',target_speed_mps:5.555556};
try{
 // Scene 01 starts at the stop line of a left-turn-only lane. The real road lets it go
 // straight but the map has no link: merge right into the next lane's mapped path (v47).
 const merged={mustNot:['reverse','turn_left','u_turn']};
 await run('straight-merge-scene1',1,[{at:0,action:'go_straight',timeout:12}],['completed'],['lane_change_right'],'go_straight',merged);
 await run('turn-right-merge-scene1',1,[{at:0,action:'turn_right',timeout:12}],['completed'],['lane_change_right'],'turn_right',merged);
 await run('lane-change-at-stop-line-scene1',1,[{at:0,action:'lane_change_right',timeout:12}],['completed'],['lane_change_right'],'lane_change_right',merged);
 await run('turn-right-merge-then-next-junction-scene6',6,[{at:0,action:'turn_right',timeout:12}],['completed'],['lane_change_right'],'turn_right',{mustNot:['reverse','turn_left','u_turn'],limit:400});
 await run('turn-right-detour-scene5',5,[{at:0,action:'turn_right',timeout:12}],['completed'],['turn_left'],'turn_right',{...noReverse,limit:400});
 await run('drive15-merge-scene1',1,[{at:0,stage:drive15,timeout:5}],['completed'],['lane_change_right'],'go_straight',merged);
 await run('uturn-default-scene1',1,[{at:0,action:'u_turn',timeout:12}],['completed'],[],'u_turn',{...noReverse,limit:700});
 await run('uturn-default-scene2',2,[{at:0,action:'u_turn',timeout:12}],['completed'],[],'u_turn',{...noReverse,limit:700});
 // One-way road, no dead end: no automatic reverse. v47 merges into the next lane's path instead.
 await run('uturn-default-scene3',3,[{at:0,action:'u_turn',timeout:12}],['completed'],[],'u_turn',{...noReverse,limit:700});
 // Lanes ending at a dead end: merge into the lane beside it instead of reversing.
 await run('deadend-merge-straight-scene6',6,[{at:0,action:'go_straight',timeout:12}],['completed'],['lane_change_right'],'go_straight',{...noReverse,state:deadEnd6,limit:400});
 await run('deadend-merge-uturn-scene3',3,[{at:0,action:'u_turn',timeout:12}],['completed'],['u_turn'],'u_turn',{...noReverse,state:deadEnd3,limit:600});
 await run('uturn-then-stop-scene1',1,[{at:0,action:'u_turn',timeout:12},{at:.3,stage:stop10}],['completed','completed'],[],'u_turn',{...noReverse,limit:700});
 await run('uturn-replace-while-reversing-scene1',1,[{at:0,action:'reverse'},{at:2,action:'u_turn',replace:true,timeout:20}],['completed','completed'],[],'u_turn',{limit:700});
 // Cancelling mid-merge finishes the lateral move first (v47), so the car is never left angled between lanes.
 await run('uturn-cancel-scene1',1,[{at:0,action:'u_turn'},{at:3,action:'cancel'},{at:5,stage:stop10,timeout:5}],['cancelled','completed'],[],'none',noReverse);
}finally{worker.close();await writeFile(new URL('./results/safe-steps-regression-summary.json',import.meta.url),JSON.stringify(summary,null,2));}
if(summary.some(x=>!x.passed))process.exitCode=1;
