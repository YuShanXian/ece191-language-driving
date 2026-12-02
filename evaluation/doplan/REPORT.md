# doPlan evaluation of the language-to-driving pipeline (demo v48 to v51)

2026-11-19; the held-out driven set G2 was added on 2026-11-27 and a regression check with v53 on 2026-11-29 (their
own sections below).

This is the report of the project's working folder, edited for this repository on 2026-12-01. No number was changed.
What was edited: instruction texts quoted from doPlan are replaced by a description and their annotation ids, because
the doPlan repository carries no license file; paths point into this repository; the section on the v53 check and the
section "Reproduce" were rewritten. Files this report names that hold instruction texts (the sets with their texts,
the parses, the cases and the drives) are not in the repository: [README.md](README.md) says what is, and how to
make the rest again.

## What was asked and what came out

Question from the project's mentors (2026-11-17): the novelty is taking messy natural language to a discrete action space
that drives; show that it is robust and that it generalizes. doPlan's instructions, written by annotators for recorded
drives, are the test.

| | v48 (deployed) | v49 | v50 |
|---|---|---|---|
| Instructions on recorded drives that the demo completes, checked on its own drive (set G, 84) | 20 (24%) | 54 (64%) | **74 (88%)** |
| Text-only pass rate, development set (T_dev, 150) | 19% | 59% | 70% |
| Text-only pass rate, held-out set (T_test, 150) | 23% | 61% | **71%** |
| ... held-out set, Las Vegas clips only (71) | | | 80% |

Nothing was trained. The gain comes from two changes between the language parser and the map planner:
v49 decides what to do with the words a parse keeps but a map cannot use; v50 gives the map place names.
The parser prompt was changed once (v49) and is the same for v49, v50 and v51.

v51 leaves this table as it is. It is about the same requests typed carelessly (section "Careless wording"): with
typing slips, set G goes from 64 to 73 completed of 84, with spoken filler from 69 to 75; as written it is 74.

**Held-out check (2026-11-27).** Every number in the first row above is measured on the instructions the rules were
written from. On G2, 70 instructions from 25 recordings that nothing was written from, v51 completes and verifies
**39 (56%)**; the same parser gives 72 of 84 (86%) on G. The 88% does not carry over to unseen instructions. Section
"Held-out driven set G2" says what fails.

## Data

- Instructions: doPlan `release_annotationsV1.csv` (github.com/Mi3-Lab/doPlan, commit 99b684b): 5,198 non-blank
  instructions on 990 clips.
- Recorded driving: the 11 nuPlan Las Vegas logs that were on the project PC (`data/nuplan/db` under the data root;
  their names are in `data/sets.json`, key `G_logs`).
- Sets (`data/sets.json`, seed 20261119):
  - **G**: all 84 instructions on the 11 local logs. Each has the text and the real car's trajectory.
    33 of the 84 are on one clip (a hotel forecourt), so G is small and uneven.
  - **T_dev**: 150 unique instructions from other clips, used while iterating.
  - **T_test**: 150 unique instructions from clips used by neither G nor T_dev. Scored after v49 and after v50;
    its instructions were not read for design, except 40 random plans read once after v49 to judge acceptability.
  - T_dev and T_test are text only and include Boston, Pittsburgh and Singapore clips (about half).
- Time alignment: doPlan video frame k is lidar sweep 22+4k (5 frames per second), checked against the 5 local `gps.csv`.

## Method

1. **Parse** with the project's parser contract (same prompt file, schema and canonicalize step as the app), model
   claude-haiku-5-5; claude-sonnet-5-5 as a second parser. Run headless (`src/parse_batch.py`); GPT was not used for
   these tables.
2. **Queue** exactly as the app does: the engine's normalize step, then the whole-plan gate of the page.
3. **Text-only check** (all sets): would every step pass the planner's checks that do not depend on where the car is.
   It can still be refused on the road, so this is an upper bound on what runs.
4. **Recorded drive vs instruction** (G): the real trajectory is turned into events on the lane graph (which
   movement at which intersection, lane changes, stops) and a checker decides whether those events satisfy the parsed
   steps. This says whether the parse means what the human driver did.
5. **Our drive vs instruction** (G): the production queue, vehicle and planner start from the real car's pose at the
   annotation's first frame; the same checker judges our drive. "Completed and verified" needs every step to finish
   and the checker to agree.
6. **Same place as the human** (G): for steps tied to an intersection or a place, is our intersection the human's,
   and how far is our stop from theirs.

## Results

