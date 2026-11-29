"""Build ``shapes.txt`` from the Nottingham City Council tram-route layer (OGL v3.0).

The source is a per-rail CAD translation (two tracks, four rails) covering both NET lines.
This module nodes the parts, bridges a 4.8 m CAD gap just north of Butler's Hill, stitches the
two rails of each track, and walks a shortest path through the NaPTAN station points in
``route_stops.csv`` order. No OpenStreetMap geometry is used.

Shape ids are ``<route_id>_<direction_id>`` (for example ``1_1`` is Line 1 towards Hucknall).
"""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path

from pyproj import Transformer
from shapely import STRtree, transform as shapely_transform
from shapely.geometry import LineString, MultiLineString, Point, shape
from shapely.ops import substring

from net_gtfs.gtfs_io import write_gtfs
from net_gtfs.platforms import load_naptan

GEOJSON = "data/sources/ncc-tram-route.geojson"
SNAP_M = 1.0
BRIDGE_M = 6.0
RAIL_MIN_M, RAIL_MAX_M = 0.8, 1.7
TO27700 = Transformer.from_crs(4326, 27700, always_xy=True)
TO4326 = Transformer.from_crs(27700, 4326, always_xy=True)
SHAPE_IDS = {("1", 1): "1_1", ("1", 0): "1_0", ("2", 0): "2_0", ("2", 1): "2_1"}
# Published Line 2 running length is about 15.5–15.8 km; Line 1 about 22.4–22.6 km.


def _project(geom):
    def _xy(coords):
        x, y = TO27700.transform(coords[:, 0], coords[:, 1])
        coords = coords.copy()
        coords[:, 0] = x
        coords[:, 1] = y
        return coords
    return shapely_transform(geom, _xy)


def _unproject(x: float, y: float) -> tuple[float, float]:
    lon, lat = TO4326.transform(x, y)
    return lat, lon


class Graph:
    def __init__(self, snap: float = SNAP_M):
        self.snap = snap
        self.nodes: list[tuple[float, float]] = []
        self.adj: dict[int, list[tuple[int, float, tuple]]] = defaultdict(list)
        self._grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        self.main: set[int] = set()

    def _find(self, x: float, y: float) -> int | None:
        key = (round(x / self.snap), round(y / self.snap))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i in self._grid.get((key[0] + dx, key[1] + dy), ()):
                    nx, ny = self.nodes[i]
                    if (nx - x) ** 2 + (ny - y) ** 2 <= self.snap ** 2:
                        return i
        return None

    def _add_node(self, x: float, y: float) -> int:
        existing = self._find(x, y)
        if existing is not None:
            return existing
        i = len(self.nodes)
        self.nodes.append((x, y))
        self._grid[(round(x / self.snap), round(y / self.snap))].append(i)
        return i

    def add_line(self, line: LineString) -> None:
        coords = list(line.coords)
        for a, b in zip(coords, coords[1:]):
            if a == b:
                continue
            i, j = self._add_node(*a), self._add_node(*b)
            if i == j:
                continue
            length = math.hypot(b[0] - a[0], b[1] - a[1])
            self.adj[i].append((j, length, (a, b)))
            self.adj[j].append((i, length, (b, a)))

    def nearest_node(self, x: float, y: float, max_d: float = 80.0, restrict: set[int] | None = None):
        best, best_d = None, 1e18
        gx, gy = round(x / self.snap), round(y / self.snap)
        reach = int(max_d / self.snap) + 2
        for radius in range(reach):
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    if radius and max(abs(dx), abs(dy)) != radius:
                        continue
                    for i in self._grid.get((gx + dx, gy + dy), ()):
                        if restrict is not None and i not in restrict:
                            continue
                        nx, ny = self.nodes[i]
                        d = math.hypot(nx - x, ny - y)
                        if d < best_d:
                            best_d, best = d, i
            if best is not None and best_d < radius * self.snap * 0.5:
                break
        return best, best_d


