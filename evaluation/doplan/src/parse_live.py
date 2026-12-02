"""Parse a set's instructions with the LIVE demo parser (the demo server's /api/parse, ECE191_PARSE_URL; default model GPT 6 sol through codex),
one call at a time, and write them in the format of the other parses files.

The service keeps its own record of every call (<trace folder>/parser/<id>/request.json + result.json);
the rows written here come from those records, as in crosscheck.py: `canonical` is the parser's answer before the engine's
normalize step, which the evaluation applies itself.

usage (Windows python, isolated):
  python -I parse_live.py <sets.json> <set key> <out.jsonl> [--since 2026-11-19T22:50:00] [--max-calls 80] [--collect-only]
--since: also accept records the service already holds since that UTC time (default: only calls made by this run).
Stops at the first sign of a usage limit. A text whose call fails twice is left out and listed.
"""
import argparse, calendar, json, sys, time, urllib.error, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import PARSER_RECORDS as RAW, PARSE_URL as URL
MODEL = 'gpt-6-sol'


def collect(texts, since):
    found = {}
    for d in RAW.iterdir():
        try:
            if not d.is_dir() or d.stat().st_mtime < since - 5: continue
            req = json.loads((d / 'request.json').read_text(encoding='utf-8'))
            res = json.loads((d / 'result.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        t = req.get('instruction')
        if req.get('model', {}).get('id') != MODEL or t not in texts: continue
        m = d.stat().st_mtime
        if t not in found or m > found[t][0]:
            found[t] = (m, dict(text=t, model=MODEL, prompt_sha='live', canonical=res['parsed'], seconds=res.get('seconds'), run=d.name,
                                parsed_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(m)), error=None))
    return {t: v[1] for t, v in found.items()}


def call(text):
    """-> (ok, message). Waits while the service is busy with someone else's sentence."""
    body = json.dumps(dict(instruction=text)).encode('utf-8')
    for _ in range(40):
        req = urllib.request.Request(URL, data=body, headers={'Content-Type': 'application/json'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=200) as r:
                r.read()
                return True, ''
        except urllib.error.HTTPError as e:
            message = e.read().decode('utf-8', 'replace')[:300]
            if e.code == 409:
                time.sleep(4); continue
            return False, f'{e.code} {message}'
        except Exception as e:
            return False, f'{type(e).__name__}: {str(e)[:200]}'
    return False, 'service stayed busy'


def main():
    a = argparse.ArgumentParser()
    a.add_argument('sets'); a.add_argument('key'); a.add_argument('out')
    a.add_argument('--since'); a.add_argument('--max-calls', type=int, default=80); a.add_argument('--collect-only', action='store_true')
    args = a.parse_args()
    rows = json.loads(Path(args.sets).read_text(encoding='utf-8'))[args.key]
    texts = []
    for r in rows:
        if r['text'] not in texts: texts.append(r['text'])
    began = time.time()
    since = calendar.timegm(time.strptime(args.since[:19], '%Y-%m-%dT%H:%M:%S')) if args.since else began
    have = collect(set(texts), since)
    todo = [t for t in texts if t not in have]
    print(f'unique texts {len(texts)} | already in the service records {len(have)} | to parse {len(todo)}', flush=True)
    calls = 0; failed = {}; stopped = None
    if not args.collect_only:
        for attempt in (1, 2):
            for t in list(todo):
                if calls >= args.max_calls: stopped = f'call limit {args.max_calls} reached'; break
                t0 = time.time(); ok, message = call(t); calls += 1
                if ok:
                    todo.remove(t); failed.pop(t, None)
                else:
                    failed[t] = message
                    if 'usage limit' in message.lower(): stopped = 'usage limit reported by the service'; break
                print(f'{calls:3d} {"ok  " if ok else "FAIL"} {time.time() - t0:5.1f} s  {t[:70]!r} {message[:120]}', flush=True)
            if stopped or not todo: break
    have = collect(set(texts), since)
    out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('\n'.join(json.dumps(have[t], ensure_ascii=False) for t in texts if t in have) + '\n', encoding='utf-8')
    missing = [t for t in texts if t not in have]
    secs = sorted(r['seconds'] for r in have.values() if r.get('seconds'))
    print(f'calls {calls} | parsed {len(have)} of {len(texts)} | missing {len(missing)} | parse time median {secs[len(secs) // 2] if secs else None} s '
          f'| wall {time.time() - began:.0f} s | stopped: {stopped}', flush=True)
    for t in missing: print('  missing:', repr(t[:100]), '|', failed.get(t, 'not tried'), flush=True)
    sys.exit(2 if stopped else 0)


if __name__ == '__main__':
    main()
