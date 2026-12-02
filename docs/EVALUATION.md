# Evaluation and limits

Two kinds of evidence, kept apart: how well the system follows instructions written by other people (the doPlan
evaluation), and engineering checks that the code does what it is meant to do (the tests).

## Instructions written for real drives (doPlan)

Full report: [`evaluation/doplan/REPORT.md`](../evaluation/doplan/REPORT.md). How it was produced:
[`evaluation/doplan/README.md`](../evaluation/doplan/README.md).

An instruction counts as **completed and verified** when the program, started from the recorded car's pose, drove
every parsed step, and the project's checker found that drive consistent with the parsed steps.

| Set | Parser | Completed and verified |
|---|---|---|
| G: 84 instructions on 11 recordings, the set the language rules were written from | claude-haiku-5-5 | 74 of 84 (88%) |
| G | GPT 6 sol | 72 of 84 (86%) |
| **G2: 70 instructions on 25 recordings that no rule was written from, scored once** | GPT 6 sol | **39 of 70 (56%)** |

The two belong together. G shows that the rules do what they were written to do; G2 is the estimate for
instructions the system has not seen. Quoting the 86% to 88% without the 56% would overstate the system.

What separates G2 from G, from the report:

- **Longer instructions.** An instruction counts only when every step finishes. With one step, 29 of 35 are
  verified on G2 (54 of 57 on G with the same parser); with three or more steps, 1 of 14 (3 of 5 on G).
- **Why the 25 G2 instructions that were not completed stop:** the planner cannot do a lane change or turn from
  that pose, 10; wording or a feature the system has no meaning for, 7; traffic lights (none mapped ahead, or too
  close to stop), 5; a right turn into a place whose mapped way in starts differently, 3.
- Six more G2 drives did every step and are rejected by two known defects of the checker. The reported number
  keeps the checker as it was.

Other measurements:

| Measurement | Result |
|---|---|
| Text only, held-out T_test (150 instructions, four cities): every step passes the checks that do not depend on the car's position | 71%; Las Vegas recordings only: 80% |
| Text only, development set T_dev (150) | 70% |
| Set G rewritten carelessly by rule: no capitals or punctuation / typing slips / spoken filler | 74 / 73 / 75 of 84 (as written 74); before the careless-wording rules: 74 / 64 / 69 |
| Set G before the language rules (v48), with them (v49), with place names (v50) | 20, 54, 74 of 84 |

Caveats that apply to all of it:

- **The checker is the project's own.** It is not an independent judge, and nobody has measured how often it
  accepts a drive that did the wrong thing.
- **Small sets.** One instruction is 1.2 points on G and 1.4 on G2; 33 of G's 84 instructions are on one recording.
- **Text-only numbers are upper bounds.** A plan that passes can still be refused on the road: 80% against 56% on
  G2.
- **Careless wording** was produced by a rewriting script and parsed with one model. It is not text that other
  people typed. 75 against 74 is noise.
- **No other road users, no signal colours.** A request that depends on them counts as satisfied by the map
  maneuver alone.
- **Version.** The numbers were measured with v51. v53 (this repository) was scored again from the saved parses
  as a regression check, with the same results (74, 72, 39); the text-only sets and the careless wordings were not
  scored again.
- **No comparison with another system** has been made, including the MTR selection approach. A shared comparison
  needs the same scenes and instructions; the sets are listed by annotation id for that purpose.

## What the tests establish

They are engineering checks: the planner's routes stay on the mapped road, steps complete in order, refusals are
refusals. They are not a success rate.

Run for this repository on 2026-12-01, with the code of this repository and the map outside it
([commands](../sim/tests/README.md)):

| Check | Result |
|---|---|
| Fast tier (`npm --prefix sim test`) | 37 JavaScript tests and 10 Python tests pass |
| Map gates (`npm --prefix sim run gates`) | 20 gates, 0 failed |
| Independent audit inside the gates | 133 drives, 150,486 body outlines, none outside mapped space |
| Browser check on a test server | 8 checks pass: page loads, a direct lane change completes, a trip chosen from the destination list arrives |
| Audit of that browser session from the server's trace | passed: 260 recorded poses, none off its route, no body outside mapped space |
| Scene 01 built by this repository's code, compared with the project's own cache of it | identical lane graph and geometry |
| `sim/tools/build_places.py`, `build_not_slips.py` | reproduce the committed place table and word list byte for byte |

Not tested here: a typed sentence through a live language model (the parser adapters were exercised with
controlled replies only), a fresh installation of the Python dependencies, and Linux or macOS without WSL.

## Reach of the destination list

Measured with the planner alone, one call per trip, nothing driven (`sim/tests/destination_sweep.py`,
`key_place_sweep.py`, `arrival_exit_survey.py`):

- From each of two starts (the Scene 01 default start and the "Multi-light road" test start), a checked route was
  found to 728 of the 751 listed places. The same 23 are missed from both.
- All 50 pinned places get a route from the "Multi-light road" start.
- 761 of the 2,035 arrival points lie in a dead end of the map (a forecourt whose lanes lead in and never out).
  Every one of them has a checked way to back out.

The second and third item were run again from this repository on 2026-12-01 with the same result. The full list
sweep (751 planner calls per start) is the project's own v53 measurement; from this repository only its first
fortieth was run (19 of 19 found).

## Limits

- Geometry only. Staying on the mapped road is not safety among traffic.
- One map, one city. Place names for other cities are not in the table.
- The search is bounded in time. A refusal is not a proof that no route exists, and a trip that exists can be
  reported as not found.
- The map has gaps (a missing straight connection, forecourts without an exit, lights that are not mapped). The
  planner works around some of them with lane changes, merges, detours and backing out, and refuses the rest.
- The language model is used as its maker delivers it. Its answers vary slightly between runs, and its availability
  is outside this repository.
- The review page's six examples are recordings of an earlier version (v40). They show the page, not a result.

Three of those v40 recordings, as the page looked then:

![A right turn followed by a stop, v40 page](images/turn-right.png)

![Lane change after going straight, v40 page](images/lane-change.png)

![Ordered right and left lane changes, v40 page](images/ordered-lanes.png)
