import assert from 'node:assert/strict';
import {readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInteraction} from './interaction_runner.mjs';
import {directStage} from '../web/pipeline.js';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const summary=[];
async function run(spec,expected){
 const r=await runInteraction(worker,spec);
 await writeFile(new URL(`./results/${spec.name}.json`,import.meta.url),JSON.stringify(r));
 const statuses=r.outcomes.map(x=>x.status);
 const passed=JSON.stringify(statuses)===JSON.stringify(expected)&&r.findings.length===0;
 summary.push({name:spec.name,passed,expected,outcomes:r.outcomes,findings:r.findings});
 console.log(JSON.stringify({name:spec.name,passed,seconds:r.simulated,statuses,sources:r.outcomes.map(x=>x.source),findings:r.findings.map(x=>x.kind)}));
 return r;
}
try {
 const fixtures=JSON.parse(await readFile(new URL('./fixtures/feasible-fixtures.json',import.meta.url)));
 const chosen=fixtures.filter(x=>!x.name.includes('-uturn-'));
 chosen.push(fixtures.find(x=>x.name.includes('-uturn-')&&!x.result.route.safety.uturn.generated));
 chosen.push(fixtures.find(x=>x.name.includes('-uturn-')&&x.result.route.safety.uturn.generated));
 for(const f of chosen.filter(Boolean)){
  const r=await run({name:'drive-'+f.name,scene:f.request.scene,state:f.request.state,latency:.1,
   inputs:[{at:0,stage:f.request.stage}],afterCompletionSeconds:5,limit:180},['completed']);
  if(r.outcomes[0]?.status==='completed'&&f.request.stage.action==='u_turn'){
   const e=r.events.find(e=>e.type==='completed');
   assert.equal(e.route_source,f.result.route_source);
   assert(e.journey.observed_movements.some(m=>m.connector===e.route_source&&m.action==='u_turn'));
  }
 }
 for(const latency of [.03,.8,2.5]) {
  // Scene 6's turn-only start has no straight exit or room to make one: a real timeout.
  // Scene 03 has no right turn reachable from its start (one-way road): that
  // instruction times out, and the next instruction runs.
  await run({name:`timeout-next-left-${latency}`,scene:3,seed:4101,latency,
   inputs:[{at:0,action:'turn_right',timeout:5},{at:.6,action:'turn_left'}],afterCompletionSeconds:5},['timed_out','completed']);
  await run({name:`right-reverse-forward-${latency}`,scene:7,seed:4107,latency,
   inputs:[{at:0,action:'turn_right'},{at:15,action:'reverse'},
           {at:17,stage:{...directStage('go_straight'),travel_distance_m:10,stop_at_end:true}}],afterCompletionSeconds:1},['completed','completed','completed']);
 }
 await run({name:'reciprocal-lane-changes',scene:2,seed:4102,latency:.1,
  inputs:[{at:0,action:'lane_change_left'},{at:.7,action:'lane_change_right'}],afterCompletionSeconds:5},['completed','completed']);
 await run({name:'safe-straight-uses-native-exit',scene:1,latency:.1,limit:1100,
  inputs:[{at:0,action:'go_straight',timeout:12}],afterCompletionSeconds:5},['completed']);
 // The archived exploratory behavior remains a separate, explicit mode.
 await run({name:'legacy-straight-preserved',scene:1,mode:'exploration',latency:.1,
  inputs:[{at:0,action:'go_straight'}],afterCompletionSeconds:5},['completed']);
  const straight=JSON.parse(await readFile(new URL('./results/safe-straight-uses-native-exit.json',import.meta.url)));
  assert(!straight.outcomes[0].source.startsWith('J_'),'Safe straight must use a native exit, never an inferred link');
} finally {
 worker.close();await writeFile(new URL('./results/regression-summary.json',import.meta.url),JSON.stringify(summary,null,2));
}
if(summary.some(x=>!x.passed))process.exitCode=1;
