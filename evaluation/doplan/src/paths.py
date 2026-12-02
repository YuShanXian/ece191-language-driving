"""Where the evaluation reads and writes. No engine import, so the selection and download scripts can use it alone.

HERE    evaluation/doplan in this repository (the committed id lists and result summaries).
SIM     the program under test: sim/ of this repository.
ROOT    the data root (ECE191_DATA_ROOT, relative to the repository root): the nuPlan map and logs are under it.
EVAL    the working folder (EVAL_WORK, default evaluation/doplan/work, not committed). Everything the scripts write goes
        there, and so do the inputs that hold doPlan's instruction texts: data/sets.json, data/sets-g2.json,
        results/parses/*.jsonl, results/tracks/*.json, results/cases-<tag>.json, results/runs-<tag>.jsonl ...
DOPLAN  a checkout of the public doPlan repository (DOPLAN_REPO, default <data root>/references/doplan).
DB_DIR  the nuPlan logs of the driven set (DB_DIR, default <data root>/data/nuplan/db).
"""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parents[1]
SIM = REPO / 'sim'
ROOT = (REPO / os.environ.get('ECE191_DATA_ROOT', '.')).resolve()
EVAL = Path(os.environ.get('EVAL_WORK') or HERE / 'work').resolve()
DOPLAN = Path(os.environ.get('DOPLAN_REPO') or ROOT / 'references/doplan').resolve()
DB_DIR = Path(os.environ.get('DB_DIR') or 'data/nuplan/db')
if not DB_DIR.is_absolute(): DB_DIR = ROOT / DB_DIR
# The demo server keeps one folder per language-model call (request.json, result.json) under its trace folder.
PARSER_RECORDS = (REPO / os.environ.get('DEMO_TRACE_ROOT', 'logs')).resolve() / 'parser'
PARSE_URL = os.environ.get('ECE191_PARSE_URL', 'http://127.0.0.1:8775/api/parse')
