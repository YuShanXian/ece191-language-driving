"""Messy rewrites of doPlan instructions, by rule (no model): the same request as speech-to-text would give it,
as a hurried typist would, and as a chatty passenger would. Seeded, so the set can be rebuilt.

usage: make_messy.py <sets.json> <out.json>     out: {LOWER|TYPO|CHATTY: [{text: rewritten, orig: original, set: G|T_test}]}
"""
import json, random, re, sys
sets = json.load(open(sys.argv[1]))
base = []
for name in ('G', 'T_test'):
    for r in sets[name]:
        if (r['text'], name) not in [(b[0], b[1]) for b in base] and r['text'] not in [b[0] for b in base]:
            base.append((r['text'], name))
rng = random.Random(20261119)

def lower(text):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", text.lower())).strip()

def typo_word(w):
    i = rng.randrange(1, len(w) - 1)
    op = rng.choice(['swap', 'drop', 'double'])
    if op == 'swap' and i + 1 < len(w) and w[i] != w[i + 1]:
        return w[:i] + w[i + 1] + w[i] + w[i + 2:]
    if op == 'double':
        return w[:i] + w[i] + w[i:]
    return w[:i] + w[i + 1:]

def typo(text):
    parts = re.findall(r"[A-Za-z]+|[^A-Za-z]+", text)
    slots = [k for k, p in enumerate(parts) if p.isalpha() and len(p) >= 4]
    if not slots:
        return text
    for k in rng.sample(slots, min(len(slots), 1 if len(slots) <= 5 else 2)):
        parts[k] = typo_word(parts[k])
    return "".join(parts)

PRE = ["hey uh, ", "ok so ", "um, can you ", "alright, ", "hi, could you please ", "yeah so, ", "excuse me, ", "so basically, "]
POST = [", please", ", thanks", " if that's ok", " when you get a chance", ", thank you so much", " for me please", ", that'd be great", ""]
def chatty(text):
    t = text.strip()
    body = t[0].lower() + t[1:] if len(t) > 1 and not t[:2].isupper() and t.split()[0] not in ('I', "I'll", "I'm") else t
    return rng.choice(PRE) + body.rstrip('.!') + rng.choice(POST) + ('.' if rng.random() < .5 else '')

out = {'LOWER': [], 'TYPO': [], 'CHATTY': []}
for text, name in base:
    out['LOWER'].append(dict(text=lower(text), orig=text, set=name))
    out['TYPO'].append(dict(text=typo(text), orig=text, set=name))
    out['CHATTY'].append(dict(text=chatty(text), orig=text, set=name))
json.dump(out, open(sys.argv[2], 'w'), ensure_ascii=False, indent=1)
print('base instructions', len(base), {n: sum(1 for b in base if b[1] == n) for n in ('G', 'T_test')})
for k in out:
    same = sum(1 for r in out[k] if r['text'] == r['orig'])
    print(k, len(out[k]), 'unchanged', same, '|', out[k][3]['text'][:90], '|', out[k][40]['text'][:90])
