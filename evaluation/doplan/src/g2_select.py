"""Set G2: a held-out DRIVEN set. Draws Las Vegas doPlan clips that no set has used and finds their nuPlan logs in the public archives.

Rule (fixed before any G2 instruction was parsed or driven):
  candidates = Las Vegas clips with a non-blank instruction whose log is not in data/nuplan/db and that are in none of G, T_dev, T_test;
  order      = sorted clip ids shuffled by random.Random(SEED);
  draw       = the first N of that order whose log is a member of nuplan-v1.1_train_vegas_1..6.zip (the others are listed as skipped);
  G2 clips   = the longest prefix of the draw whose logs together stay within the approved download size (BUDGET_GB on disk);
               the rest of the draw is the reserve: not downloaded, not parsed, kept for a later fresh set;
  G2         = every non-blank instruction (at most 1000 characters, the parser's limit) on the G2 clips.

usage (Windows python, isolated):  python -I g2_select.py [N=40] [BUDGET_GB=3.4]
writes data/g2-remote-index.json (archive member lists, read once by HTTP range), data/g2-selection.json, data/sets-g2.json
"""
import csv, io, json, os, random, re, sys, time, urllib.request, zipfile
from pathlib import Path

SEED = 20261127
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import EVAL, DOPLAN as REF, ROOT
BASE = 'https://motional-nuplan.s3.ap-northeast-1.amazonaws.com/public/nuplan-v1.1/'
ARCHIVES = [f'nuplan-v1.1_train_vegas_{i}.zip' for i in range(1, 7)]


class RemoteFile(io.RawIOBase):
    """A read-only file over HTTP range requests (enough for zipfile to read an archive's member list)."""
    def __init__(self, url):
        self.url = url
        with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=60) as r:
            self.size = int(r.headers['Content-Length']); self.etag = r.headers.get('ETag')
        self.pos = 0; self.network_bytes = 0
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, offset, whence=0):
        self.pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        return self.pos
    def read(self, n=-1):
        n = min(self.size - self.pos, n if n is not None and n >= 0 else self.size - self.pos)
        if n <= 0: return b''
        if n > 64 * 1024 * 1024: raise ValueError('range above the 64 MiB bound: this class only reads member lists')
        for attempt in range(5):
            try:
                req = urllib.request.Request(self.url, headers={'Range': f'bytes={self.pos}-{self.pos + n - 1}'})
                with urllib.request.urlopen(req, timeout=120) as r:
                    if r.status != 206: raise RuntimeError('server ignored the range request')
                    data = r.read(n)
                if len(data) != n: raise IOError('short range')
                self.pos += n; self.network_bytes += n
                return data
            except Exception:
                if attempt == 4: raise
                time.sleep(2 + 3 * attempt)
    def readinto(self, b):
        data = self.read(len(b)); b[:len(data)] = data
        return len(data)


def remote_index():
    path = EVAL / 'data/g2-remote-index.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    out = dict(base=BASE, read_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), archives=[])
    for name in ARCHIVES:
        f = RemoteFile(BASE + name)
        with zipfile.ZipFile(f) as z:
            members = [dict(member=i.filename, bytes=i.file_size, compressed_bytes=i.compress_size, crc32=i.CRC, header_offset=i.header_offset,
                            method=i.compress_type) for i in z.infolist() if i.filename.endswith('.db')]
        out['archives'].append(dict(archive=name, archive_bytes=f.size, etag=f.etag, db_members=len(members), index_network_bytes=f.network_bytes, members=members))
        print(name, 'size GB', round(f.size / 1e9, 1), 'logs', len(members), 'bytes read for the list', f.network_bytes, flush=True)
    path.write_text(json.dumps(out), encoding='utf-8')
    return out


