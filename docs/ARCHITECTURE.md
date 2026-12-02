# Architecture

The map-based approach in [`sim/`](../sim/README.md). The other approach of the project, language-guided selection
among MTR's predicted paths, lives in [its own repository](../approaches/mtr-selection/README.md).

```mermaid
flowchart LR
  L[Sentence] --> P[Language model: parse]
  P --> C[Ordered steps in the action contract]
  B[Direct button] --> C
  D[Destination list or map pin] --> C
  C --> N[Normalize and language policy]
  N --> Q[Instruction queue]
  Q --> G[Planner]
  S[Current pose and speed] --> G
  M[nuPlan lane map] --> G
  O[Place table from OpenStreetMap] --> N
  O --> G
  G --> V[Route validator: body, lanes, steering]
  V --> T[Vehicle: motion along the route]
  T --> S
  T --> Q
  T --> R[Traces and review page]
```

**Parse.** `sim/parser/parser_backends.py` calls a provider's command-line tool with `parser/prompt.txt` and the
schema `engine/schema.json`. The model returns ordered steps: an action, when it starts (now, after the previous
step, at an intersection, a light or a stop sign, with a count), a lane, a distance, a place, and the words it could
not place. The model never sees the map and never chooses a path. Buttons and the destination list produce the same
kind of step without a model.

**Normalize and language policy.** `engine/normalize.py` turns the parse into the steps the queue holds;
`engine/language_policy.py` decides what happens to words the map cannot use. Repeats and manner words are dropped.
Conditions on other road users, signal colour and hazards are dropped and shown as a note, because the simulator
has none of them. Steps that are only about another vehicle are skipped with a note. A phrase that names a mapped
place becomes the step's place. Anything else holds the step and names the words. Politeness and filler are not
conditions, and a typing slip in a word the engine reads is put right only when the correction is unambiguous.

**Map.** `engine/map_data.py` reads the whole nuPlan Las Vegas map; `engine/scene.py` places it in a local frame
around the start pose; `engine/topology.py` builds the lane graph (lanes, connectors, neighbours, forks, side
entries). `engine/junction_index.py` groups connectors into the intersections people count ("the second light"):
plain, signalled and stop-sign intersections count, lane branches and merges do not. `engine/road_class.py` tells a
street from a driveway mouth by the map's speed limits.

**Places.** `engine/places.py` resolves a phrase to an entry of `places-las-vegas.json` (exact name, part of a
name, one slip in a big place's name, a kind near the car) and `engine/destinations.py` turns it into a step: a trip
to the place's nearest arrival lane by driving distance, a turn into the place, or a landmark that times another
step.

**Planning.** `engine/planner.py` dispatches each step. In safe mode (the default) it uses only the map's own lanes
and connectors, and `engine/safe_task.py` searches for a sequence that reaches the goal instead of refusing when
the direct move is missing. The order: the direct exit; ordinary lane changes before the junction
(`lane_changes.py`); a late merge into the neighbouring lane's own path at the junction (`merge.py`); a merge and
then the next junction; a detour around the block with a bounded number of turns; and, only from a mapped dead end,
backing out along the way in and stopping clear of the intersection behind (`reversing.py`). A U-turn starts from
the innermost lane at a mapped intersection. A step that names a particular intersection is refused when that
intersection cannot do it. The search stops on time budgets, so a refusal means "nothing passed the checks within
the limits", not "impossible". Exploration mode keeps the older behaviour that infers junction links the map lacks.

**Checks.** `engine/safety.py` validates every route before it leaves the planner: the body of the car (4.8 m by
2.0 m) stays on mapped lanes, and on mapped intersection area only during a declared merge or U-turn; a lane change
joins corresponding mapped lanes; steering stays within bounds; a reverse does not newly enter an intersection or
a crosswalk, with the dead-end back-out as the one declared exception. These are statements about map geometry.
They are not a claim of safety among traffic.

**Queue and vehicle.** In the browser, `web/pipeline.js` owns the instruction queue (order, waiting limits,
cancel, replace, late planner answers) and `web/motion.js` owns the pose (motion along the installed route by time
and speed, zero speed between forward and reverse). `web/camera.js` owns the map view, `web/destinations.js` the
destination list, `web/place-pins.js` the layout of the pins; none of them touches the pose or the queue. This is
geometric playback, not a dynamics simulation.

**Service and review.** `server.cjs` serves the page and hands planning to one long-lived Python process
(`worker.py`). It writes every planner request and page event under `logs/`. `review-api.cjs` serves the bundled
replays and stores scores locally.

**Tests and evaluation.** The tests drive the same queue, vehicle and planner code outside the browser
(`sim/tests/interaction_runner.mjs`), and an independent audit re-checks every recorded drive against the map
surfaces with its own code. The doPlan evaluation ([`evaluation/doplan`](../evaluation/doplan/README.md)) starts the
same code from the recorded car's pose and compares the drive with the parsed steps.
