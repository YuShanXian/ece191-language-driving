// Run each case through the production queue + vehicle + planner of this repository (sim/tests/interaction_runner.mjs).
// usage: node run_planner.mjs <tag> [id ...]   reads results/cases-<tag>.json, writes results/runs-<tag>.jsonl
import {readFile,writeFile,appendFile,mkdir} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL,fileURLToPath} from 'node:url';
import path from 'node:path';
const here=path.dirname(fileURLToPath(import.meta.url));const sim=path.resolve(here,'../../../sim');
const work=path.resolve(process.env.EVAL_WORK||path.join(here,'../work'));
const {runInteraction}=await import(pathToFileURL(path.join(sim,'tests/interaction_runner.mjs')));
const {PlannerWorker}=createRequire(import.meta.url)(path.join(sim,'worker-client.cjs'));
const worker=new PlannerWorker({script:path.join(sim,'tests/cached_worker.py')});
const tag=process.argv[2],only=process.argv.slice(3);
const cases=JSON.parse(await readFile(path.join(work,`results/cases-${tag}.json`),'utf8'));
const out=path.join(work,`results/runs-${tag}.jsonl`);
let done=new Set();try{done=new Set((await readFile(out,'utf8')).split('\n').filter(Boolean).map(l=>JSON.parse(l).id));}catch{}
const deadline=Date.now()+(Number(process.env.BUDGET_S)||150)*1000;
try{
 for(const c of cases){
  if(only.length&&!only.includes(c.id))continue;
  if(done.has(c.id))continue;
  if(Date.now()>deadline){console.log('budget reached');break;}
  let row={id:c.id,gate:c.gate};
  if(c.gate||!c.stages.length)row.skipped='held at the parse gate';
  else if(!c.start_on_map)row.skipped='start pose is off the mapped lanes';
  else{
   try{
    const r=await runInteraction(worker,{name:c.id,scene:1,state:c.state,latency:.1,limit:Math.max(240,3*c.window_seconds),afterCompletionSeconds:Number(process.env.AFTER_S)||6,
      inputs:c.stages.map((stage,k)=>({at:k*.05,stage,timeout:20}))});
    // FULL_DIR: also keep the complete record (requests with the planner's answers, events, every motion sample),
    // which the independent footprint audit and the review-page replays need.
    if(process.env.FULL_DIR){await mkdir(process.env.FULL_DIR,{recursive:true});await writeFile(path.join(process.env.FULL_DIR,c.id+'.json'),JSON.stringify(r));}
    const samples=r.motion_samples.filter((_,i)=>i%4===0).map(s=>[+s.time.toFixed(2),+s.xy[0].toFixed(2),+s.xy[1].toFixed(2),+s.heading.toFixed(4),+s.speed.toFixed(2),s.reverse?1:0]);
    row={...row,outcomes:r.outcomes.map(o=>({action:o.action,status:o.status,reason:(o.reason||'').slice(0,240),source:o.source})),
      findings:r.findings.map(f=>f.kind),simulated:+r.simulated.toFixed(1),distance:+r.distance.toFixed(1),samples};
   }catch(e){row.error=String(e).slice(0,300);}
  }
  await appendFile(out,JSON.stringify(row)+'\n');
  console.log(c.id,row.skipped||row.error||row.outcomes.map(o=>o.action+':'+o.status).join(' '));
 }
}finally{worker.close();}
