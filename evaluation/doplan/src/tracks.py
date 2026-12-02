"""nuPlan log -> the ego track at doPlan's video frame rate, in Scene 1's frame.

doPlan's videos and gps.csv take every 4th lidar sweep (5 per second of driving); an annotation's
start_frame / end_frame index those video frames. gps.csv row k is lidar sweep OFFSET + 4k; the offset
is read from gps.csv where the project has one and checked to be the same everywhere.
"""
import csv, json, math, sqlite3, sys
from pathlib import Path
import numpy as np
from common import ROOT, EVAL, DB_DIR, REAR_AXLE_TO_CENTER, to_local, frame
OUT = EVAL / 'results/tracks'; OUT.mkdir(parents=True, exist_ok=True)
DEFAULT_OFFSET = 22


def track(clip):
    db = sqlite3.connect((DB_DIR / f'{clip}.db').as_uri() + '?mode=ro', uri=True); cur = db.cursor()   # read-only: the log is never written
    epsg = cur.execute('select distinct epsg from ego_pose').fetchall()
    assert len(epsg) == 1 and int(epsg[0][0]) == int(frame()[1]), (clip, epsg)
    rows = cur.execute('select l.timestamp, e.x, e.y, e.qw, e.qx, e.qy, e.qz, e.vx, e.vy from lidar_pc l join ego_pose e on e.token = l.ego_pose_token '
                       'order by l.timestamp').fetchall()
    sweeps = np.array(rows, float)
    offset, checked = DEFAULT_OFFSET, None
    gps = ROOT / f'data/doplan/{clip}/gps.csv'
    if gps.exists():
        g = list(csv.DictReader(open(gps)))
        first = int(g[0]['timestamp_us'])
        offset = int(np.argmin(np.abs(sweeps[:, 0] - first)))
        k = len(g) - 1
        checked = dict(rows=len(g), offset=offset, first_error_us=float(sweeps[offset, 0] - first),
                       last_error_us=float(sweeps[min(len(sweeps) - 1, offset + 4 * k), 0] - int(g[k]['timestamp_us'])))
    s = sweeps[offset::4]
    yaw = np.arctan2(2 * (s[:, 3] * s[:, 6] + s[:, 4] * s[:, 5]), 1 - 2 * (s[:, 5] ** 2 + s[:, 6] ** 2))
    x, y, h = to_local(s[:, 1] + REAR_AXLE_TO_CENTER * np.cos(yaw), s[:, 2] + REAR_AXLE_TO_CENTER * np.sin(yaw), yaw)
    v = np.hypot(s[:, 7], s[:, 8])
    lights = {}
    # Traffic-light state per video frame: {frame: {connector_fid: 'red'|'green'}} (kept for later use).
    return dict(clip=clip, frames=len(s), offset=offset, gps_check=checked, t=((s[:, 0] - s[0, 0]) / 1e6).round(3).tolist(),
                x=x.round(3).tolist(), y=y.round(3).tolist(), h=h.round(4).tolist(), v=v.round(3).tolist())


if __name__ == '__main__':
    clips = sorted(p.stem for p in DB_DIR.glob('*.db'))
    for clip in clips:
        t = track(clip)
        (OUT / f'{clip}.json').write_text(json.dumps(t))
        print(clip, 'frames', t['frames'], 'seconds', t['t'][-1], 'offset', t['offset'], t['gps_check'])
