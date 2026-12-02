"""Tables for a driven set from the files eval_real.py, run_planner.mjs and eval_plan.py wrote.  usage: g2_report.py <tag> [detail]
Reads results/real-<tag>.jsonl, results/plan-<tag>.jsonl and the set named by EVAL_SETS / EVAL_SET (G by default)."""
import collections, json, sys
from common import EVAL, eval_set

def main(tag, detail=False):
    rows = {r['id']: r for r in eval_set()}
    real = [json.loads(l) for l in (EVAL / f'results/real-{tag}.jsonl').read_text(encoding='utf-8').splitlines()]
    plan = [json.loads(l) for l in (EVAL / f'results/plan-{tag}.jsonl').read_text(encoding='utf-8').splitlines()]
    n = len(plan); ok = lambda r: r['outcome'] == 'completed' and r.get('own_verdict') == 'consistent'
    c = collections.Counter(r['outcome'] for r in plan)
    print(f'instructions {n} | held {c["held"]} | refused {c["refused"]} | partial {c["partial"]} | completed {c["completed"]} | completed and verified {sum(map(ok, plan))} ({sum(map(ok, plan)) / n:.0%})')
    queued = [r for r in real if r.get('gate') is None and r['verdict'] != 'no_parse']
    print(f'recorded drive consistent with the parse: {sum(r["verdict"] == "consistent" for r in queued)} of {len(queued)} queued'
          f' (inconsistent {sum(r["verdict"] == "inconsistent" for r in queued)}, uncheckable {sum(r["verdict"] == "uncheckable" for r in queued)})')
    g = [s for r in real for s in (r.get('check') or []) if 'engine' in s and s.get('satisfied')]
    print(f'named intersection = where the human acted: {sum(bool(s.get("grounded")) for s in g)} of {len(g)}')
    done = [r for r in plan if r['outcome'] == 'completed']
    sp = collections.Counter(str(r.get('same_places')) for r in done)
    print(f'completed, with a turn or stop tied to an intersection or place: same as the human {sp["True"]} of {sp["True"] + sp["False"]}')
    # the recorded driver did what the parse says AND our drive is verified: both drives agree with the same reading of the sentence
    rv = {r['id']: r['verdict'] for r in real}
    both = sum(1 for r in plan if ok(r) and rv[r['id']] == 'consistent')
    print(f'completed and verified, and the recorded drive is consistent with the same parse: {both} ({both / n:.0%})')
    if any('text_in_earlier_set' in rows[r['id']] for r in plan):
        for flag, label in ((False, 'text not in G / T_dev / T_test'), (True, 'text also occurs in an earlier set')):
            sub = [r for r in plan if rows[r['id']].get('text_in_earlier_set') is flag]
            if sub: print(f'  {label}: {sum(map(ok, sub))} of {len(sub)} completed and verified')
    clips = collections.defaultdict(list)
    for r in plan: clips[rows[r['id']]['clip']].append(ok(r))
    print(f'clips {len(clips)} | instructions per clip: max {max(map(len, clips.values()))} | clips with every instruction verified {sum(all(v) for v in clips.values())}, with none {sum(not any(v) for v in clips.values())}')
    print(f'mean over clips of the verified share: {sum(sum(v) / len(v) for v in clips.values()) / len(clips):.0%}')
    if detail:
        print('--- recorded drive NOT consistent with the parse ---')
        for r in real:
            if r['verdict'] != 'inconsistent': continue
            why = [f"{s['action']}: {s.get('why')}" for s in (r.get('check') or []) if s.get('checkable') and not s.get('satisfied')]
            print(f"- {r['text'][:110]!r} | stages {[s['action'] + (':' + str(s['trigger']) if s.get('trigger') not in (None, 'none', 'now') else '') for s in r['stages']]} | {why}")
        print('--- uncheckable ---')
        for r in real:
            if r['verdict'] == 'uncheckable': print(f"- {r['text'][:110]!r} | {[s['action'] for s in r['stages']]}")

if __name__ == '__main__':
    main(sys.argv[1], len(sys.argv) > 2)
