# doPlan evaluation of the map-based approach

How well does the program in [`sim/`](../../sim) follow instructions that people wrote for recorded drives?
[doPlan](https://github.com/Mi3-Lab/doPlan) supplies the instructions, nuPlan the recorded drives and the map.
The full account, with what fails and the limits of the method, is [REPORT.md](REPORT.md).

## Results

"Completed and verified" means: the program drove every parsed step from the recorded car's start pose, and the
project's own checker found that drive consistent with the parsed steps.

| Set | What it is | Parser | Completed and verified |
|---|---|---|---|
| G | 84 instructions on 11 recordings; **the set the rules were written from** | claude-haiku-5-5 | 74 of 84 (88%) |
| G | the same | GPT 6 sol | 72 of 84 (86%) |
| **G2** | 70 instructions on 25 recordings that no rule was written from, scored once | GPT 6 sol | **39 of 70 (56%)** |

Read the 86% to 88% on G only together with the 56% on G2. G is where the language rules came from, so it shows
that the rules do what they were written to do. G2 is the estimate for instructions the system has not seen.

| Other measurements | Result |
|---|---|
| Text only, held-out set T_test (150 instructions, no driving): every step passes the checks that do not depend on the car's position | 71% (Las Vegas recordings only: 80%) |
| Text only, development set T_dev (150) | 70% |
| Set G with the wording rewritten carelessly by rule: no capitals or punctuation / typing slips / spoken filler | 74 / 73 / 75 of 84 (as written: 74) |
| Set G before the language rules (v48) and before place names (v49) | 20 of 84 (24%), 54 of 84 (64%) |
| Body of the car on the mapped road, all drives of G (two parsers) and G2 | no outline outside it (80, 80 and 69 drives) |

Things to keep in mind when quoting these:

- G is small and uneven: 33 of its 84 instructions are on one recording.
- "Verified" uses the project's own checker, not an independent judge. Two known defects of the checker reject six
  G2 drives that did every step; the reported 39 keeps the checker as it was.
- A text-only pass is an upper bound: a plan that passes can still be refused on the road (80% against 56% on G2).
- The careless wordings are rewrites made by a script, not sentences other people typed, and were parsed with one
  model only. 75 against 74 is noise.
- The simulator has no other road users and no signal colours. A request to stop behind a bus counts as a stop.
- The numbers were measured with v51. v53, the program in this repository, was scored again from the saved parses as
  a regression check: 74, 72 and 39, no instruction changed its outcome. T_dev, T_test and the careless wordings
  were not scored with v53.

## What is in this folder

| Path | Content |
|---|---|
| `REPORT.md` | The report: data, method, results, failures, limits |
| `data/sets.json`, `data/sets-g2.json` | The sets as doPlan annotation ids (G, T_dev, T_test; G2 and its reserve), seeds, the nuPlan log names of G |
| `data/g2-selection.json` | How G2 was drawn, and where each of its 25 logs is in nuPlan's public archives |
| `data/wording-sets.json` | 26 careless sentences written by the project (used by `sim/tests/wording_regression.mjs`) |
| `results/summary.json` | Totals of every driven run (set, engine version, parser, wording) |
| `results/outcomes-g.json`, `results/outcomes-g2.json` | Per instruction and run: annotation id, outcome, status of each step, verdict of the checker |
| `results/compare-v53-vs-v51.json` | The regression check with v53 |
| `results/audit-*.json` | The body-on-the-road audit of the v53 drives of G, and of the G2 drives (v51 and v53) |
| `src/` | The evaluation code |
| `run.sh` | The Python steps in order |

**Not here, and why.** The doPlan repository carries no license file. Its instruction texts are therefore not
copied into this repository: the sets are lists of annotation ids, and every file that holds the texts or words taken
from them (the sets with texts, the parses, the planner cases, the drive records) stays out. `src/restore_sets.py`
joins the ids with your own checkout of doPlan. nuPlan maps and logs, doPlan videos and GPS files are not here either.

## Make the numbers again

You need:

1. The Python environment and the nuPlan Las Vegas map, as for [`sim/`](../../sim/README.md).
2. A checkout of doPlan at commit `99b684bc38dabcd7e6a6fd6033920043be5746b6` (`DOPLAN_REPO`).
3. For the driven sets, the nuPlan logs: for G the 11 logs named in `data/sets.json` (`G_logs`) in
   `<data root>/data/nuplan/db`, and nothing else in that folder; for G2 the 25 logs of `data/g2-selection.json` in
   `<data root>/data/nuplan/db-g2` (`src/g2_fetch.py` downloads exactly these from the public archives, about
   3.4 GB). nuPlan's terms apply.
4. Access to a language model for the parsing step.

Everything is written to `evaluation/doplan/work/` (ignored by git; `EVAL_WORK` chooses another folder).

```bash
cd evaluation/doplan
export ECE191_DATA_ROOT=/path/to/data-root DOPLAN_REPO=/path/to/doPlan PYTHON=/path/to/python
$PYTHON -B ../../sim/tests/build_scene_cache.py 1      # optional, once: keeps the map read so later steps start faster

bash run.sh sets                 # ids + doPlan's csv -> work/data/sets.json, sets-g2.json
bash run.sh tracks               # nuPlan logs -> the recorded car's track per recording

# parse (one of two ways; both write one JSON line per instruction)
$PYTHON -B src/parse_batch.py --prompt ../../sim/parser/prompt.txt --schema ../../sim/engine/schema.json \
    --sets work/data/sets.json --out work/results/parses/mine.jsonl          # claude command-line tool
$PYTHON -I src/parse_live.py work/data/sets.json G work/results/parses/mine.jsonl   # a running sim server's /api/parse

bash run.sh real  work/results/parses/mine.jsonl mine    # recorded drive against the parse
bash run.sh cases work/results/parses/mine.jsonl mine    # start pose + queued plan per instruction
node src/run_planner.mjs mine                            # the drives: production queue, vehicle and planner
bash run.sh score mine                                   # completed and verified
bash run.sh text  work/results/parses/mine.jsonl         # text-only pass rate (SET=T_dev, SET=T_test)
```

For G2 put `SET=G2` in front of each `run.sh` step (`SET=G2 bash run.sh real ...`) and parse the key `G2` of
`work/data/sets-g2.json`. `run_planner.mjs` needs no such switch: it reads only the cases file of its tag. It uses
the same settings as the server (`ECE191_PYTHON`, `ECE191_DATA_ROOT`). `FULL_DIR=<folder>` makes it keep complete
drive records, which `bash run.sh audit <folder>` checks against the mapped road.

A language model does not answer the same way every time (the report measured the same plan 24 times in 25 for a
sentence parsed twice), so a new parse can move a result by an instruction or two.

## What was checked from this repository

On 2026-12-01 the code in this folder was run against the project's saved parses and logs (which are not in the
repository), writing into a scratch work folder:

- `run.sh sets` rebuilt both set files identical to the project's; `run.sh tracks` gave 11 of 11 tracks identical.
- Set G with the saved claude-haiku-5-5 parses: 74 of 84; with the saved GPT 6 sol parses: 72 of 84; set G2: 39 of
  70. In all three the four result files (recorded-drive verdicts, cases, drives, scores) had the same SHA-256 as the
  project's v53 files.
- Text only: G 93%, T_dev 70%, T_test 71%, G2 80%.
- Audit of the 69 G2 drive records: 46,879 body outlines, none outside the mapped road.

Not run again from this repository: the parsing itself, the careless-wording runs, the parser cross-check and the
route probe (`src/make_messy.py`, `messy.py`, `crosscheck.py`, `route_probe.py` are included as they were used).

## Which script writes which number

| Number in REPORT.md | Script |
|---|---|
| Sets and their sizes | `src/make_sets.py` (original draw), `src/restore_sets.py` (from the ids) |
| Recorded drive consistent with the parse | `src/tracks.py`, `src/match.py`, `src/check.py`, `src/eval_real.py` |
| Completed and verified | `src/make_cases.py`, `src/run_planner.mjs`, `src/eval_plan.py` |
| Text-only pass rate | `src/plans.py`, `src/lang_stats.py` |
| G2 draw, download, tables | `src/g2_select.py`, `src/g2_fetch.py`, `src/g2_report.py` |
| Careless wording | `src/make_messy.py`, `src/messy.py` |
| Parser cross-check | `src/parse_live.py`, `src/crosscheck.py` |
| Body on the road | `src/audit_runs.py` |
| Route search reach | `src/route_probe.py` |
