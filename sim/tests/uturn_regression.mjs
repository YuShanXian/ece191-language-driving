import {readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInteraction} from './interaction_runner.mjs';
import {directStage} from '../web/pipeline.js';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const fixtures=JSON.parse(await readFile(new URL('./fixtures/uturn-task-fixtures.json',import.meta.url)));
const summary=[];
async function run(name,key,latency,expectedChanges,inputs,expectedStatuses){
 const f=fixtures.find(x=>x.name===`outer-${key}`);if(!f)throw Error(`Missing fixture ${key}`);
 const spec={name,scene:1,state:f.state,latency,limit:180,afterCompletionSeconds:5,
   inputs:inputs||[{at:0,action:'u_turn',timeout:5},{at:.3,stage:{...directStage('go_straight'),travel_distance_m:10,stop_at_end:true}}]};
 const r=await runInteraction(worker,spec);
 await writeFile(new URL(`./results/${name}.json`,import.meta.url),JSON.stringify(r));
 const completion=r.events.find(e=>e.type==='completed'&&e.action==='u_turn');
 const changes=completion?.task_steps.filter(s=>s.action==='lane_change_left')||[];
 const taskEvents=r.events.filter(e=>e.type==='task_step_completed'&&e.stage_id===completion?.stage_id);
 const expected=expectedStatuses||(inputs?['cancelled','completed','completed']:['completed','completed']);
 const passed=JSON.stringify(r.outcomes.map(x=>x.status))===JSON.stringify(expected)&&!r.findings.length
  &&changes.length===expectedChanges&&taskEvents.at(-1)?.task_action==='u_turn'
  &&taskEvents.filter(e=>e.task_action==='lane_change_left').length===expectedChanges;
 summary.push({name,passed,expectedChanges,outcomes:r.outcomes,findings:r.findings});
 console.log(JSON.stringify({name,passed,seconds:r.simulated,changes:changes.length,statuses:r.outcomes.map(x=>x.status),findings:r.findings}));
}
try{
 for(const delay of [.03,.8,2.5])await run(`uturn-two-changes-${delay}`,'L68057',delay,2);
 await run('uturn-three-changes','L63192',.2,3);
 await run('uturn-one-change','L63308',.1,1);
 await run('uturn-two-changes-across-segments','L63309',.2,2);
 await run('uturn-two-auto-continue','L68057',.1,2,[{at:0,action:'u_turn',timeout:5}],['completed']);
 // Cancel before the first change completes, then replan from the live pose.
 await run('uturn-cancel-and-replan','L68057',.2,2,[{at:0,action:'u_turn'},
  {at:1.2,action:'cancel'},{at:2,action:'u_turn',timeout:5},
  {at:2.3,stage:{...directStage('go_straight'),travel_distance_m:10,stop_at_end:true}}]);
}finally{worker.close();await writeFile(new URL('./results/uturn-regression-summary.json',import.meta.url),JSON.stringify(summary,null,2));}
if(summary.some(x=>!x.passed))process.exitCode=1;