def _node_parts(parts: list[LineString], tol: float = 1.0) -> list[LineString]:
    parts = [p for p in parts if p.length >= 0.05]
    tree = STRtree(parts)
    split_at: list[list] = [[] for _ in parts]
    for i, part in enumerate(parts):
        for end in (Point(part.coords[0]), Point(part.coords[-1])):
            for j in tree.query(end.buffer(tol)):
                other = parts[int(j)]
                if other.distance(end) <= tol:
                    split_at[int(j)].append(other.interpolate(other.project(end)))
    out = []
    for i, part in enumerate(parts):
        if not split_at[i]:
            out.append(part)
            continue
        cuts = {0.0, part.length}
        for pt in split_at[i]:
            cuts.add(max(0.0, min(part.length, part.project(pt))))
        ordered = sorted(cuts)
        for a, b in zip(ordered, ordered[1:]):
            if b - a < 0.04:
                continue
            seg = substring(part, a, b)
            if seg.geom_type == "LineString" and seg.length >= 0.04:
                out.append(seg)
    return out


def _components(graph: Graph) -> list[list[int]]:
    seen: set[int] = set()
    comps = []
    for i in range(len(graph.nodes)):
        if i in seen or i not in graph.adj:
            continue
        stack = [i]
        comp = []
        while stack:
            u = stack.pop()
            if u in seen:
                continue
            seen.add(u)
            comp.append(u)
            for v, _, _ in graph.adj[u]:
                if v not in seen:
                    stack.append(v)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    return comps


def _build_graph(feats) -> Graph:
    raw = [p for feat in feats for p in feat.geoms if p.length >= 0.05]
    noded = _node_parts(raw, tol=1.0)
    graph = Graph()
    for part in noded:
        graph.add_line(part)
    comps = _components(graph)
    graph.main = set(comps[0]) if comps else set()

    def nearest_main(i: int, max_d: float):
        x, y = graph.nodes[i]
        gx, gy = round(x / graph.snap), round(y / graph.snap)
        best_j, best_d = None, 1e18
        reach = int(max_d / graph.snap) + 2
        for radius in range(reach):
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    for j in graph._grid.get((gx + dx, gy + dy), ()):
                        if j not in graph.main:
                            continue
                        d = math.hypot(x - graph.nodes[j][0], y - graph.nodes[j][1])
                        if d < best_d:
                            best_d, best_j = d, j
            if best_j is not None and best_d < radius * graph.snap * 0.5:
                break
        return best_j, best_d

    for comp in comps[1:]:
        pair, gap = None, 1e18
        for i in comp:
            j, d = nearest_main(i, BRIDGE_M)
            if j is not None and d < gap:
                gap, pair = d, (i, j)
        if pair and gap <= BRIDGE_M:
            i, j = pair
            a, b = graph.nodes[i], graph.nodes[j]
            graph.adj[i].append((j, gap, (a, b)))
            graph.adj[j].append((i, gap, (b, a)))
            graph.main |= set(comp)

    # Stitch the two rails of each track so a path cannot be forced out-and-back to a terminus.
    for i, (x, y) in enumerate(graph.nodes):
        gx, gy = round(x / graph.snap), round(y / graph.snap)
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                for j in graph._grid.get((gx + dx, gy + dy), ()):
                    if j <= i:
                        continue
                    d = math.hypot(x - graph.nodes[j][0], y - graph.nodes[j][1])
                    if RAIL_MIN_M < d <= RAIL_MAX_M:
                        a, b = graph.nodes[i], graph.nodes[j]
                        graph.adj[i].append((j, d, (a, b)))
                        graph.adj[j].append((i, d, (b, a)))
    graph.main = set(range(len(graph.nodes)))
    return graph


def _dijkstra(graph: Graph, src: int, dst: int, allowed: set[int] | None = None):
    import heapq
    dist = {src: 0.0}
    prev: dict[int, int] = {}
    heap = [(0.0, src)]
    seen: set[int] = set()
    while heap:
        d, u = heapq.heappop(heap)
        if u in seen:
            continue
        seen.add(u)
        if u == dst:
            break
        for v, w, _ in graph.adj[u]:
            if allowed is not None and v not in allowed and v != dst:
                continue
            nd = d + w
            if nd < dist.get(v, 1e18):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(heap, (nd, v))
    if dst not in dist:
        return None, None
    path = [dst]
    while path[-1] != src:
        path.append(prev[path[-1]])
    path.reverse()
    return path, dist[dst]


