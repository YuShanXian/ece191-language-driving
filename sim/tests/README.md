# Tests

Three tiers. All of them write only to the ignored folder `sim/tests/results/`.

| Tier | Command (from the repository root) | Needs |
|---|---|---|
| Fast | `npm --prefix sim test` | Node, the Python environment |
| Map gates | `npm --prefix sim run gates` | the same, and the nuPlan map |
| Browser | `npm --prefix sim run smoke` | a running test server, Playwright for Node, an installed browser |

`npm` only starts the scripts: `node sim/tests/run-unit.cjs`, `node sim/tests/run-gates.cjs` and
`node sim/tests/browser/smoke.cjs` do the same. Python is the one configured by `ECE191_PYTHON`, or the repo `.venv`
(see [the settings](../README.md#settings)). For an existing WSL environment:

```powershell
$env:ECE191_PYTHON='["wsl.exe","--exec","/path/to/environment/bin/python"]'
$env:ECE191_DATA_ROOT='C:\path\to\folder-with-data'    # the map gates and the server only
```

## Fast tier

Every `unit/*.test.mjs` with Node's test runner (queue timing, motion, stop headlines, multi-phase recovery, review
storage), then `unit/test_contract_geometry.py` (action contract, parser adapters with controlled replies, synthetic
geometry, scene metadata). No map, no browser, no language model.

## Map gates

`run-gates.cjs` runs the 20 gates of the v53 test suite one after the other and stops with exit code 1 if any fails.
It first builds a cache of each of the seven scenes (`results/sceneN-safe.pkl`, about 37 MB each, some ten seconds
each; delete them after changing the map reader or the scene metadata). A full run took about six minutes on the
development PC. `--only name1,name2` runs named gates, `--list` prints the names, `results/gates.log` holds the
output and `results/gates-summary.json` the exit code per gate.

| Gate | What it drives or checks | Cases |
|---|---|---|
| `safety_regression.mjs` | Safe mode: mapped routes, U-turn rules, refusals, cancel and timeout behaviour | 33 |
| `uturn_regression.mjs` | U-turn from an outer lane as one task with sub-steps | 8 |
| `turn_task_regression.mjs` | Turns and straight exits that need lane changes first | 9 |
| `safe_steps_regression.mjs` | Reaching the goal in several safe steps: merges, detours, dead-end reverse | 14 |
| `junction_regression.mjs` | "this / next / second" intersection, light, stop sign | 13 |
| `doplan_regression.mjs` | Ten doPlan-style instructions from recorded poses | 10 |
| `places_regression.mjs` | Trips to named places, turns into a place, landmark timing | 17 |
| `wording_regression.mjs` | A careless sentence drives like its clean wording | 11 |
| `destinations_regression.mjs` | Trips chosen from the destination list, cancel inside a lane change | 8 |
| `backout_regression.mjs` | Out of a dead end and on to the goal | 14 |
| `camera.test.mjs`, `place_pins.test.mjs` | Map view state, pin layout (no map needed) | 15, 13 |
| `deadend_reverse_unit.py`, `pullover_unit.py` | Dead-end reverse with merges off; pull-over never stops in an intersection | 2, 2 |
| `language_policy_unit.py`, `junction_language_unit.py` | What happens to leftover words; intersection wording | 43, 12 |
| `places_unit.py`, `destinations_unit.py`, `backout_unit.py` | Name matching, list entries, dead-end geometry | 31, 14, 35 |
| `independent_audit.py` | Reads every drive the ten driven suites recorded and checks the car body against the map surfaces with its own code | 133 drives |

The ten `.mjs` suites drive through the production queue, vehicle and planner code (`interaction_runner.mjs` imports
`web/pipeline.js` and `web/motion.js`; `cached_worker.py` starts `worker.py` on the cached scenes). The audit must
run after them, which `run-gates.cjs` takes care of.

`places_unit.py` has one more case (32) when `ECE191_DOPLAN_TEXTS` names a JSON-lines file with a `text` field per
real doPlan instruction: it then checks that the spelling correction leaves real instructions alone. The doPlan texts
are not in this repository ([why](../../docs/DATA.md)).

Last full run for this repository, 2026-12-01: 20 gates, 0 failed, with the case counts above; the audit covered 133
drives and 150,486 body outlines with none outside mapped space.

### Fixtures

| File | Content |
|---|---|
| `fixtures/feasible-fixtures.json` | 66 planner requests (start pose and step) with the status, action and length of the answer that the safety suite compares against. Reduced from the 5.7 MB planner output the project's suite reads: full route geometry is kept only for the two cases a test replays |
| `fixtures/uturn-task-fixtures.json`, `fixtures/turn-task-starts.json` | Start poses of the U-turn and turn tasks |
| `fixtures/wording-parses.jsonl` | 26 sentences written by the project, each with the parse a language model gave (model name and prompt hash), so the wording suite needs no model |
| `fixtures/u_turn-*.json`, `fixtures/user-step8-*.json` | Recorded request and answer of two early multi-phase failures and their fixes, used by the fast tier |

### Measurements that are not gates

Each asks the planner for many routes and records what it finds; nothing is driven and nothing fails a build.
Run them with the configured Python from the repository root, after the scene caches exist.

| Script | Question |
|---|---|
| `destination_sweep.py <start> <part> <parts>`, then `... <start> merge` | Which of the 751 list entries get a checked route from one start |
| `key_place_sweep.py <start> ...` | Can each of the 50 pinned places be reached from a start |
| `key_place_chain.py [start]` | A tour of the 50 places, each leg from where the last one ended |
| `arrival_exit_survey.py` | After arriving at a place, can the car leave again |
| `planner_memory.py [start]` | Does the planner process grow with every trip (Linux or WSL) |

## Browser check

Start a server of your own on a spare port, with the map configured, then run the check against it:

```powershell
$env:DEMO_PORT='8791'; node sim/server.cjs          # first terminal
node sim/tests/browser/smoke.cjs                    # second terminal; ECE191_TEST_URL, default http://localhost:8791
```

It needs Playwright for Node (installed locally, or an existing installation on `NODE_PATH`) and a browser channel
(`ECE191_BROWSER_CHANNEL`, default `msedge`). It loads the page, selects the "Multi-light road" start, clicks a
direct lane change, chooses a destination from the list (`ECE191_TEST_PLACE`, default Treasure Island), waits for
"Arrived at ...", and opens the review subset. No language model is called. It refuses to run against port 8775.

`browser/audit_browser_session.py` then checks that run from the server's own trace (`logs/`), independently of what
the page showed: order of the instructions, every recorded pose on its installed route, the body inside mapped
space, the arrival lane of the chosen place, and telemetry every 5 s. Its docstring gives the arguments.

## What is no longer here

The v31 to v40 test scripts that the first import of this repository carried (56 files in `unit/` and `browser/`,
among them `engine_regression.py`, `semantic_regression.py`, the recorders and the Python browser gates) were
replaced by the v53 suite above; the runner and the cached worker now sit one level up in their v53 form. The
project no longer runs the old scripts, their expectations describe planner behaviour that later versions changed
on purpose, and they were not shown to pass or fail against v53. They remain in the git history. One expectation of
the fast tier was changed with them: a condition on signal colour used to hold a step and is now dropped with a
note, while a condition the language policy has no rule for still holds it
(`unit/test_contract_geometry.py`). The project's Python Playwright page checks of v51 (map, U-turn, places,
wording) were not ported; `smoke.cjs` is the page check here.
