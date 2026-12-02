'use strict';
// Run every gate of the test suite against the real map, one after the other (several planner searches stop on a
// time budget, so a loaded machine could change what they find).
//
//   node sim/tests/run-gates.cjs [--only name1,name2] [--skip-caches] [--list]
//
// Needs the nuPlan Las Vegas map (ECE191_DATA_ROOT or ECE191_MAP_PATH, see docs/DATA.md) and the Python environment
// (ECE191_PYTHON or the repo .venv). Everything it writes goes to the ignored folder sim/tests/results:
// gates.log (all test output), gates-summary.json (exit code and seconds per gate), one JSON file per driven case, and
// the scene caches scene1-safe.pkl ... scene7-safe.pkl (about 37 MB each, built once; delete them after changing
// engine/map_data.py or the scene metadata).
const {spawnSync} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const {pythonCommand, repoRoot} = require('../runtime.cjs');

const here = __dirname;
const results = path.join(here, 'results');
// Order matters: the independent audit reads the result files that the ten driven suites write.
const suites = ['safety_regression', 'uturn_regression', 'turn_task_regression', 'safe_steps_regression',
  'junction_regression', 'doplan_regression', 'places_regression', 'wording_regression', 'destinations_regression',
  'backout_regression'];
const pages = ['camera.test', 'place_pins.test'];
const units = ['deadend_reverse_unit', 'pullover_unit', 'language_policy_unit', 'junction_language_unit', 'places_unit',
  'destinations_unit', 'backout_unit', 'independent_audit'];
const all = [...suites, ...pages, ...units];

const argv = process.argv.slice(2);
const flag = name => argv.includes(name);
const value = name => { const i = argv.indexOf(name); return i >= 0 ? argv[i + 1] : undefined; };
if (flag('--list')) { console.log(all.join('\n')); process.exit(0); }
const only = (value('--only') || '').split(',').map(x => x.trim()).filter(Boolean);
const unknown = only.filter(x => !all.includes(x));
if (unknown.length) { console.error('not a gate: ' + unknown.join(', ')); process.exit(2); }

fs.mkdirSync(results, {recursive: true});
const log = path.join(results, 'gates.log');
const summaryFile = path.join(results, 'gates-summary.json');
let rows = [];
if (only.length && fs.existsSync(summaryFile)) {
  rows = JSON.parse(fs.readFileSync(summaryFile, 'utf8')).filter(row => !only.includes(row.gate));
}
const stamp = () => new Date().toISOString().slice(0, 19) + 'Z';

function run(name, file, args, env) {
  const started = Date.now();
  fs.appendFileSync(log, `===== ${name}  ${stamp()}\n`);
  const r = spawnSync(file, args, {cwd: repoRoot, env, encoding: 'utf8', maxBuffer: 256 * 1024 * 1024, windowsHide: true});
  fs.appendFileSync(log, (r.stdout || '') + (r.stderr || '') + (r.error ? r.error.message + '\n' : ''));
  const code = r.error ? 1 : r.status;
  const seconds = Math.round((Date.now() - started) / 1000);
  fs.appendFileSync(log, `===== ${name} exit ${code}\n`);
  console.log(`${code === 0 ? 'pass' : 'FAIL'}  ${name}  (${seconds} s)`);
  return {gate: name, exit: code, seconds, finished: stamp()};
}
function gate(name, file, args, env) {
  if (only.length && !only.includes(name)) return;
  rows.push(run(name, file, args, env));
  fs.writeFileSync(summaryFile, JSON.stringify(rows, null, 2) + '\n');
}
const python = (script, args = []) => pythonCommand(path.join(here, script), args);

if (!flag('--skip-caches')) {
  for (let n = 1; n <= 7; n++) {
    if (fs.existsSync(path.join(results, `scene${n}-safe.pkl`))) continue;
    const c = python('build_scene_cache.py', [String(n)]);
    const row = run(`scene-cache-${n}`, c.file, c.args, c.env);
    if (row.exit !== 0) { console.error(`Scene ${n} could not be built: see ${log}`); process.exit(1); }
  }
}
for (const name of suites) gate(name, process.execPath, [path.join(here, name + '.mjs')], process.env);
for (const name of pages) gate(name, process.execPath, ['--test', path.join(here, name + '.mjs')], process.env);
for (const name of units) { const c = python(name + '.py'); gate(name, c.file, c.args, c.env); }

const failed = rows.filter(row => row.exit !== 0);
const line = `gates: ${rows.length} recorded, ${failed.length} failed${only.length ? ` (this run: ${only.join(', ')})` : ''}`;
fs.appendFileSync(log, line + '\n');
console.log(line);
process.exit(failed.length ? 1 : 0);