| Set G (84) | v48 | v49 | v50 |
|---|---|---|---|
| held at the parse gate | 27 | 4 | 4 |
| refused (no step ran) | 32 | 21 | 3 |
| partial | 3 | 5 | 3 |
| completed | 22 | 54 | 74 |
| completed and verified on our own drive | 20 | 54 | 74 |
| recorded drive consistent with the parse / queued | 46 / 57 | 70 / 80 | 76 / 80 |
| named intersection = where the human acted | 4 / 14 | 14 / 15 | 14 / 15 |
| requested turns and stops at the human's intersection or place (completed ones that have one) | | 29 of 30 | 49 of 50 |
| stops at a named place within 40 m of the human's stop | | | 19 of 19 (median 16 m) |

| Text-only pass rate | v48 | v49 | v50 |
|---|---|---|---|
| G (84) | 36% | 69% | 93% |
| T_dev (150) | 19% | 59% | 70% |
| T_test (150, held out) | 23% | 61% | 71% |
| T_dev / T_test, Las Vegas clips (75 / 71) | | | 81% / 80% |
| T_dev / T_test, other cities (75 / 79) | | | 59% / 63% |

Second parser, same prompt, v50 engine: claude-sonnet-5-5 gives G 74/84 and T_test 71%. The result does not hang on one model.

## What changed

**v49, words the map cannot use.** v48 held a step for any leftover word. On doPlan most leftovers do not change
the maneuver. v49 sorts them: repeats of what the step already says and manner words are dropped; conditions on other
road users, signal colour and road hazards are dropped and shown as a note ("Assumed clear: ..."), because this
simulator has none of them; steps that are only about other road users are skipped with a note; anything else still
holds the step. Named intersections follow how people speak ("this light" while approaching it; a driveway mouth is
not "the intersection"), and "stop at the light / stop sign" drives to that stop line.

