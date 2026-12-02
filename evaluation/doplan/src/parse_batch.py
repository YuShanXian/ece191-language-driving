"""Batch parser: the project's parser contract for the 'claude' provider (sim/parser/parser_backends.py), run headless here.

Same prompt file, same schema, same CLI flags, same canonicalize step. One instruction per call.
Output: one JSON line per unique instruction: text, model, prompt_sha, raw (schema-valid model output), canonical, seconds, error.
"""
import argparse, hashlib, json, os, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import jsonschema
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'sim/parser'))
from semantic_contract_v21 import canonicalize
a = argparse.ArgumentParser()
a.add_argument('--prompt', required=True); a.add_argument('--schema', required=True); a.add_argument('--sets', required=True)
a.add_argument('--out', required=True); a.add_argument('--model', default='claude-haiku-5-5'); a.add_argument('--only', default='G,T_dev,T_test')
a.add_argument('--limit', type=int, default=0); a.add_argument('--workers', type=int, default=8)
args = a.parse_args()
prompt_text = Path(args.prompt).read_text(encoding='utf-8-sig'); schema = json.loads(Path(args.schema).read_text(encoding='utf-8-sig'))
sha = hashlib.sha256((prompt_text + json.dumps(schema, sort_keys=True)).encode()).hexdigest()[:12]
sets = json.loads(Path(args.sets).read_text())
texts = []
for name in args.only.split(','):
    for r in sets[name]:
        if r['text'] not in texts: texts.append(r['text'])
out = Path(args.out); done = set()
if out.exists():
    for line in out.read_text().splitlines():
        r = json.loads(line)
        if r['model'] == args.model and r['prompt_sha'] == sha and not r.get('error'): done.add(r['text'])
todo = [t for t in texts if t not in done]
if args.limit: todo = todo[:args.limit]
print(f'prompt_sha {sha} model {args.model} unique {len(texts)} done {len(done)} todo {len(todo)}', flush=True)
def one(text):
    prompt = prompt_text + '\nReturn only JSON matching this schema:\n' + json.dumps(schema) + '\nPASSENGER INPUT (JSON string):\n' + json.dumps(text, ensure_ascii=False)
    cmd = ['claude', '-p', '--no-session-persistence', '--tools', '', '--strict-mcp-config', '--model', args.model, '--effort', 'low',
           '--output-format', 'json', '--json-schema', json.dumps(schema)]
    row = dict(text=text, model=args.model, prompt_sha=sha)
    for attempt in range(3):
        start = time.perf_counter()
        try:
            with tempfile.TemporaryDirectory() as folder:
                proc = subprocess.run(cmd, input=prompt, cwd=folder, text=True, capture_output=True, timeout=120)
            outer = json.loads(proc.stdout)
            if outer.get('is_error'): raise RuntimeError(str(outer.get('result'))[:200])
            value = outer.get('structured_output')
            if value is None:
                raw = (outer.get('result') or '').strip()
                if raw.startswith('```'): raw = raw.split('\n', 1)[1].rsplit('```', 1)[0]
                value = json.loads(raw)
            jsonschema.validate(value, schema)
            canon = canonicalize(text, json.loads(json.dumps(value))); jsonschema.validate(canon, schema)
            row.update(raw=value, canonical=canon, seconds=round(time.perf_counter() - start, 2), cost_usd=outer.get('total_cost_usd'), error=None)
            return row
        except Exception as e:
            row.update(error=f'{type(e).__name__}: {str(e)[:200]}', seconds=round(time.perf_counter() - start, 2))
            if 'usage' in str(e).lower() and 'limit' in str(e).lower(): break
            time.sleep(2 + attempt * 3)
    return row
n = 0
with ThreadPoolExecutor(args.workers) as pool, open(out, 'a') as f:
    for row in pool.map(one, todo):
        f.write(json.dumps(row, ensure_ascii=False) + '\n'); f.flush(); n += 1
        if n % 25 == 0 or row.get('error'): print(n, 'err' if row.get('error') else 'ok', row.get('error') or '', flush=True)
print('finished', n, flush=True)
