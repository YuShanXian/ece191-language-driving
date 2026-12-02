"""Set G: what our pipeline did from the real car's start pose, and whether that drive satisfies the instruction.

usage: eval_plan.py <tag>   reads results/cases-<tag>.json, results/runs-<tag>.jsonl, results/real-<tag>.jsonl
       -> results/plan-<tag>.jsonl + summary
outcome per instruction:
  held        the whole instruction stopped at the parse gate (needs clarification / unresolved text)
  refused     no stage ran (first stage unsupported, blocked or timed out)
  partial     some stages ran, a later one did not
  completed   every stage ran
"""
import collections, json, sys
import numpy as np
from common import EVAL
from match import lanes, events
from check import check, TURN

DONE = {'completed', 'applied'}

def as_track(samples):
    a = np.asarray(samples, float)
    return dict(t=a[:, 0].tolist(), x=a[:, 1].tolist(), y=a[:, 2].tolist(), h=a[:, 3].tolist(), v=a[:, 4].tolist(), frames=len(a))

def turns(ev, lo=None, hi=None):
    return [(e['fid'], e['action']) for e in ev if e['type'] == 'junction' and e['action'] in TURN and not e['road_bend']
            and (lo is None or e['i_end'] >= lo) and (hi is None or e['i'] <= hi)]

def main(tag):
    cases = {c['id']: c for c in json.loads((EVAL / f'results/cases-{tag}.json').read_text())}
    runs = {}
    for l in (EVAL / f'results/runs-{tag}.jsonl').read_text().splitlines():
        r = json.loads(l); runs[r['id']] = r
    real = {}
    for l in (EVAL / f'results/real-{tag}.jsonl').read_text().splitlines():
        r = json.loads(l); real[r['id']] = r
    from match import load
    tracks = {}; rows = []
    for cid, c in cases.items():
        r = runs.get(cid); R = real[cid]; row = dict(id=cid, text=c['text'], gate=c['gate'], real_verdict=R['verdict'])
        if r is None: row['outcome'] = 'not_run'; rows.append(row); continue
        if r.get('skipped') or r.get('error'):
            row.update(outcome='held' if c['gate'] or not c['stages'] else 'refused', reason=r.get('skipped') or r.get('error')); rows.append(row); continue
        st = [o['status'] for o in r['outcomes']]
        n = sum(s in DONE for s in st)
        row['outcome'] = 'completed' if n == len(st) else 'partial' if n else 'refused'
        row['statuses'] = [f"{o['action']}:{o['status']}" for o in r['outcomes']]
        bad = next((o for o in r['outcomes'] if o['status'] not in DONE), None)
        if bad: row['reason'] = f"{bad['action']}: {bad['reason']}"
        row['findings'] = r['findings']
        if len(r['samples']) > 3:
            tr = as_track(r['samples']); tr['_lanes'] = lanes(tr); ev = events(tr)
            c2 = check(c['stages'], tr, 0, tr['frames'] - 1, ev)
            row['own_verdict'] = c2['verdict']
            # Same place as the human, per requested turn / stop-at-junction stage (None when either side has none).
            pairs = [(h.get('fid'), o.get('fid')) for h, o in zip(R.get('check') or [], c2['stages'])
                     if h['action'] == o['action'] and h.get('fid') is not None and o.get('fid') is not None]
            # v50: a stop at a named place - how far is our stop from the human's.
            gaps = [round(float(np.hypot(h['at_xy'][0] - o['at_xy'][0], h['at_xy'][1] - o['at_xy'][1])), 1)
                    for h, o in zip(R.get('check') or [], c2['stages']) if h.get('at_xy') and o.get('at_xy')]
            row['arrival_gaps_m'] = gaps
            row['places'] = pairs; row['same_places'] = (all(a == b for a, b in pairs) and all(g <= 40. for g in gaps)) if (pairs or gaps) else None
            row['own_failed'] = [f"{s['action']}: {s.get('why')}" for s in c2['stages'] if s['checkable'] and not s['satisfied']]
            if R['clip'] not in tracks:
                t = load(R['clip']); t['_lanes'] = lanes(t); tracks[R['clip']] = (t, events(t))
            t, tev = tracks[R['clip']]
            human = turns(tev, R['i0'] - 10, R['i1'] + 25); ours = turns(ev)
            row['human_turns'] = human; row['our_turns'] = ours
            row['same_turns'] = human == ours if (human or ours) else None
        rows.append(row)
    (EVAL / f'results/plan-{tag}.jsonl').write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n', encoding='utf-8')
    print('instructions', len(rows))
    print('outcome', dict(collections.Counter(r['outcome'] for r in rows)))
    done = [r for r in rows if r['outcome'] == 'completed']
    print('completed: own drive check', dict(collections.Counter(r.get('own_verdict') for r in done)),
          '| requested turns/stops at the same intersection as the human', dict(collections.Counter(str(r.get('same_places')) for r in done)))
    ok = [r for r in rows if r['outcome'] == 'completed' and r.get('own_verdict') == 'consistent']
    print(f'completed and verified on our own drive: {len(ok)} / {len(rows)} ({len(ok) / len(rows):.0%})')
    gaps = [g for r in done for g in r.get('arrival_gaps_m') or []]
    if gaps: print(f'stops at a named place: {len(gaps)}; distance between our stop and the human stop: median {np.median(gaps):.0f} m, max {max(gaps):.0f} m, within 40 m: {sum(g <= 40 for g in gaps)}')
    print('findings', dict(collections.Counter(f for r in rows for f in r.get('findings', []))))
    return rows

if __name__ == '__main__':
    rows = main(sys.argv[1])
    if len(sys.argv) > 2:
        for r in rows:
            if r['outcome'] in ('refused', 'partial'):
                print(f"- [{r['outcome']}] {r['text'][:90]} || {r.get('reason','')[:200]}")
        for r in rows:
            if r['outcome'] == 'completed' and (r.get('own_verdict') != 'consistent' or r.get('same_places') is False):
                print(f"- [completed?] {r['text'][:80]} || own={r.get('own_verdict')} {r.get('own_failed')} places(human,ours)={r.get('places')} {r.get('statuses')}")