**v50, place names.** The nuPlan map has lanes and no names. v50 joins OpenStreetMap's named places to the lane
map (794 places within 150 m of a reachable lane; 752 since v51, see below) and gives each a set of arrival lanes: the slowest mapped lanes
beside it (5 mph drop-off lanes first). A step can then name a place as its destination ("Take me to the Luxor.",
"Drop me off at the Forum Shops."), as the place a turn leads into, or as a landmark that times a lane change or
turn ("After you pass Treasure Island, move over to the right lane."; the three are the demo's own examples). A destination is a checked route to the nearest
arrival lane by driving distance, built by the same search that already planned detours, with the same checks on
every lane change and turn.

## How good are the place answers

- 19 G instructions end at a named place. Our stop is within 16 m of where the recorded passenger was let out in all
  19. They are all the same place (Luxor forecourt, one clip): one place checked through 19 wordings, not 19 places.
- The local logs hold three real pick-up/drop-off stops with a named building on their own side of the street (nuPlan
  tag on_pickup_dropoff): Aria, Paris, Luxor. Distance from each to the nearest arrival point the rule gives that
  building: 7.5, 9.6 and 5.3 m. (A fourth stop, counted for v50 at 46.5 m from Fashion Show Mall, is across a street
  from that building and says nothing about it.)
- v50 as deployed sent "Drop me off at the Venetian" to Treasure Island's forecourt across the boulevard, because that
  was the nearest slow lane to the Venetian's outline. Since v51 an arrival lane is never across a street from its
  place (a lane of 25 mph or more between them rules it out); 42 places lose all their arrival lanes that way and
  752 remain. The Venetian keeps only kerb lanes on its own side, a 3.4 km loop from the example start, so the page
  example now names the Forum Shops (871 m, kerb lane on its own side).
- Route search from 11 real start poses to 10 resorts (`src/route_probe.py`): 83 of 110 trips found (79
  with v50's arrival lanes), median 1.9 km, longest 3.9 km, about 1 s each. The 27 misses: 20 from two start poses
  with no way out on the lane graph, 7 trips of roughly 3 km or more that ran out of the 6 s search budget.
- Arrival lanes come from a rule over map speed limits, not from surveyed entrances. A resort has several doors, the
  nuPlan map does not cover every forecourt, and OpenStreetMap is from 2026 while the lane map is from 2021.

## Careless wording (v51)

People do not type the way the doPlan annotators wrote. 215 instructions (71 from G, 144 from T_test) were rewritten
by rule in three ways (`src/make_messy.py`) and parsed again by the same model with the same prompt:

- LOWER: no capitals and no punctuation (190 of the 215 change);
- TYPO: one or two words misspelt (two letters swapped, one dropped or one doubled);
- CHATTY: spoken filler around the request ("hey, could you ... if that's ok", "... when you get a chance, thanks").

| | as written | LOWER | TYPO | CHATTY |
|---|---|---|---|---|
| G, 84 driven: completed and verified, v50 | 74 | 74 | 64 | 69 |
| G, 84 driven: completed and verified, v51 | 74 | 74 | **73** | **75** |
| T_test, held out: passes the text checks, v50 | 101 of 144 | 90 (of 132; 92 as written) | 93 | 90 |
| T_test, held out: passes the text checks, v51 | 101 | 90 | **95** | **97** |
| T_test: same plan as the clean wording, v50 | | 96 of 132 | 108 of 144 | 109 of 144 |
| T_test: same plan as the clean wording, v51 | | 96 | 111 | 117 |

What v50 did wrong, found on set G only: the model copies the words it saw into the fields of a step, and the engine
took them literally. "if that's ok" became a condition nobody can check, "when you get a chance" a trigger the car
waits for, "the Lxor" a place the map does not know, "the frnt entrance" and "the cubr" unknown words. v51 adds four
rules to the engine (`sim/engine/language_policy.py`, `sim/engine/places.py`; described in `sim/README.md`). The
parser prompt is unchanged, so nothing was parsed again.

A correction can do harm, so it is narrow: only the 59 words the engine itself reads and the names of big places; one
slip away from exactly one of them; never a real English word (351 words in `not-slips.txt`: "hostel" is not
"hotel", "pairs" is not "Paris"). On the 1,308 distinct texts of the real instructions and their parsed fields it
changes 18, each of them a slip by the annotator ("intersectio", "bulidings", "riight").

What is left is not in the engine. On the held-out set about one rewrite in five still gives a different plan
(LOWER 27%, TYPO 23%, CHATTY 19%): mostly a step that is timed or split differently, and often one that passes the
same checks. Without punctuation some sentences are truly ambiguous (a "continue straight" clause and a "make a left
turn" clause with "at the upcoming intersection" between them, and no comma). For scale, the same sentence parsed
twice gives the same plan 24 times in 25. Closing this gap
means work on the parser (careless examples in the prompt, or parsing twice and comparing), which this round did
not do.

Single cases: the page examples 26 to 28, and `sim/tests/wording_regression.mjs` (11 cases).
Each careless sentence ends its drive at the same point as its clean wording, 0 m apart; a U-turn the map refuses
is refused for the same reason in both wordings; "Take me to the hostel." is held and not driven to a hotel.

## Held-out driven set G2 (2026-11-27)

The 88% on set G is measured on the instructions the v49 to v51 rules were written from. G2 is the question that was
still open: instructions the system has never seen, driven from the recorded car's pose. v51 and the checker were
frozen, G2 was scored once, and no rule was changed after looking at it.

**Data.** 537 Las Vegas clips (1,982 instructions) have no log among the 11 local ones and are in none of G, T_dev, T_test.
`src/g2_select.py` (seed 20261127) shuffles them, takes the first 40 and keeps the longest prefix whose logs fit the
download size approved for it (3.4 GB): **25 clips, 70 instructions** (59 distinct texts; 10 instructions have a
text that also occurs in an earlier set). The other 15 clips of the draw (43 instructions, 1.57 GB) are a reserve: not
downloaded, not parsed. The 25 logs (3.35 GB) were taken from Motional's public `nuplan-v1.1_train_vegas_*.zip` into
`data/nuplan/db-g2` under the data root (`src/g2_fetch.py`; the list is `data/g2-selection.json`). They stay out of
`data/nuplan/db` because the content of that folder is what defines set G.

**Parser.** GPT 6 sol through the live demo's `/api/parse` (`src/parse_live.py`). It is the demo's default, and no
Claude login was available on the project PC that day. To compare the two sets with one parser, set G was parsed and
driven again the same way.

| v51 engine | G, claude-haiku-5-5 (as above) | G, GPT 6 sol | **G2, GPT 6 sol** |
|---|---|---|---|
| instructions / clips | 84 / 11 | 84 / 11 | 70 / 25 |
| steps queued per instruction | 1.3 | 1.3 | 2.0 |
| held at the parse gate | 4 | 4 | 1 |
| refused (no step ran) | 3 | 5 | 13 |
| partial | 3 | 3 | 11 |
| completed | 74 | 72 | 45 |
| **completed and verified on our own drive** | 74 (88%) | 72 (86%) | **39 (56%)** |
| passes the text-only checks | 93% | 78 (93%) | 56 (80%) |
| recorded drive consistent with the parse / queued | 76 / 80 | 74 / 80 | 52 / 69 |
| named intersection = where the human acted | 14 / 15 | 14 / 15 | 33 / 38 |
| completed turns and stops at the human's intersection or place | 49 of 50 | 47 of 48 | 18 of 21 |
| mean over clips of the verified share | 88% | 87% | 55% |

The parser is not what makes the difference: the same parser gives 86% on G. G2 differs from G in three ways.

1. **Longer instructions.** An instruction counts only when every step finishes.

   | steps queued | G, GPT 6 sol: verified | G2: verified |
   |---|---|---|
   | 1 | 54 of 57 (95%) | 29 of 35 (83%) |
   | 2 | 15 of 19 (79%) | 9 of 20 (45%) |
   | 3 or more | 3 of 5 | 1 of 14 |

   Of all queued steps, 98 of 108 (91%) are done on G and 92 of 142 (65%) on G2; on G2 21 were refused, 10 timed out
   and 19 were never reached because an earlier step failed.
2. **Other actions.** Of G's 108 steps, 20 are pull-overs and 32 are left turns (33 of its 84 instructions are on one
   hotel forecourt clip). G2's 142 steps have 35 stops, 28 right turns, 21 left turns, 26 lane changes and one pull-over.
3. **Other places and start poses**, which is what the failures below are about. Of the 10 instructions whose text
   also occurs in an earlier set, 9 are verified; of the 60 others, 30.

The text-only pass rate said 80% (the same as T_test's Las Vegas clips); 56% drive. On G the two numbers were 93% and
86% to 88%. A plan that passes the text checks is refused or times out on the road far more often on unseen clips.

**Why the 25 that were not completed stop** (the first step that fails, with the reason the queue gives):

| | count | what |
|---|---|---|
| The planner cannot do a lane change or a turn from that pose | 10 | a lane change or lane choice timed out after the 20 s waiting limit, 6 (the body would leave the mapped lanes 3, no continuous lane beside the car 2, the lane beside it is for oncoming traffic 1); a right turn timed out on the same body check, 2; "No safe turn right is possible at" the named stop sign or the second intersection, 2 |
| Wording or a feature the system has no meaning for | 7 | follow-only instruction (held), 1 (doplan_000791); wait until pedestrians have crossed and get ready for a right turn, 2 (doplan_002521, doplan_004942); move into a turn lane "when it appears", 1 (doplan_003340); "the exit", 1 (doplan_000086); "after crossing the bridge", 1 (doplan_005220); keep straight until a named hotel, 1 (doplan_003999: the name is in the place table; a place is not accepted as the end of "keep straight") |
| Traffic lights | 5 | "No traffic light is mapped ahead on this road", 3 (one asks for a left "at the signal"); "Too close to stop before the next light", 2: the light is 1 m and 0 m ahead when the step starts |
| A right turn into Veer Towers East | 3 | "The mapped way into Veer Towers East from here starts with a U-turn, not a right turn" (doplan_000924, doplan_002496, doplan_003638; two clips; the recorded driver turned right there) |

**The 6 completed drives the checker rejects.** Each was read by hand (the queue's outcomes, the events the checker
sees, the spans where the car stands still). In all six our car did every parsed step in order; the rejection comes
from two defects of the checker (`src/check.py`), which was left as it is:
- after a turn is matched, the same intersection is read again as the "next intersection" of a following "go
  straight" or "continue" step ("go_straight: next intersection was a turn_left"), 2 drives. The same defect is the
  reason for 4 of the 13 recorded drives that count as inconsistent with their parse;
- a stop that lasts under a second is passed over when a longer stop follows, and is not accepted as a stop at a
  place when the drive goes on. The queue starts the next step as soon as the car stands still, so our stops at a
  stop sign, light or drop-off zone last 0.6 to 0.8 s, 4 drives.
Counting those six, 45 of 70 (64%) did what the parse says. The table keeps the frozen checker's 39; the 45 is the
reading of the person who wrote the checker and is not an independent judgement.

**Body on the map.** `src/audit_runs.py` applies the rule of the demo's independent audit to every G2 drive: 69 drives,
46,879 body outlines (4.8 m by 2.0 m), none outside mapped lane surface. No late merge and no U-turn occurred in them.

**For human rating.** The 69 drives are in the project's own review library as `v51-sim-g2-*` (that library is not
part of this repository's review subset), each replay checked against its archived requests, outcomes and final pose.
Titles are "G2 #01" to "G2 #69" in a seeded random order, so #01 to #30 is a random sample of 30. Human scores are blank.

**Limits.** 70 instructions on 25 clips: one instruction is 1.4 points, and instructions on one clip are not
independent (6 clips have none verified, 8 have all). One parser, one run. The failures above have now been read, so
any rule written from them turns G2 into a development set; the reserve (15 clips, 43 instructions) and the 497 clips
that were not drawn are what is left for a fresh score.

## What still fails

Set G2, 31 of 70: the table and the list in the section above.

Set G, 10 of 84:
- no drivable step, 3: follow the vehicle in front (doplan_005043, doplan_006076), get behind a vehicle at the light (doplan_000013);
- unclear, 1: a sentence that says "left right" for the turn (doplan_001434);
- "stop at the stop sign" after a lane change that ends too close to it, 2 (doplan_002405, doplan_005992);
- unnamed features, 2: a left "at this sign" (doplan_003126), "the exit" (doplan_004528);
- a red light the map does not have on that road, 1 (doplan_003885); a right turn the lane graph cannot reach from that pose, 1 (doplan_004799).

T_dev and T_test: about a fifth of all instructions still stop at a place; most are in the other cities, the rest are
unnamed features ("the exit", "the crosswalk", "the roundabout"). The next groups are steps only about other road
users, and actions the planner does not have (reverse parking, going around a vehicle).

## Limits of this evaluation

- G is 84 instructions on 11 logs, with 33 on one clip. Percentages on G move by 1.2 points per instruction.
- G is the set the rules were written from. On the held-out set G2 the same system verifies 56%, not 86% to 88%
  (section "Held-out driven set G2"). Quote G together with G2, never alone.
- The checker has two known defects, found on G2 and not fixed (same section): a turn's own intersection is read as the
  next one for a following "go straight" step, and a stop of under a second can be passed over. Both reject drives
  that did the steps. Whether the checker also passes drives that did the wrong thing has not been examined; the human
  ratings on the review page are the check for that.
- "Verified" uses our own checker. Its rules for turns, lane changes and stops were fixed before v49 and score the
  recorded drive the same way, but it is not an independent judge. The rule for "stopped at the named place" was
  added with v50 and uses the system's own arrival lanes, which is why the distance to the human's stop is reported
  beside it. The independent audit in the demo's tests checks only that the car stays on mapped road, not that it
  did what was asked.
- The checker does not see other road users or signal colours, so a request to stop behind a bus counts as satisfied by a stop.
- Text-only pass rates are upper bounds: a plan that passes can be refused on the road.
- v49 and v50 were designed from G and T_dev. T_test was not read for design, but it has now been scored twice.
- Only Claude models parsed the sets. The live demo's default parser is GPT 6 sol. Cross-check (2026-11-27, `src/crosscheck.py`):
  on 36 instructions of set G parsed through the live demo, GPT 6 sol and claude-haiku-5-5 give
  the same plan in 34, and 33 of the 36 pass the text checks with either parser. The two that differ ask for a stop at the
  drop-off zone and at the front entrance: GPT says pull over, Haiku says go to that place. Since 2026-11-27 all of G is
  also driven with GPT 6 sol parses (72 of 84 verified, against 74 with Haiku; tag `v51-gpt`). The careless rewrites and the T sets
  were not parsed with GPT, and G2 was not parsed with a Claude model.
- No comparison with another system and no learned component: this measures a rule-based language layer over a
  map planner, not a trained model.

## Regression check with v53 (2026-11-29)

The program in this repository is v53. v52 and v53 added the destination list, the destinations on the map and the way
out of a dead end; they changed no language rule. The driven sets were scored again with the v53 engine from the saved
parses, with the unchanged checker and no language-model call (`results/compare-v53-vs-v51.json`):

| completed and verified | v51 | v53 |
|---|---|---|
| G, claude-haiku-5-5 (84) | 74 | 74 |
| G, GPT 6 sol (84) | 72 | 72 |
| G2, GPT 6 sol (70) | 39 | 39 |

No instruction changed its outcome. For set G the result files are the same bytes as v51's; for G2 three rows differ
in the text of a refusal (the three right turns into Veer Towers East). Body audit of the v53 drives: 80, 80 and 69
drives, no outline outside the mapped road. For G2 this is a regression check and not a new held-out score: the G2
failures had been read before v52 and v53 were written. T_dev, T_test and the careless-wording runs were not scored
with v53.

## Reproduce

See [README.md](README.md): what has to be fetched (doPlan's annotations, the nuPlan map and logs), the order of the
steps, and which script writes which table. The per-instruction outcomes behind the driven tables are in
`results/outcomes-g.json` and `results/outcomes-g2.json` (annotation id and outcome, no text), their totals in
`results/summary.json`.
