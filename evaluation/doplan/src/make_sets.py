"""Fixed evaluation sets from doPlan release_annotationsV1.csv (the public doPlan repository, commit 99b684b; see ../README.md).

G      every non-blank instruction on the clips whose nuPlan log is in data/nuplan/db (grounded: text + real trajectory)
T_dev  150 unique instructions from other clips, used while iterating
T_test 150 unique instructions from clips disjoint from G and T_dev, scored only at the end
"""
import csv, json, os, random, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import EVAL, DOPLAN as REF, ROOT
OUT = EVAL / 'data/sets.json'; OUT.parent.mkdir(parents=True, exist_ok=True)
stats = json.loads((REF / 'stats.json').read_text())
city = {x['clip_id']: x['city'] for x in stats['coverage']['per_scene']}
def label(x):
    x = x.replace('-', ' ')
    return 'Both' if 'Bo' in x else x
rows = []
for r in csv.DictReader(open(REF / 'release_annotationsV1.csv', encoding='utf-8', errors='replace')):
    text = re.sub(r'\s+', ' ', r['passenger_instruction']).strip()
    if r['is_blank'] != 'false' or not text:
        continue
    rows.append(dict(id=r['annotation_id'], clip=r['clip_id'], city=city.get(r['clip_id'], 'unknown'), start_frame=int(r['start_frame']),
                     end_frame=int(r['end_frame']), seconds=float(r['window_duration_sec']), text=text, referential=label(r['referential_label'])))
local = {f[:-3] for f in os.listdir(ROOT / 'data/nuplan/db') if f.endswith('.db')}
G = [r for r in rows if r['clip'] in local]
rest = [r for r in rows if r['clip'] not in local and len(r['text']) <= 1000]
rng = random.Random(20261119)
clips = sorted({r['clip'] for r in rest}); rng.shuffle(clips)
half = len(clips) // 2
def pick(clipset, n):
    pool = [r for r in rest if r['clip'] in clipset]; rng.shuffle(pool)
    seen, out = set(), []
    for r in pool:
        k = r['text'].lower()
        if k in seen: continue
        seen.add(k); out.append(r)
        if len(out) == n: break
    return out
T_dev, T_test = pick(set(clips[:half]), 150), pick(set(clips[half:]), 150)
assert not {r['clip'] for r in T_dev} & {r['clip'] for r in T_test}
OUT.write_text(json.dumps(dict(source='release_annotationsV1.csv', seed=20261119, totals=dict(non_blank=len(rows), clips=len({r['clip'] for r in rows})),
                               G=G, T_dev=T_dev, T_test=T_test), ensure_ascii=False, indent=1))
import collections
for name, s in [('G', G), ('T_dev', T_dev), ('T_test', T_test)]:
    print(name, len(s), 'unique texts', len({r['text'] for r in s}), 'clips', len({r['clip'] for r in s}), dict(collections.Counter(r['referential'] for r in s)), dict(collections.Counter(r['city'].rsplit('_',1)[0] for r in s)))
