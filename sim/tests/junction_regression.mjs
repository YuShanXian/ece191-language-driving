// v48: named intersections. "This one", "the next", "the second light", and
// sequences that count intersections from where the previous step ends.
import {writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInteraction} from './interaction_runner.mjs';
import {directStage} from '../web/pipeline.js';
const {PlannerWorker}=createRequire(import.meta.url)('../worker-client.cjs');
const worker=new PlannerWorker({script:fileURLToPath(new URL('./cached_worker.py',import.meta.url))});
const summary=[];const only=process.argv.slice(2);
const at=(action,trigger,value,text='')=>({...directStage(action),source_clause:`${action} ${text}`.trim(),trigger,trigger_value:value,trigger_text:text});
const midblock={xy:[617.0206150112339,3251.3259401866676],heading:1.0298,speed:0,node_id:'L63251',target_speed_mps:5.555556};
async function run(name,scene,inputs,expected,check,{state,limit=300}={}){
 if(only.length&&!only.some(x=>name.startsWith(x)))return;
 const r=await runInteraction(worker,{name,scene,state,latency:.1,limit,afterCompletionSeconds:3,inputs});
 await writeFile(new URL(`./results/${name}.json`,import.meta.url),JSON.stringify(r));
 const statuses=r.outcomes.map(x=>x.status);
 const extra=check?check(r):true;
 const passed=JSON.stringify(statuses)===JSON.stringify(expected)&&!r.findings.length&&extra===true;
 summary.push({name,passed,expected,statuses,sources:r.outcomes.map(x=>x.source),reasons:r.outcomes.map(x=>x.reason),check:extra,findings:r.findings});
 console.log(JSON.stringify({name,passed,statuses,sources:r.outcomes.map(x=>x.source),check:extra,findings:r.findings.map(f=>f.kind)}));
}
const reverseFree=r=>!r.events.some(e=>e.type==='task_step_completed'&&e.task_action==='reverse')||'unexpected reverse';
try{
 // Scene 01 waits at a traffic light in a left-turn lane: no permitted U-turn at THIS intersection.
 await run('uturn-this-intersection-rejected-scene1',1,[{at:0,stage:at('u_turn','intersection',0,'at this intersection'),timeout:8}],['unsupported']);
 await run('uturn-right-here-rejected-scene1',1,[{at:0,stage:{...directStage('u_turn'),constraints:['right here']},timeout:8}],['unsupported']);
 // ... but at the next one, after merging right and crossing.
 await run('uturn-next-intersection-scene1',1,[{at:0,stage:at('u_turn','intersection',1,'at the next intersection'),timeout:12}],['completed'],
  r=>r.outcomes[0].source==='J_UTURN_L67723_L64593'||'wrong U-turn spot');
 await run('left-at-this-light-scene1',1,[{at:0,stage:at('turn_left','traffic_light',0,'at this light'),timeout:8}],['completed'],r=>r.outcomes[0].source==='C63948'||'wrong connector');
 await run('right-at-next-intersection-scene1',1,[{at:0,stage:at('turn_right','intersection',1,'at the next intersection'),timeout:12}],['completed'],
  r=>r.outcomes[0].source==='C70254'||'not the next intersection');
 // Mid-block, 78 m before a light.
 await run('right-at-next-light-midblock',1,[{at:0,stage:at('turn_right','traffic_light',1,'at the next light'),timeout:12}],['completed'],null,{state:midblock});
 await run('uturn-next-light-rejected-midblock',1,[{at:0,stage:at('u_turn','traffic_light',1,'at the next light'),timeout:8}],['unsupported'],null,{state:midblock});
 await run('uturn-unqualified-midblock',1,[{at:0,action:'u_turn',timeout:12}],['completed'],reverseFree,{state:midblock,limit:500});
 await run('lane-right-after-light-midblock',1,[{at:0,stage:at('lane_change_right','traffic_light',1,'after the light'),timeout:12}],['completed'],
  r=>{const e=r.events.find(x=>x.type==='task_step_started'||x.type==='completed');return true;},{state:midblock});
 await run('pull-over-after-light-midblock',1,[{at:0,stage:at('pull_over','traffic_light',1,'after the light'),timeout:12}],['completed'],null,{state:midblock});
 // Sequence: turn right, then the next left counted from the end of the right turn.
 // "Take the next left" = the next left that exists; "left at the next intersection" is strict, and
 // here the next intersection (8 m after the right turn, a driveway) has no left turn.
 await run('right-then-take-next-left-midblock',1,[{at:0,action:'turn_right',timeout:12},{at:.2,action:'turn_left',timeout:12}],
  ['completed','completed'],reverseFree,{state:midblock,limit:500});
 await run('right-then-left-at-next-intersection-midblock',1,[{at:0,action:'turn_right',timeout:12},{at:.2,stage:at('turn_left','intersection',1,'at the next intersection'),timeout:12}],
  ['completed','unsupported'],r=>/next intersection/.test(r.outcomes[1].reason||'')||'reason does not name the intersection',{state:midblock,limit:400});
 // v49: stopping at a light is supported; here the road simply has no further light after the one the car waits at.
 await run('stop-at-next-light-none-ahead-scene1',1,[{at:0,stage:at('stop','traffic_light',1,'at the next light'),timeout:5}],['unsupported'],
  r=>/more traffic light/.test(r.outcomes[0].reason||'')||'reason does not say that no further light is mapped');
}finally{worker.close();await writeFile(new URL('./results/junction-regression-summary.json',import.meta.url),JSON.stringify(summary,null,2));}
if(summary.some(x=>!x.passed))process.exitCode=1;
