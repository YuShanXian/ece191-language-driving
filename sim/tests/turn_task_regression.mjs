// Same production queue and vehicle as the U-turn regressions; real-map starts.
import {readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInteraction} from './interaction_runner.mjs';
import {directStage} from '../web/pipeline.js';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const starts=JSON.parse(await readFile(new URL('./fixtures/turn-task-starts.json',import.meta.url)));
const summary=[];
const stop10={...directStage('go_straight'),travel_distance_m:10,stop_at_end:true};
async function run(name,start,action,changeAction,changes,latency,inputs,expected){
 const r=await runInteraction(worker,{name,scene:1,state:starts[start],latency,limit:180,afterCompletionSeconds:5,inputs});
 await writeFile(new URL(`./results/${name}.json`,import.meta.url),JSON.stringify(r));
 const done=r.events.find(e=>e.type==='completed'&&e.action===action&&e.task_steps?.length);
 const steps=done?.task_steps||[];
 const seen=r.events.filter(e=>e.type==='task_step_completed'&&e.stage_id===done?.stage_id);
 const passed=JSON.stringify(r.outcomes.map(x=>x.status))===JSON.stringify(expected)&&!r.findings.length
  &&steps.filter(s=>s.action===changeAction).length===changes&&seen.at(-1)?.task_action===action;
 summary.push({name,passed,expected,outcomes:r.outcomes,findings:r.findings});
 console.log(JSON.stringify({name,passed,seconds:r.simulated,changes:steps.filter(s=>s.action===changeAction).length,statuses:r.outcomes.map(x=>x.status),sources:r.outcomes.map(x=>x.source),findings:r.findings.map(f=>f.kind)}));
}
try{
 for(const d of [.03,.8,2.5]){
  await run(`right-three-changes-${d}`,'turn-prepare','turn_right','lane_change_right',3,d,[{at:0,action:'turn_right',timeout:5},{at:.3,stage:stop10}],['completed','completed']);
  await run(`left-two-changes-${d}`,'turn-prepare','turn_left','lane_change_left',2,d,[{at:0,action:'turn_left',timeout:5},{at:.3,stage:stop10}],['completed','completed']);
 }
 await run('straight-one-change','straight-prepare','go_straight','lane_change_left',1,.1,[{at:0,action:'go_straight',timeout:5}],['completed']);
 await run('right-auto-continue','turn-prepare','turn_right','lane_change_right',3,.1,[{at:0,action:'turn_right',timeout:5}],['completed']);
 await run('right-cancel-and-replan','turn-prepare','turn_right','lane_change_right',3,.2,[{at:0,action:'turn_right'},{at:1.2,action:'cancel'},{at:2,action:'turn_right',timeout:5}],['cancelled','completed']);
}finally{worker.close();await writeFile(new URL('./results/turn-task-regression-summary.json',import.meta.url),JSON.stringify(summary,null,2));}
if(summary.some(x=>!x.passed))process.exitCode=1;