def _path_coords(graph: Graph, path: list[int]) -> list[tuple[float, float]]:
    coords = [graph.nodes[path[0]]]
    for a, b in zip(path, path[1:]):
        chosen = None
        for v, _, c in graph.adj[a]:
            if v == b:
                chosen = c
                break
        if chosen:
            coords.extend(chosen[1:])
        else:
            coords.append(graph.nodes[b])
    out = [coords[0]]
    for pt in coords[1:]:
        if pt != out[-1]:
            out.append(pt)
    return out


def _edge_index(graph: Graph):
    segs, meta = [], []
    for u, nbrs in graph.adj.items():
        for v, _, _ in nbrs:
            if u >= v:
                continue
            segs.append(LineString([graph.nodes[u], graph.nodes[v]]))
            meta.append((u, v))
    return STRtree(segs), segs, meta


def _insert_on_edge(graph: Graph, u: int, v: int, x: float, y: float) -> int:
    for n in (u, v):
        if math.hypot(graph.nodes[n][0] - x, graph.nodes[n][1] - y) <= 0.15:
            return n
    nid = graph._add_node(x, y)

    def connect(a, b):
        if a == b or any(t[0] == b for t in graph.adj[a]):
            return
        pa, pb = graph.nodes[a], graph.nodes[b]
        w = math.hypot(pa[0] - pb[0], pa[1] - pb[1])
        graph.adj[a].append((b, w, (pa, pb)))
        graph.adj[b].append((a, w, (pb, pa)))

    connect(u, nid)
    connect(nid, v)
    return nid


def _candidate_snaps(graph: Graph, tree, segs, meta, x: float, y: float, max_d: float = 30.0, limit: int = 6):
    """One snap per nearby rail, clustered at 2 m, closest first."""
    pt = Point(x, y)
    hits = list(tree.query(pt.buffer(max_d)))
    scored = []
    for i in hits:
        seg = segs[int(i)]
        d = seg.distance(pt)
        if d > max_d:
            continue
        proj = seg.interpolate(seg.project(pt))
        scored.append((d, proj.x, proj.y, int(i)))
    scored.sort()
    chosen = []
    for d, px, py, i in scored:
        if any(math.hypot(px - cx, py - cy) < 2.0 for _, cx, cy, _ in chosen):
            continue
        chosen.append((d, px, py, i))
        if len(chosen) >= limit:
            break
    nodes = []
    for d, px, py, i in chosen:
        u, v = meta[i]
        nodes.append((_insert_on_edge(graph, u, v, px, py), d))
    if not nodes:
        n, d = graph.nearest_node(x, y, max_d=120)
        if n is not None:
            nodes.append((n, d))
    return nodes


def _corridor_nodes(graph: Graph, a: tuple[float, float], b: tuple[float, float], width: float) -> set[int]:
    corridor = LineString([a, b]).buffer(width, cap_style="round")
    allowed = set()
    for i, (x, y) in enumerate(graph.nodes):
        if corridor.contains(Point(x, y)) or corridor.distance(Point(x, y)) <= 0.5:
            allowed.add(i)
    return allowed