def main(n, budget_gb):
    stats = json.loads((REF / 'stats.json').read_text(encoding='utf-8'))
    city = {x['clip_id']: x['city'] for x in stats['coverage']['per_scene']}
    label = lambda x: 'Both' if 'Bo' in x.replace('-', ' ') else x.replace('-', ' ')
    rows = []
    for r in csv.DictReader(open(REF / 'release_annotationsV1.csv', encoding='utf-8', errors='replace')):
        text = re.sub(r'\s+', ' ', r['passenger_instruction']).strip()
        if r['is_blank'] != 'false' or not text: continue
        rows.append(dict(id=r['annotation_id'], clip=r['clip_id'], city=city.get(r['clip_id'], 'unknown'), start_frame=int(r['start_frame']),
                         end_frame=int(r['end_frame']), seconds=float(r['window_duration_sec']), text=text, referential=label(r['referential_label'])))
    sets = json.loads((EVAL / 'data/sets.json').read_text(encoding='utf-8'))
    used = {r['clip'] for k in ('G', 'T_dev', 'T_test') for r in sets[k]}
    local = {f[:-3] for f in os.listdir(ROOT / 'data/nuplan/db') if f.endswith('.db')}
    vegas = lambda c: c.rsplit('_', 1)[0] == 'las_vegas'
    candidates = sorted({r['clip'] for r in rows if vegas(r['city']) and r['clip'] not in local and r['clip'] not in used})
    order = list(candidates); random.Random(SEED).shuffle(order)
    index = remote_index()
    where = {}
    for a in index['archives']:
        for m in a['members']:
            where.setdefault(Path(m['member']).stem, dict(archive=a['archive'], etag=a['etag'], **m))
    chosen, skipped = [], []
    for clip in order:
        if len(chosen) == n: break
        if clip in where: chosen.append(dict(clip=clip, **where[clip]))
        else: skipped.append(clip)
    keep, running = 0, 0
    for c in chosen:
        if running + c['bytes'] > budget_gb * 1e9: break
        running += c['bytes']; keep += 1
    selected, reserve = chosen[:keep], chosen[keep:]
    clips = {c['clip'] for c in selected}
    instructions = lambda cs: [r for r in rows if r['clip'] in cs and len(r['text']) <= 1000]
    g2 = instructions(clips)
    seen_texts = {r['text'].lower() for k in ('G', 'T_dev', 'T_test') for r in sets[k]}
    for r in g2: r['text_in_earlier_set'] = r['text'].lower() in seen_texts
    total = sum(c['bytes'] for c in selected); net = sum(c['compressed_bytes'] for c in selected)
    (EVAL / 'data').mkdir(parents=True, exist_ok=True)
    (EVAL / 'data/g2-selection.json').write_text(json.dumps(dict(seed=SEED, rule=__doc__.split('usage')[0].strip(), candidates=len(candidates),
        candidates_found_in_archives=sum(c in where for c in candidates), drawn=n, budget_gb=budget_gb, skipped_before_filling=skipped,
        total_bytes=total, total_compressed_bytes=net, selected=selected,
        reserve=dict(note='drawn, not downloaded, not parsed', clips=len(reserve), instructions=len(instructions({c['clip'] for c in reserve})),
                     total_bytes=sum(c['bytes'] for c in reserve), total_compressed_bytes=sum(c['compressed_bytes'] for c in reserve), items=reserve)), indent=1), encoding='utf-8')
    (EVAL / 'data/sets-g2.json').write_text(json.dumps(dict(source='release_annotationsV1.csv', seed=SEED, clips=[c['clip'] for c in selected],
        reserve_clips=[c['clip'] for c in reserve], G2=g2), ensure_ascii=False, indent=1), encoding='utf-8')
    print('candidate clips', len(candidates), '| in the six archives', sum(c in where for c in candidates), '| drawn', len(chosen), '| skipped on the way', len(skipped))
    print('G2 clips', len(selected), '| instructions', len(g2), '| unique texts', len({r['text'] for r in g2}), '| texts that also occur in G/T_dev/T_test', sum(r['text_in_earlier_set'] for r in g2))
    print('download: on disk GB', round(total / 1e9, 2), '| over the network GB', round(net / 1e9, 2), '| largest MB', round(max(c['bytes'] for c in selected) / 1e6, 1))
    print('reserve clips', len(reserve), '| instructions', len(instructions({c['clip'] for c in reserve})), '| on disk GB', round(sum(c['bytes'] for c in reserve) / 1e9, 2))
    by = {}
    for c in selected: by[c['archive']] = by.get(c['archive'], 0) + 1
    print('archives', by)


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 40, float(sys.argv[2]) if len(sys.argv) > 2 else 3.4)
