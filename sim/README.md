# Language-guided driving simulation

Release `0.53.0` (v53): the program as it runs in the project's own demo, made portable. Every path it needs comes
from the settings below. A sentence, a button or a chosen destination becomes ordered driving steps; a planner turns
each step into a checked path on the nuPlan Las Vegas lane map; the page drives a car along it. It uses map geometry
only. It does not model other road users, signal colours or vehicle dynamics.

## Run

From the repository root, with Node.js and Python installed:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r sim/requirements.txt
node sim/server.cjs
```

On Linux or macOS use `.venv/bin/python`. Node needs no packages to serve the page or to run the tests.
Put the nuPlan map where [DATA.md](../docs/DATA.md) says, or point `ECE191_DATA_ROOT` at a folder that has it.
Open <http://localhost:8775>. The first scene load reads the whole map and takes roughly ten seconds.
The service binds locally. Stop the server with Ctrl+C.

What works without a language model: the direct buttons, the destination list, the destinations on the map, and the
`/review` page. A typed sentence needs a provider command-line tool that is installed and logged in on your machine
(`parser/demo-models.json` lists the models the project used; it is a record, not a promise that you have access).

## The page

- **Instruction box.** Type a sentence and send it. The examples list holds 28 sentences; choosing one only fills the
  box. "Use that start" puts the car where the examples were tried (the test start "Multi-light road").
- **Destinations.** A collapsible list of the 751 places the map knows, in seven groups, with a filter. A click queues
  one trip to exactly that place. 50 big places are also pins on the map: "Show all 50 destinations" zooms out, and a
  click on a pin queues the same trip.
- **Direct buttons** (collapsed by default): go straight, turn left or right, lane changes, leftmost or rightmost
  lane, U-turn, reverse, pull over, stop, resume, drive on.
- **Instruction queue.** Steps run in order. A step that cannot be driven says why and stays visible. A step with no
  route before the waiting limit is marked as not executed and the next one starts.
- **Map.** Drag, zoom with the wheel or the buttons, "Follow car" to recentre.
- **Driving mode.** Safe mode is the default and is what every result in this repository was measured with.
  Exploration mode keeps the older behaviour that infers missing junction links; places are refused there.
- **Test starting point.** Fixed poses that make particular cases easy to reach (a dead end, a hotel forecourt, a
  lane that needs two changes before a U-turn). They are starting poses, not routing rules.

## How a step becomes a path

1. **Parse** (`parser/`). The language model fills the action contract (`engine/schema.json`) with ordered steps. It
   does not see the map and does not choose a path.
2. **Sort the words** (`engine/normalize.py`, `engine/language_policy.py`). Words the map can use stay on the step: an
   intersection, a traffic light or a stop sign ("at the second light"), a lane, a distance, a named place. Repeats
   and manner words are dropped. Conditions on other road users, signal colour and hazards are dropped with a note on
   the step, because the simulator has none of them. Steps that are only about another vehicle are skipped with a
   note. Anything else holds the step and names the words that are the problem.
3. **Places** (`engine/places.py`, `engine/destinations.py`). `engine/places-las-vegas.json` joins OpenStreetMap's
   named places to the lane map and gives each place its arrival lanes: the slowest mapped lanes near it, on its own
   side of the street. A place can be a destination, the place a turn leads into, or a landmark that times a lane
   change.
4. **Careless wording.** Politeness and filler are not conditions. A misspelt big place, or a slip in one of the words
   the engine itself reads ("the rigth lane"), is put right when it is one slip from exactly one known word, and never
   when it is a real English word (`engine/not-slips.txt`). The step then says "matched despite the spelling".
5. **Plan** (`engine/planner.py`, `engine/safe_task.py`). In safe mode the planner uses the map's own lanes and
   connectors and tries, in this order: the direct exit; ordinary lane changes before the junction; a late merge into
   the neighbouring lane's own path at the junction (`engine/merge.py`); a merge and then the next junction; a detour
   around the block; and, in a mapped dead end only, backing out along the way in (`engine/reversing.py`). A U-turn is
   made from the innermost lane at a mapped intersection. If nothing passes the checks within the search limits, the
   step is refused with a reason.
6. **Check** (`engine/safety.py`). Every route is validated before it is returned: the body of the car (4.8 m by
   2.0 m) stays on the mapped road, lane changes go between corresponding mapped lanes, steering stays within bounds.
7. **Drive** (`web/pipeline.js`, `web/motion.js`). One module owns the queue and one owns the pose. The car moves along
   the installed route by time and speed.

## Settings

| Setting | Default / purpose |
|---|---|
| `DEMO_PORT` | `8775`; choose another port for a second instance |
| `ECE191_PYTHON` | Repo `.venv` Python, falling back to Python on PATH; a JSON argv array is accepted, for example for WSL |
| `ECE191_DATA_ROOT` | Repo root; the folder that contains `data/nuplan/maps/...` |
| `ECE191_MAP_PATH` | Optional map file, relative to the data root or absolute |
| `ECE191_SCENES_ROOT` | `sim/data/scenes`, relative to the repo root |
| `DEMO_TRACE_ROOT` | `logs`, relative to the repo root: planner requests, events, parser records |
| `ECE191_REVIEW_ROOT` | `logs/reviews`: scores entered on the review page |
| `ECE191_REVIEW_DATA_ROOT` | `sim/review-data` |
| `ECE191_PARSER_PROMPT` | `sim/parser/prompt.txt` |
| `ECE191_CODEX`, `ECE191_CLAUDE`, `ECE191_GEMINI`, `ECE191_AGY` | Provider executable, when it is not on PATH |
| `ECE191_PLACE_LOCATOR`, `DETOUR_SLACK` | Planner settings; leave unset to reproduce the reported results |

Copy [`.env.example`](../.env.example) to `.env` and start with `node --env-file=.env sim/server.cjs`, or set the
variables in your shell. With WSL (`ECE191_PYTHON=["wsl.exe","--exec","/path/to/environment/bin/python"]`) the
launcher translates Windows paths and forwards the settings; a provider tool must then be installed in that Linux
environment too.

## Files

| Files | Responsibility |
|---|---|
| `server.cjs`, `runtime.cjs` | HTTP routes, settings, Python launch |
| `worker-client.cjs`, `worker.py` | The planner process and its request queue |
| `engine/runtime_paths.py` | The only place that turns settings into file locations |
| `engine/scene.py`, `map_data.py`, `topology.py`, `junction_index.py`, `road_class.py`, `test_starts.py` | Scene frame, whole-map read, lane graph, counted intersections, street or driveway, test starts |
| `engine/schema.json`, `contract.py`, `normalize.py`, `language_policy.py` | The action contract and what happens to the words |
| `engine/places.py`, `destinations.py`, `places-las-vegas.json`, `not-slips.txt` | Named places, trips to them, slips of spelling |
| `engine/planner.py`, `safe_task.py`, `turns.py`, `lane_changes.py`, `merge.py`, `reversing.py`, `routes.py` | Planning |
| `engine/safety.py`, `geometry.py` | The checks every route passes |
| `engine/junctions.py`, `junction_replan.py`, `recovery.py`, `three_point.py`, `intent.py`, `continuity.py` | Exploration mode and shared geometry |
| `parser/` | Prompt, model list, provider adapter, cleanup of the model's answer |
| `web/pipeline.js`, `motion.js`, `clock.js` | Queue, pose, time |
| `web/view.js`, `camera.js`, `place-pins.js`, `destinations.js`, `stop-status.js`, `motion-status.js`, `app.js` | Drawing, map view, pins, destination list, headlines, wiring |
| `web/review*.js`, `review-*.cjs`, `review-data/` | Review page, its storage, six recorded examples |
| `data/scenes/`, `tools/export_scenes.py` | Scene metadata and the tool that extracted it |
| `tools/build_places.py`, `tools/build_not_slips.py`, `tools/osm/` | Rebuild the place table and the word list from their sources |
| `tests/` | Fast tests, the 20 map gates, the browser check: see [tests/README.md](tests/README.md) |

## Limits

- No other road users, no signal colours, no dynamics. "Stop at the light" drives to the stop line of a mapped light.
- One map (the nuPlan Las Vegas Strip corridor); places come from one OpenStreetMap extract of 2026-11-19.
- Arrival lanes follow a rule over map speed limits, not surveyed entrances.
- Route search stops on a time budget, so a trip that exists can be reported as not found.
- A refusal means that no route passed the checks within the search limits. It is not a proof that none exists.
- Measured results and their caveats: [EVALUATION.md](../docs/EVALUATION.md).