def _route_leg(graph: Graph, tree, segs, meta, a: tuple[float, float], b: tuple[float, float]):
    straight = math.hypot(a[0] - b[0], a[1] - b[1])
    cap = max(straight * 1.55, straight + 200)
    starts = _candidate_snaps(graph, tree, segs, meta, *a)
    ends = _candidate_snaps(graph, tree, segs, meta, *b)
    best = None
    for ia, da in starts:
        for ib, db in ends:
            if ia == ib:
                continue
            path, dist = _dijkstra(graph, ia, ib)
            if path is None:
                continue
            if dist <= cap and (best is None or dist < best[0]):
                best = (dist, path, da, db)
    if best:
        return best
    # Prefer a path that stays near the stop-to-stop chord (kills depot / terminus loops).
    for width in (120.0, 220.0, 400.0):
        allowed = _corridor_nodes(graph, a, b, width)
        for ia, da in starts:
            for ib, db in ends:
                if ia == ib:
                    continue
                path, dist = _dijkstra(graph, ia, ib, allowed=allowed | {ia, ib})
                if path is None:
                    continue
                if best is None or dist < best[0]:
                    best = (dist, path, da, db)
        if best and best[0] <= max(cap, straight * 2.0):
            return best
    # Last resort: unconstrained shortest of the first candidates.
    ia, da = starts[0]
    ib, db = ends[0]
    path, dist = _dijkstra(graph, ia, ib)
    if path is None:
        raise RuntimeError(f"no path between {a} and {b}")
    return dist, path, da, db


def _load_features(root: Path):
    payload = json.loads((root / GEOJSON).read_text())
    feats = []
    for feature in payload["features"]:
        geom = _project(shape(feature["geometry"]))
        feats.append(geom if geom.geom_type == "MultiLineString" else MultiLineString([geom]))
    return feats


def _stop_coords(root: Path) -> tuple[dict[str, tuple[float, float]], dict[tuple[str, int], list[str]]]:
    naptan = load_naptan(root)
    coords = {}
    for key, station in naptan.items():
        parent = station["parent"]
        if parent:
            coords[key] = TO27700.transform(float(parent["lon"]), float(parent["lat"]))
    ordered: dict[tuple[str, int], list[tuple[int, str]]] = defaultdict(list)
    with (root / "data" / "config" / "route_stops.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            ordered[(row["route_id"], int(row["direction_id"]))].append((int(row["seq"]), row["stop_key"]))
    sequences = {key: [k for _, k in sorted(pairs)] for key, pairs in ordered.items()}
    return coords, sequences


def _simplify(coords: list[tuple[float, float]], tol: float = 1.5) -> list[tuple[float, float]]:
    if len(coords) <= 2:
        return coords
    return list(LineString(coords).simplify(tol, preserve_topology=False).coords)


def build_shapes(root: Path) -> dict[str, list[tuple[float, float]]]:
    """Write ``shapes.txt`` with one polyline per route-direction and return the lines in EPSG:27700."""
    feats = _load_features(root)
    graph = _build_graph(feats)
    tree, segs, meta = _edge_index(graph)
    coords, sequences = _stop_coords(root)
    built: dict[str, list[tuple[float, float]]] = {}
    for key, shape_id in SHAPE_IDS.items():
        keys = sequences[key]
        all_coords: list[tuple[float, float]] = []
        for a_key, b_key in zip(keys, keys[1:]):
            dist, path, _, _ = _route_leg(graph, tree, segs, meta, coords[a_key], coords[b_key])
            piece = _path_coords(graph, path)
            if not all_coords:
                all_coords.extend(piece)
            else:
                all_coords.extend(piece[1:] if piece[0] == all_coords[-1] else piece)
        built[shape_id] = _simplify(all_coords, 1.5)
        length = LineString(built[shape_id]).length
        print(f"  shape {shape_id}: {length/1000:.2f} km, {len(built[shape_id])} points")

    rows = []
    for shape_id, line in built.items():
        travelled = 0.0
        prev = None
        for seq, (x, y) in enumerate(line, start=1):
            if prev is not None:
                travelled += math.hypot(x - prev[0], y - prev[1])
            prev = (x, y)
            lat, lon = _unproject(x, y)
            rows.append({
                "shape_id": shape_id,
                "shape_pt_lat": f"{lat:.6f}",
                "shape_pt_lon": f"{lon:.6f}",
                "shape_pt_sequence": seq,
                "shape_dist_traveled": f"{travelled:.1f}",
            })
    write_gtfs(
        root, "shapes.txt",
        ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence", "shape_dist_traveled"],
        rows,
    )
    return built
