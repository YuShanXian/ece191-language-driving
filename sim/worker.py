"""Persistent JSON-lines planner. Scene geometry is loaded once per worker."""

import json, sys, time, traceback, contextlib
from engine.scene import get_scene
from engine.planner import plan
from engine.normalize import normalize
from engine.contract import validate

for line in sys.stdin:
    request = {}
    try:
        request = json.loads(line)
        started = time.perf_counter()
        with contextlib.redirect_stdout(sys.stderr):
            op = request.get("op")
            if op == "scene":
                scene = get_scene(int(request["scene"]), request.get('mode', 'safe'))
                from engine.test_starts import start as test_start
                from engine import places
                result = {
                    "scene": scene.number,
                    "mode": scene.mode,
                    "roads": scene.roads,
                    "start": test_start(scene,request.get('start')),
                    "node_count": len(scene.nodes),
                    # v50: names of the big places, printed on the map. v53: in safe mode each carries its id and is a
                    # pin that can be clicked to drive there; exploration mode plans no places, so there they are names only.
                    "places": [p if scene.mode == "safe" else {k: v for k, v in p.items() if k != "id"} for p in places.labels(scene)],
                    # v52: every place a route can end at, for the destination list (safe mode plans places; exploration does not)
                    "destinations": places.catalog(scene) if scene.mode == "safe" else [],
                }
            elif op == "normalize":
                # Provider timing is transport metadata, not part of the instruction contract.
                value = dict(request["plan"])
                metadata = value.pop("model_info", None)
                validate(value)
                result = normalize(value)
                if metadata is not None:
                    result["model_info"] = metadata
            else:
                result = plan(request)
        print(
            json.dumps(
                {
                    "id": request["id"],
                    "result": result,
                    "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
                },
                separators=(",", ":"),
            ),
            flush=True,
        )
    except Exception as e:
        traceback.print_exc(file=sys.stderr)
        print(json.dumps({"id": request.get("id"), "error": str(e)}), flush=True)
