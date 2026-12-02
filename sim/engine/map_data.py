"""Navigation-only expanded map, with geometrically validated missing junction links."""

import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.affinity import translate
from pyproj import Transformer
from .geometry import RoadGraph, RoadNode
from .runtime_paths import map_file


# v48: every scene loads the whole Las Vegas map; a scene only chooses the start pose.
MAP_HALF_SIZE = 9000


def load_graph(origin, epsg, map_path=None, mode="safe"):
    p = map_file(map_path)
    transform = Transformer.from_crs(epsg, 4326, always_xy=True)
    corners = [
        transform.transform(*(origin + [x, y])) for x in [-MAP_HALF_SIZE, MAP_HALF_SIZE] for y in [-MAP_HALF_SIZE, MAP_HALF_SIZE]
    ]
    bbox = (
        min(q[0] for q in corners),
        min(q[1] for q in corners),
        max(q[0] for q in corners),
        max(q[1] for q in corners),
    )

    def read(layer):
        return gpd.read_file(p, layer=layer, bbox=bbox, fid_as_index=True).to_crs(epsg=epsg)

    lanes = read("lanes_polygons")
    conn = read("gen_lane_connectors_scaled_width_polygons")
    links = read("lane_connectors")
    baselines = read("baseline_paths")
    lines = {}
    for _, r in baselines.iterrows():
        if r.geometry.geom_type != "LineString":
            continue
        if pd.notna(r.lane_fid):
            key = "L" + str(int(r.lane_fid))
        elif pd.notna(r.lane_connector_fid):
            key = "C" + str(int(r.lane_connector_fid))
        else:
            continue
        lines[key] = translate(r.geometry, -origin[0], -origin[1])
    nodes = []
    edges = {}
    for _, r in lanes.iterrows():
        key = "L" + str(int(r.lane_fid))
        if key not in lines:
            continue
        nodes.append(
            RoadNode(
                key,
                translate(r.geometry, -origin[0], -origin[1]),
                lines[key],
                "lane",
                int(r.lane_group_fid),
                int(r.lane_index),
            )
        )
    for _, r in conn.iterrows():
        key = "C" + str(int(r.lane_connector_fid))
        if key in lines:
            nodes.append(
                RoadNode(
                    key, translate(r.geometry, -origin[0], -origin[1]), lines[key], "connector"
                )
            )
    keys = {n.key for n in nodes}

    def add(a, b, relation):
        if a in keys and b in keys:
            edges.setdefault(a, {})[b] = relation

    for fid, r in links.iterrows():
        add("L" + str(int(r.exit_lane_fid)), "C" + str(int(fid)), "forward")
        add("C" + str(int(fid)), "L" + str(int(r.entry_lane_fid)), "forward")
    for _, group in lanes.groupby("lane_group_fid"):
        for _, a in group.iterrows():
            for _, b in group.iterrows():
                if abs(a.lane_index - b.lane_index) == 1:
                    add(
                        "L" + str(int(a.lane_fid)),
                        "L" + str(int(b.lane_fid)),
                        "left" if b.lane_index < a.lane_index else "right",
                    )
    intersections = read("intersections")
    junctions, junction_info = [], {}
    for fid, r in intersections.iterrows():
        if r.geometry.is_empty:
            continue
        # nuPlan IntersectionType: 0 default, 1 traffic light, 2 stop sign,
        # 3 lane branch, 4 lane merge, 5 pass-through (a segment join, not a junction).
        junction_info[int(fid)] = dict(type=int(r.intersection_type_fid), mini=bool(r.is_mini), index=len(junctions))
        junctions.append(translate(r.geometry, -origin[0], -origin[1]))
    connector_junction = {"C" + str(int(fid)): int(r.intersection_fid)
                          for fid, r in links.iterrows() if pd.notna(r.intersection_fid)}
    try:
        crosswalks = [translate(shape, -origin[0], -origin[1])
                      for shape in read("crosswalks").geometry if not shape.is_empty]
    except Exception:
        crosswalks = []
    if mode == 'safe':
        from .safety import build_graph
        graph = build_graph(nodes, edges, junctions)
        graph.crosswalk_shapes = crosswalks
        graph.junction_info, graph.connector_junction = junction_info, connector_junction
        return graph
    from .junctions import complete_intersections
    graph = complete_intersections(nodes, edges, junctions)
    graph.mode = 'exploration'
    graph.crosswalk_shapes = crosswalks
    graph.junction_info, graph.connector_junction = junction_info, connector_junction
    return graph
