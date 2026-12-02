# Language-guided driving: from a passenger's sentence to a checked drive on a real road map

![A trip chosen from the destination list, driven on the nuPlan Las Vegas lane map](docs/images/destination-trip.png)

UCSD ECE 191, Fall 2026, Group 4: Hyungjun Doh and Yushan Xian. Project: *Language-Guided Planning for Self-Driving
Cars*.

## Problem

A passenger says "after the second light, move over to the right lane and drop me off", or "take me to Treasure
Island". The car should do those things, in that order, on real roads. A trajectory predictor does not offer that
interface by itself: its likely futures may not contain the requested maneuver, and picking a path does not show
that the requested sequence was carried out. [Problem statement](docs/PROBLEM.md)

## Two approaches, in parallel

| | Language-guided MTR selection (Doh) | Map-based planning (Yushan) |
|---|---|---|
| Idea | A frozen pretrained MTR model predicts five candidate paths; a Word2Vec intent classifier re-ranks them | A language model turns the sentence into ordered discrete actions; a deterministic planner builds a checked path for each on the lane map |
| Code | <https://github.com/hdoh-ucsd/ece191-language-guided-planning> | This repository: [`sim/`](sim/README.md), [`evaluation/doplan/`](evaluation/doplan/README.md) |

Both continue as parts of one project. The map-based track began with MTR candidates as well and moved to the lane
graph because the requested maneuver was often not among the predicted futures; the team did not drop MTR.
[More on the two approaches](approaches/mtr-selection/README.md)

## What this repository's system does

Version v53 of the simulation, the same program the project demonstrates:

- **Sentences.** A language model parses a typed sentence into ordered steps. It never sees the map and never
  chooses a path.
- **Intersections by name.** "At this light", "at the next intersection", "after the second light", "at the stop
  sign" pick one mapped intersection; a step that this intersection cannot do is refused there.
- **Places.** 751 named places from OpenStreetMap, joined to the lane map: "take me to the Luxor", "turn right into
  Treasure Island", "after you pass Treasure Island, move over". A destination list and 50 pins on the map queue
  a trip without any language model.
- **Careless wording.** Typing slips in place names and common words, filler and politeness do not hold a step; a
  real word is never "corrected".
- **Safe steps instead of a refusal.** When the direct move is missing, the planner looks for lane changes, a late
  merge at the junction, a detour around the block, or, in a mapped dead end, a way to back out.
- **Checks.** Every route is validated before it is driven: the car's body stays on the mapped road, lane changes
  join corresponding lanes, steering stays within bounds.
- **Queue.** Steps run in order from the car's current state, with waiting limits, cancel and replace; a step that
  cannot be driven says why.

[Architecture](docs/ARCHITECTURE.md)

## Results

Instructions that people wrote for recorded drives ([doPlan](https://github.com/Mi3-Lab/doPlan)), driven from the
recorded car's pose and checked step by step:

| Set | Completed and verified |
|---|---|
| G: 84 instructions, the set the language rules were written from | 74 of 84 (88%) with claude-haiku-5-5, 72 of 84 (86%) with GPT 6 sol |
| **G2: 70 instructions on 25 new recordings, scored once** | **39 of 70 (56%)** with GPT 6 sol |

Read the two together: G shows the rules do what they were written for, G2 is the estimate for unseen
instructions. Text only (no driving), 71% of a held-out set of 150 pass the planner's position-independent checks.
With set G rewritten carelessly by rule, 73 to 75 of 84 complete. The checker is the project's own, the sets are
small, and the simulator has no other road users or signal colours.
[Evaluation and limits](docs/EVALUATION.md) · [Full report](evaluation/doplan/REPORT.md)

## Quick start

Install Node.js and Python, then from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r sim/requirements.txt
node sim/server.cjs
```

On Linux or macOS use `.venv/bin/python`. Node needs no packages.

Before planning, obtain the nuPlan Las Vegas map and place it at
`data/nuplan/maps/us-nv-las-vegas-strip/9.15.1915/map.gpkg`, or point `ECE191_DATA_ROOT` at a folder that has it
([DATA.md](docs/DATA.md)). Open <http://localhost:8775>. The direct buttons, the destination list and the map pins
work without a language model; a typed sentence needs a provider command-line tool configured on your machine
([sim setup](sim/README.md), [`.env.example`](.env.example)). <http://localhost:8775/review> shows six recorded
examples without the map.

## Tests

```powershell
npm --prefix sim test         # fast: no map, no browser, no language model
npm --prefix sim run gates    # 20 gates on the real map, about six minutes
```

[Test tiers and the browser check](sim/tests/README.md)

## Limits

- Map geometry only: no other road users, no signal colours, no vehicle dynamics, no real vehicle.
- One map (the nuPlan Las Vegas Strip corridor).
- The route search is bounded in time: a refusal is not a proof that no route exists.
- Longer instructions fail more often: every step has to finish.

## Repository map

```text
README.md             This page
LICENSE               MIT for the project's code; external data keeps its own terms (docs/DATA.md)
.env.example          Settings
docs/                 Problem, architecture, data and licenses, evaluation
approaches/           The MTR selection approach: where it lives and how the two relate
sim/                  The program: server, planner engine, page, parser, tools, tests, review subset
evaluation/doplan/    The doPlan evaluation: code, report, sets as ids, result summaries
```

Place names: OpenStreetMap data © OpenStreetMap contributors, ODbL 1.0. Maps and recordings: nuPlan, not included.
