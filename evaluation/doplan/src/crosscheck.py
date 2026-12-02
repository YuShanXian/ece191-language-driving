"""The live demo's parser (GPT 6 sol through codex) against the parser behind every table in REPORT.md (claude-haiku-5-5),
same prompt, same instructions of set G.

usage: crosscheck.py <since: ISO time, UTC> <texts.json> <haiku parses.jsonl> <tag>
Reads the live parser's own records of the calls made since that time (<trace folder>/parser/
<id>/request.json + parsed.json + result.json), writes results/parses/parses-<tag>-gpt6sol.jsonl and parses-<tag>-haiku.jsonl
for the same texts, and prints how often the two parsers give the same plan (signature of messy.py).
"""
import json, os, sys, time, calendar
from pathlib import Path
from common import EVAL
from paths import PARSER_RECORDS
from plans import load_parses
import lang_stats, messy

def main(since, texts_path, haiku_path, tag):
    t0 = calendar.timegm(time.strptime(since[:19], '%Y-%m-%dT%H:%M:%S'))
    texts = json.loads(Path(texts_path).read_text(encoding='utf-8'))
    raw = PARSER_RECORDS
    found = {}
    for d in raw.iterdir():
        if not d.is_dir() or d.stat().st_mtime < t0 - 5: continue
        try:
            req = json.loads((d / 'request.json').read_text(encoding='utf-8'))
            res = json.loads((d / 'result.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if req['model']['id'] != 'gpt-6-sol' or req['instruction'] not in texts: continue
        if req['instruction'] not in found or d.stat().st_mtime > found[req['instruction']][0]:
            found[req['instruction']] = (d.stat().st_mtime, dict(text=req['instruction'], model='gpt-6-sol', prompt_sha='live', canonical=res['parsed'],
                                                                 seconds=res.get('seconds'), run=d.name, error=None))
    haiku = load_parses(haiku_path)
    gpt_rows = [found[t][1] for t in texts if t in found]
    (EVAL / f'results/parses/parses-{tag}-gpt6sol.jsonl').write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in gpt_rows) + '\n', encoding='utf-8')
    (EVAL / f'results/parses/parses-{tag}-haiku.jsonl').write_text('\n'.join(json.dumps(haiku[t], ensure_ascii=False) for t in texts if t in found and t in haiku) + '\n', encoding='utf-8')
    same = ok_g = ok_h = n = 0; diffs = []
    for r in gpt_rows:
        h = haiku.get(r['text'])
        if h is None: continue
        n += 1
        kg, pg, _ = lang_stats.classify(r); kh, ph, _ = lang_stats.classify(h)
        gg = None if kg in ('static_ok', 'stage_issue') else kg; gh = None if kh in ('static_ok', 'stage_issue') else kh
        eq = messy.signature(pg, gg) == messy.signature(ph, gh); same += eq; ok_g += kg == 'static_ok'; ok_h += kh == 'static_ok'
        if not eq:
            show = lambda p: [(s['action'], s.get('trigger'), s.get('trigger_value'), s.get('place_text') or '', (s.get('held_reason') or '')[:40]) for s in p.get('stages', [])]
            diffs.append((r['text'], kg, show(pg), kh, show(ph)))
    secs = [r['seconds'] for r in gpt_rows if r.get('seconds')]
    print(f'texts {len(texts)} | GPT records found {len(gpt_rows)} | compared {n} | same plan {same} ({same / max(1, n):.0%}) | passes text checks: gpt-6-sol {ok_g}, haiku {ok_h}'
          f' | GPT parse time median {sorted(secs)[len(secs) // 2] if secs else None} s')
    for d in diffs:
        print(f'  {d[0][:90]!r}\n     gpt   {d[1]} {json.dumps(d[2])[:260]}\n     haiku {d[3]} {json.dumps(d[4])[:260]}')

if __name__ == '__main__':
    main(*sys.argv[1:5])
