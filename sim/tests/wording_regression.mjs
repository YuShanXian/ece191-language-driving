// v51: the same request typed carelessly (typing slips, texting, politeness, no punctuation) drives like its clean wording.
// Every drive uses the stages the parser returned for that exact sentence (claude-haiku-5-5, parser prompt v49b:
// tests/fixtures/wording-parses.jsonl), then the server's normalize step and the
// production queue, vehicle and planner. A careless sentence passes when its drive has the outcomes of the clean one and
// ends where the clean one ends (a request the map refuses must be refused for the same reason). Run all, or some by name prefix:  node tests/wording_regression.mjs [prefix ...]
import {readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {runInteraction} from './interaction_runner.mjs';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const file=fileURLToPath(new URL('./fixtures/wording-parses.jsonl',import.meta.url));
const parses=new Map((await readFile(file,'utf8')).split('\n').filter(Boolean).map(l=>JSON.parse(l)).map(r=>[r.text,r.canonical]));
const summary=[];const only=process.argv.slice(2);
const done=new Set(['completed','applied']);
async function drive(name,text,state,limit){
 const parsed=parses.get(text);if(!parsed)throw Error('no parser output for: '+text);
 const plan=await worker.request({op:'normalize',plan:structuredClone(parsed)});
 const r=await runInteraction(worker,{name,scene:1,state:structuredClone(state),latency:.1,limit,afterCompletionSeconds:4,
   inputs:plan.stages.map((stage,k)=>({at:k*.05,stage,timeout:20}))});
 return {plan,r};
}
async function pair(name,careless,clean,state,{limit=400,check,refused=false}={}){
 if(only.length&&!only.some(x=>name.startsWith(x)))return;
 const a=await drive(name,careless,state,limit);
 await writeFile(new URL(`./results/${name}.json`,import.meta.url),JSON.stringify(a.r));
 const statuses=a.r.outcomes.map(x=>x.status);
 const row={name,instruction:careless,clean,statuses,queued:a.plan.stages.map(s=>s.action),notes:a.plan.notes||[],
   plans:a.r.outcomes.map(x=>x.plan_reason||x.reason),findings:a.r.findings,end:a.r.state?.xy?.map(v=>+v.toFixed(1)),distance:+(a.r.distance||0).toFixed(1)};
 let problem=check?check(a.r,a.plan):true;
 if(clean){
  const b=await drive(name+'-clean',clean,state,limit);
  row.clean_statuses=b.r.outcomes.map(x=>x.status);row.clean_queued=b.plan.stages.map(s=>s.action);
  row.clean_end=b.r.state?.xy?.map(v=>+v.toFixed(1));row.clean_distance=+(b.r.distance||0).toFixed(1);
  row.gap_m=+Math.hypot(a.r.state.xy[0]-b.r.state.xy[0],a.r.state.xy[1]-b.r.state.xy[1]).toFixed(2);
  if(problem===true&&JSON.stringify(statuses)!==JSON.stringify(row.clean_statuses))problem=`outcomes ${statuses.join(',')}; the clean wording ${row.clean_statuses.join(',')}`;
  if(problem===true&&!refused&&!(statuses.length&&statuses.every(s=>done.has(s))))problem='the careless wording was not driven: '+statuses.join(',');
  if(problem===true&&refused&&!(statuses[0]==='unsupported'&&a.r.outcomes[0].reason===b.r.outcomes[0].reason))problem=`refused differently: ${a.r.outcomes[0].reason} / ${b.r.outcomes[0].reason}`;
  if(problem===true&&row.gap_m>3)problem=`ended ${row.gap_m} m from where the clean wording ends`;
  if(problem===true&&Math.abs(row.distance-row.clean_distance)>Math.max(5,.02*row.clean_distance))problem=`drove ${row.distance} m, the clean wording ${row.clean_distance} m`;
  if(problem===true&&b.r.findings.length)problem='the clean drive has findings';
 }
 row.passed=problem===true&&!a.r.findings.length;row.check=problem;
 summary.push(row);console.log(JSON.stringify(row));
}
const origin={xy:[0,0],heading:0,speed:0,target_speed_mps:8};
const strip={xy:[576.4799398938118,3221.2370774935666],heading:-2.112183393907158,speed:0,node_id:'L63094',target_speed_mps:8};   // "Multi-light road"
const nearLuxor={xy:[-170.087,10.269],heading:3.097,speed:1.191,node_id:'L63401',target_speed_mps:5};                         // doPlan pose
const note=re=>(r,p)=>p.notes.some(n=>re.test(n))||`no note matching ${re}: ${JSON.stringify(p.notes)}`;
try{
 await pair('wording-typo-take-me-to-the-lxor','take me to the lxor pls','Take me to the Luxor.',origin,{check:note(/"the lxor" is Luxor Las Vegas, matched despite the spelling/)});
 await pair('wording-texting-take-me-to-tresure-island','hey can u take me to tresure island when you get a chance','Take me to Treasure Island.',strip,
   {check:note(/"tresure island" is .*Treasure Island.*matched despite the spelling/)});
 await pair('wording-polite-drop-me-off-at-the-forum-shops','could you drop me off at the forum shops if thats ok thanks','Drop me off at the Forum Shops.',strip,{limit:500});
 await pair('wording-typo-after-u-pass-treasure-island','after u pass treasure island move over to the rigth lane please','After you pass Treasure Island, move over to the right lane.',strip,{limit:500});
 await pair('wording-typo-turn-rihgt-into-treasure-island','turn rihgt into treasure island','Turn right into Treasure Island.',strip,{limit:500});
 await pair('wording-typo-luxor-frnt-entrance','take me to the luxor and drop me off at the frnt entrance','Take me to the Luxor and drop me off at the front entrance.',nearLuxor);
 await pair('wording-typo-ceasars-palce','Take me to Ceasars Palce.','Take me to Caesars Palace.',strip,{limit:700,check:note(/"Ceasars Palce" is .*Caesars Palace.*matched despite the spelling/)});
 await pair('wording-real-word-hostel-is-not-hotel','Take me to the hostel.',null,origin,
   {check:r=>(r.outcomes.length===1&&r.outcomes[0].status==='unsupported'&&/place the map does not know yet: "the hostel"/.test(r.outcomes[0].reason||''))||`outcome: ${JSON.stringify(r.outcomes.map(x=>[x.status,x.reason]))}`});
 await pair('wording-filler-next-left-then-right-lane',"um take the next left and once youre on that street move over to the right lane if that's ok","Take the next left, and once you're on that street, move over to the right lane.",strip,{limit:500});
 // No U-turn is possible at that light from this start: both wordings must be refused, for the same reason.
 await pair('wording-typo-uturn-next-ligth-refused-like-clean','make a uturn at the next ligth then pull over on the rigth','Make a U-turn at the next light, then pull over on the right.',strip,{limit:500,refused:true});
 await pair('wording-typo-pull-over-by-the-cubr','pull over by the cubr and let me out','Pull over by the curb and let me out.',strip);
}finally{
 worker.close();
 const out=new URL('./results/wording-regression-summary.json',import.meta.url);
 let kept=[];try{kept=JSON.parse(await readFile(out,'utf8')).filter(x=>!summary.some(y=>y.name===x.name));}catch{}
 await writeFile(out,JSON.stringify([...kept,...summary],null,2));
}
if(summary.some(x=>!x.passed))process.exitCode=1;
