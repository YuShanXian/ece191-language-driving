"""Rebuild the evaluation sets with their instruction texts from the committed id lists and a checkout of doPlan.

This repository lists the sets by doPlan annotation id only (data/sets.json, data/sets-g2.json): the doPlan repository
carries no license file, so its instruction texts are not copied here. This script joins the ids with doPlan's own
release_annotationsV1.csv and writes the files the other scripts read:

    <work>/data/sets.json      G, T_dev, T_test
    <work>/data/sets-g2.json   G2

usage: python restore_sets.py        (DOPLAN_REPO = the checkout, commit 99b684b; see ../README.md)
Every listed id must be in the csv: a different doPlan commit can renumber annotations, and then the sets are not these sets.
"""
import csv, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import HERE, EVAL, DOPLAN

stats = json.loads((DOPLAN / 'stats.json').read_text(encoding='utf-8'))
city = {x['clip_id']: x['city'] for x in stats['coverage']['per_scene']}
def label(x):
    x = x.replace('-', ' ')
    return 'Both' if 'Bo' in x else x
rows = {}
for r in csv.DictReader(open(DOPLAN / 'release_annotationsV1.csv', encoding='utf-8', errors='replace')):
    text = re.sub(r'\s+', ' ', r['passenger_instruction']).strip()
    if r['is_blank'] != 'false' or not text:
        continue
    rows[r['annotation_id']] = dict(id=r['annotation_id'], clip=r['clip_id'], city=city.get(r['clip_id'], 'unknown'), start_frame=int(r['start_frame']),
                                    end_frame=int(r['end_frame']), seconds=float(r['window_duration_sec']), text=text, referential=label(r['referential_label']))
def take(ids, name):
    missing = [i for i in ids if i not in rows]
    if missing: sys.exit(f'{name}: {len(missing)} ids are not in this doPlan checkout, e.g. {missing[:3]}')
    return [dict(rows[i]) for i in ids]

out = EVAL / 'data'; out.mkdir(parents=True, exist_ok=True)
ids = json.loads((HERE / 'data/sets.json').read_text(encoding='utf-8'))
sets = {k: take(ids[k], k) for k in ('G', 'T_dev', 'T_test')}
(out / 'sets.json').write_text(json.dumps(dict(source='release_annotationsV1.csv', seed=ids['seed'], totals=ids['totals'], **sets), ensure_ascii=False, indent=1), encoding='utf-8')
assert sorted({r['clip'] for r in sets['G']}) == sorted(ids['G_logs']), 'set G is not on the listed nuPlan logs'

ids2 = json.loads((HERE / 'data/sets-g2.json').read_text(encoding='utf-8'))
g2 = take(ids2['G2'], 'G2')
seen = {r['text'].lower() for k in sets for r in sets[k]}
for r in g2: r['text_in_earlier_set'] = r['text'].lower() in seen
assert {r['clip'] for r in g2} <= set(ids2['clips']), 'set G2 is not on the listed nuPlan logs'
(out / 'sets-g2.json').write_text(json.dumps(dict(source='release_annotationsV1.csv', seed=ids2['seed'], clips=ids2['clips'], reserve_clips=ids2['reserve_clips'], G2=g2),
                                             ensure_ascii=False, indent=1), encoding='utf-8')
for name, s in list(sets.items()) + [('G2', g2)]:
    print(name, len(s), 'instructions,', len({r['text'] for r in s}), 'distinct texts,', len({r['clip'] for r in s}), 'clips')
