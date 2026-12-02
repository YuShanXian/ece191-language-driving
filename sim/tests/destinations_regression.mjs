// v52: trips chosen from the destination list, through the production queue, vehicle and planner.
// Every step is built by the page's own function (web/destinations.js, destinationStage) from the catalog the server
// sends with the scene, so this drives exactly what a click on a row queues. Start: "Multi-light road" (strip).
// Run all, or some by name prefix (the summary keeps the other rows):  node tests/destinations_regression.mjs [prefix ...]
import {readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInteraction} from './interaction_runner.mjs';
import {destinationStage,groupOf,GROUPS,distanceText} from '../web/destinations.js';
import {stopStatus} from '../web/stop-status.js';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const summary=[];const only=process.argv.slice(2);
const scene=await worker.request({op:'scene',scene:1,mode:'safe',start:'strip'});
const listed=scene.destinations,strip={...scene.start,target_speed_mps:8};
const shared=p=>listed.filter(q=>q.name===p.name).length>1;
const entry=(name,id)=>{const p=listed.find(q=>q.name===name&&(!id||q.id===id));if(!p)throw Error('not in the list: '+name+' '+(id||''));return p;};
const step=p=>destinationStage(p,shared(p));
async function run(name,what,inputs,expected,check,{limit=400,mode='safe',state=strip,idle=4}={}){
 if(only.length&&!only.some(x=>name.startsWith(x)))return;
 const r=await runInteraction(worker,{name,scene:1,mode,state:structuredClone(state),latency:.1,limit,afterCompletionSeconds:idle,inputs});
 await writeFile(new URL(`./results/${name}.json`,import.meta.url),JSON.stringify(r));
 const statuses=r.outcomes.map(x=>x.status);
 const extra=check?check(r):true;
 const passed=JSON.stringify(statuses)===JSON.stringify(expected)&&!r.findings.length&&extra===true;
 summary.push({name,instruction:what,passed,expected,statuses,queued:r.outcomes.map(x=>x.action),
   reasons:r.outcomes.map(x=>x.reason),plans:r.outcomes.map(x=>x.plan_reason),destinations:r.outcomes.map(x=>x.destination?.id||null),
   check:extra,findings:r.findings,end:r.state?.xy?.map(v=>+v.toFixed(1)),distance:+(r.distance||0).toFixed(1),simulated:+r.simulated.toFixed(1)});
 console.log(JSON.stringify(summary.at(-1)));
}
const stopped=r=>Math.abs(r.state?.speed||0)<.05||'the car is still moving';
const reason=(i,re)=>r=>re.test(r.outcomes[i]?.plan_reason||r.outcomes[i]?.reason||'')||`plan ${i}: ${r.outcomes[i]?.plan_reason||r.outcomes[i]?.reason}`;
const arrived=(i,p)=>r=>r.outcomes[i]?.destination?.id===p.id||`step ${i} ended at ${JSON.stringify(r.outcomes[i]?.destination?.id)}, not at ${p.id}`;
// the car stands on the lane the plan named, within a few metres of the arrival point
const at=(i)=>r=>{const d=r.outcomes[i]?.destination;if(!d)return `step ${i} has no destination`;const gap=Math.hypot(r.state.xy[0]-d.xy[0],r.state.xy[1]-d.xy[1]);return gap<=6||`stopped ${gap.toFixed(1)} m from the arrival point`;};
const both=(...f)=>r=>f.map(x=>x(r)).find(x=>x!==true)??true;
try{
 // ---- the list itself, as the page receives it
 {const groups=GROUPS.map(()=>0);for(const p of listed)groups[groupOf(p.kind)]++;
  const ok=listed.length>700&&new Set(listed.map(p=>p.id)).size===listed.length&&groups.every(n=>n>0)&&groups.reduce((a,b)=>a+b)===listed.length
    &&distanceText(432)==='430 m'&&distanceText(1840)==='1.8 km'&&distanceText(3)==='10 m';
  const s=step(entry('Treasure Island'));
  const shape=s.action==='navigate_to'&&s.place_id===entry('Treasure Island').id&&s.place_role==='destination'&&s.source_clause==='Take me to Treasure Island.'&&s.trigger==='now';
  const twin=listed.find(p=>p.name==='Starbucks'&&p.near);
  const named=step(twin).source_clause===`Take me to Starbucks (near ${twin.near}).`;
  if(!only.length||only.some(x=>'destlist-catalog'.startsWith(x)))summary.push({name:'destlist-catalog',instruction:'the list the scene reply carries, and the step a row becomes',passed:ok&&shape&&named,
    listed:listed.length,groups:GROUPS.map(([t],i)=>[t,groups[i]]),step:s.source_clause,twin:step(twin).source_clause,findings:[]});
  console.log(JSON.stringify(summary.at(-1)||{}));}
 const ti=entry('Treasure Island');
 await run('destlist-treasure-island','Destinations > Treasure Island',[{at:0,stage:step(ti),timeout:20}],['completed'],
  both(stopped,arrived(0,ti),at(0),reason(0,/Route to Treasure Island: 442 m, .* Chosen from the destination list\./),r=>r.distance>400||'route too short for the trip'));
 // Sixteen places are called Starbucks. The nearest is a 435 m drive; this row is another one, a 1.6 km drive.
 const far=entry('Starbucks','way/1421446185');
 await run('destlist-starbucks-the-chosen-one-not-the-nearest',`Destinations > Starbucks (near ${far.near})`,[{at:0,stage:step(far),timeout:20}],['completed'],
  both(stopped,arrived(0,far),at(0),reason(0,/Route to Starbucks: 15\d\d m/),r=>r.distance>1400||`only ${r.distance.toFixed(0)} m driven: that is not the chosen Starbucks`),{limit:700});
 // Changed my mind: cancel on the way to one place, then choose another. The second trip starts from wherever the car stopped.
 const other=entry('Starbucks','way/543638212');
 await run('destlist-cancel-then-another-destination','Destinations > Treasure Island, Cancel, Destinations > another Starbucks',
  [{at:0,stage:step(ti),timeout:20},{at:9,action:'cancel'},{at:16,stage:step(other),timeout:20}],['cancelled','completed'],
  both(stopped,arrived(1,other),at(1),r=>r.outcomes[0].destination?.id===ti.id||'the cancelled step had no route to Treasure Island'),{limit:500});
 // v53, seen in the browser: cancelled in the middle of the trip's first lane change (0 to 25.3 m of the route). The
 // lane change is finished and the car stops just past it (v47), on the route that was going to Treasure Island. The
 // page's headline must say that the queue was cancelled, not "Arrived at Treasure Island".
 await run('destlist-cancel-in-a-lane-change-is-not-an-arrival','Destinations > Treasure Island, Cancel during its first lane change',
  [{at:0,stage:step(ti),timeout:20},{at:3,action:'cancel'}],['cancelled'],
  both(stopped,r=>r.ended===true||'the car has not come to the end of its shortened route',
   r=>{const e=r.events.find(x=>x.type==='cancelled');return /^Change right/.test(e?.finishing_step||'')||`the cancel did not fall in a lane change: ${JSON.stringify(e?.finishing_step)}`;},
   r=>{const e=r.events.find(x=>x.type==='cancelled');return Math.abs(r.route_distance-e.stop_at_m)<.05&&e.stop_at_m>25&&e.stop_at_m<30||`stopped at ${r.route_distance} m of the route, the lane change ends at 25.3 m`;},
   r=>r.stop_context?.kind==='cancelled'||`the stop is described as ${JSON.stringify(r.stop_context)}`,
   r=>{const s=stopStatus({stopContext:r.stop_context});return s.title==='Stopped · queue cancelled'&&!/Arrived/.test(s.title+s.detail)||`headline: ${s.title}`;},
   r=>r.distance>25&&r.distance<31||`${r.distance.toFixed(1)} m driven`),{limit:60,idle:20});
 // Two rows clicked one after the other: two trips, in the order clicked.
 await run('destlist-two-destinations-in-order','Destinations > Starbucks (near), then Destinations > Treasure Island',
  [{at:0,stage:step(other),timeout:20},{at:.5,stage:step(ti),timeout:20}],['completed','completed'],
  both(stopped,arrived(0,other),arrived(1,ti),at(1)),{limit:900});
 await run('destlist-id-not-on-the-map-is-held','a list step whose id is not in the places file',
  [{at:0,stage:destinationStage({id:'way/0',name:'Treasure Island'}),timeout:20}],['unsupported'],reason(0,/The chosen destination is not on this map/));
 await run('destlist-exploration-mode-refuses','a list step sent in exploration mode',
  [{at:0,stage:step(ti),timeout:20}],['unsupported'],reason(0,/only planned in safety mode/),{mode:'exploration'});
}finally{
 worker.close();
 const file=new URL('./results/destinations-regression-summary.json',import.meta.url);
 let kept=[];try{kept=JSON.parse(await readFile(file,'utf8')).filter(x=>!summary.some(y=>y.name===x.name));}catch{}
 await writeFile(file,JSON.stringify([...kept,...summary],null,2));
}
if(summary.some(x=>!x.passed))process.exitCode=1;
