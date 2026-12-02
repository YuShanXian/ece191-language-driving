"""Download the nuPlan logs of set G2 (data/g2-selection.json) out of the public archives, one member each, by HTTP range.

Each log: local zip header -> compressed bytes (resumed on a dropped connection) -> inflate -> size and CRC-32 against the archive's
member list -> SQLite quick_check and the log's own name -> rename from .partial -> receipt in data/nuplan/receipts/<clip>.json.
Nothing existing is overwritten: a log that is already there with a receipt of the same size is left alone.

usage (Windows python, isolated):  python -I g2_fetch.py [workers=3]
target folder: data/nuplan/db-g2 (kept apart from data/nuplan/db, whose content defines set G in make_sets.py)
"""
import concurrent.futures, hashlib, json, shutil, sqlite3, struct, sys, time, urllib.request, zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import HERE, ROOT
BASE = 'https://motional-nuplan.s3.ap-northeast-1.amazonaws.com/public/nuplan-v1.1/'
TARGET = ROOT / 'data/nuplan/db-g2'
RECEIPTS = ROOT / 'data/nuplan/receipts'


def ranged(url, start, length):
    req = urllib.request.Request(url, headers={'Range': f'bytes={start}-{start + length - 1}'})
    r = urllib.request.urlopen(req, timeout=90)
    if r.status != 206:
        r.close(); raise RuntimeError('server ignored the range request')
    return r


def fetch(item):
    clip = item['clip']; path = TARGET / f'{clip}.db'; receipt = RECEIPTS / f'{clip}.json'
    if path.exists():
        if not receipt.exists(): raise FileExistsError(f'log without a receipt: {path}')
        record = json.loads(receipt.read_text(encoding='utf-8'))
        if path.stat().st_size != record['bytes']: raise ValueError(f'size differs from its receipt: {path}')
        return dict(record, already_there=True)
    if receipt.exists(): raise FileExistsError(f'receipt without a log: {receipt}')
    if shutil.disk_usage(ROOT).free < item['bytes'] + 5 * 1024 ** 3: raise OSError('less than 5 GB would stay free')
    if item['method'] not in (0, 8): raise ValueError(f'unexpected zip method {item["method"]}')
    url = BASE + item['archive']; network = 0
    with ranged(url, item['header_offset'], 30) as r: head = r.read(30)
    network += 30
    sig, _, _, method, _, _, _, _, _, name_len, extra_len = struct.unpack('<IHHHHHIIIHH', head)
    if sig != 0x04034b50 or method != item['method']: raise ValueError('local header does not match the member list')
    with ranged(url, item['header_offset'] + 30, name_len) as r: name = r.read(name_len).decode('utf-8')
    network += name_len
    if name != item['member']: raise ValueError(f'member name differs: {name}')
    start = item['header_offset'] + 30 + name_len + extra_len; total = item['compressed_bytes']
    partial = path.with_suffix('.db.partial'); digest = hashlib.sha256(); crc = 0; written = 0; got = 0; failures = 0
    inflate = zlib.decompressobj(-15) if item['method'] == 8 else None
    with partial.open('wb') as out:
        while got < total:
            try:
                with ranged(url, start + got, total - got) as r:
                    while True:
                        block = r.read(1024 * 1024)
                        if not block: break
                        got += len(block); network += len(block)
                        data = inflate.decompress(block) if inflate else block
                        out.write(data); digest.update(data); crc = zlib.crc32(data, crc); written += len(data)
                if got < total: raise IOError('connection closed early')
            except Exception as e:
                failures += 1
                if failures > 8: raise
                print(f'  retry {failures} for {clip} at {got}/{total}: {type(e).__name__} {str(e)[:80]}', flush=True)
                time.sleep(3 * failures)
        if inflate:
            data = inflate.flush(); out.write(data); digest.update(data); crc = zlib.crc32(data, crc); written += len(data)
    if written != item['bytes'] or (crc & 0xffffffff) != item['crc32']:
        raise ValueError(f'{clip}: size or CRC differs from the archive ({written} vs {item["bytes"]})')
    con = sqlite3.connect(partial.as_uri() + '?mode=ro', uri=True)
    try:
        if con.execute('PRAGMA quick_check').fetchall() != [('ok',)]: raise ValueError(f'{clip}: SQLite quick_check failed')
        if con.execute('SELECT logfile FROM log LIMIT 1').fetchone()[0] != clip: raise ValueError(f'{clip}: the file is another log')
    finally:
        con.close()
    partial.replace(path)
    record = dict(clip=clip, bytes=written, sha256=digest.hexdigest(), source=url, member=item['member'], archive_etag=item.get('etag'),
                  network_bytes=network, zip_crc_verified=True, sqlite_quick_check='ok', path=str(path.relative_to(ROOT)).replace('\\', '/'),
                  set='G2 (evaluation/doplan/data/g2-selection.json)', downloaded_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                  connection_retries=failures)
    receipt.write_text(json.dumps(record, indent=2), encoding='utf-8')
    return record


def main(workers):
    selection = json.loads((HERE / 'data/g2-selection.json').read_text(encoding='utf-8'))['selected']
    TARGET.mkdir(parents=True, exist_ok=True)
    began = time.time(); done = []; failed = []
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(fetch, item): item for item in selection}
        for f in concurrent.futures.as_completed(futures):
            item = futures[f]
            try:
                record = f.result(); done.append(record)
                print(f'{len(done) + len(failed):2d}/{len(selection)} ok   {item["clip"]}  {record["bytes"] / 1e6:6.1f} MB'
                      f'{"  (already there)" if record.get("already_there") else ""}  elapsed {time.time() - began:5.0f} s', flush=True)
            except Exception as e:
                failed.append(item['clip'])
                print(f'{len(done) + len(failed):2d}/{len(selection)} FAIL {item["clip"]}: {type(e).__name__}: {str(e)[:200]}', flush=True)
    print(f'finished: {len(done)} logs, {sum(r["bytes"] for r in done) / 1e9:.2f} GB on disk, '
          f'{sum(r.get("network_bytes", 0) for r in done if not r.get("already_there")) / 1e9:.2f} GB over the network, failed {failed}, {time.time() - began:.0f} s', flush=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 3)
