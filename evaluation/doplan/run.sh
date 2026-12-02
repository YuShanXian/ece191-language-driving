#!/bin/bash
# The python steps of the evaluation, in the order README.md gives them. The drives themselves are run by Node
# (src/run_planner.mjs), between "cases" and "score".
#
# usage: bash run.sh sets
#        bash run.sh tracks
#        bash run.sh real  <parses.jsonl> <tag>
#        bash run.sh cases <parses.jsonl> <tag>
#        bash run.sh score <tag> [detail]
#        bash run.sh text  <parses.jsonl> [detail]
#        bash run.sh audit <folder of complete drive records>
#        bash run.sh report <tag> [detail]
# SET=G2 selects the held-out driven set (default G; for "text" also T_dev and T_test). PYTHON names the interpreter
# (default python3). ECE191_DATA_ROOT, DOPLAN_REPO and EVAL_WORK are read by src/paths.py.
cd "$(dirname "$0")" || exit 1
export PYTHONDONTWRITEBYTECODE=1
PY="${PYTHON:-python3}"
SET="${SET:-G}"
if [ "$SET" = "G2" ]; then export EVAL_SETS=data/sets-g2.json EVAL_SET=G2 DB_DIR="${DB_DIR:-data/nuplan/db-g2}"; fi
case "$1" in
  sets)   $PY -B src/restore_sets.py ;;
  tracks) # the only step that opens the nuPlan logs: isolated interpreter, the script folder is put on the path by hand
    $PY -I -B -c "import sys, runpy; sys.path.insert(0, 'src'); runpy.run_path('src/tracks.py', run_name='__main__')" ;;
  real)   $PY -B src/eval_real.py "$2" "$3" ;;
  cases)  $PY -B src/make_cases.py "$2" "$3" ;;
  score)  $PY -B src/eval_plan.py "$2" $3 ;;
  text)   $PY -B src/lang_stats.py "$2" "$SET" $3 ;;
  audit)  $PY -B src/audit_runs.py "$2" ;;
  report) $PY -B src/g2_report.py "$2" $3 ;;
  *) echo "unknown step: $1"; exit 2 ;;
esac
