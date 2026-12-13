"""
Offline generator for the Belagavi street pass.

Reads the OSM-derived road network in Content/Python/belagavi_city.json and writes:
  * SourceArt/Belagavi/Streets_<tile>.obj   - road surface meshes (rounded joins, no gaps at bends)
  * SourceArt/Belagavi/Markings_<tile>.obj  - white centre dashes + edge lines, cut back at junctions
  * Content/Python/belagavi_streets.json    - manifest (mesh bounds, re-fitted buildings, stats)
  * Content/Python/belagavi_streets_preview.png (if Pillow is installed)

Pure Python (no shapely/numpy). Coordinates in the OBJ files are Unreal centimetres
(X east, Y north, Z up); build_belagavi_streets_ue.py detects whatever axis/unit conversion
the importer applies and compensates for it.
"""

import json
import math
import random
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CITY_PATH = ROOT / "Content/Python/belagavi_city.json"
ROUTE_PATH = ROOT / "RL/circuit_track_points.json"
MESH_DIR = ROOT / "SourceArt/Belagavi"
MANIFEST_PATH = ROOT / "Content/Python/belagavi_streets.json"
PREVIEW_PATH = ROOT / "Content/Python/belagavi_streets_preview.png"

GROUND_TOP_CM = 90.0
ROAD_TOP_CM = 102.0
MARKING_TOP_CM = 102.8          # 8 mm above asphalt; markings have no collision
TILES = 3                       # 3 x 3 mesh tiles
DISC_SIDES = 24

DASH_LEN_M = 3.0                # IRC-style broken centre line
GAP_LEN_M = 4.5
CENTRE_W_M = 0.12
EDGE_W_M = 0.15
EDGE_INSET_M = 0.35
SAMPLE_M = 0.25

BUILDING_CLEARANCE_M = 1.2      # footpath strip between road edge and facade
BUILDING_GAP_M = 0.8
BUILDING_CELL_M = 0.5
MAX_BUILDINGS = 100000
MIN_SIDE_M = 4.0
MIN_AREA_M2 = 24.0
PALETTE = 5                     # building colour variants, materials created in Unreal


# --------------------------------------------------------------------------- helpers
def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


class SegmentGrid:
    """Spatial hash of road centreline segments (capsules)."""

    def __init__(self, cell=20.0):
        self.cell = cell
        self.cells = {}
        self.items = []

    def add(self, a, b, radius, road_index):
        idx = len(self.items)
        self.items.append((a[0], a[1], b[0], b[1], radius, road_index))
        x0, x1 = sorted((a[0], b[0]))
        y0, y1 = sorted((a[1], b[1]))
        r = radius + 4.0
        for i in range(int(math.floor((x0 - r) / self.cell)), int(math.floor((x1 + r) / self.cell)) + 1):
            for j in range(int(math.floor((y0 - r) / self.cell)), int(math.floor((y1 + r) / self.cell)) + 1):
                self.cells.setdefault((i, j), []).append(idx)

    def near(self, x, y):
        return self.cells.get((int(math.floor(x / self.cell)), int(math.floor(y / self.cell))), ())

    def blocked(self, x, y, pad, skip=None):
        """True if (x, y) lies within radius+pad of any segment whose road is not in skip."""
        for idx in self.near(x, y):
            ax, ay, bx, by, radius, road = self.items[idx]
            if skip is not None and road in skip:
                continue
            if seg_dist(x, y, ax, ay, bx, by) < radius + pad:
                return True
        return False


class Mesh:
    def __init__(self):
        self.v = []
        self.f = []   # (v0, v1, v2, normal_index)
        self.normals = []
        self._nidx = {}

    def n(self, nx, ny, nz):
        key = (round(nx, 4), round(ny, 4), round(nz, 4))
        if key not in self._nidx:
            self._nidx[key] = len(self.normals)
            self.normals.append(key)
        return self._nidx[key]

    def vert(self, x, y, z):
        self.v.append((x, y, z))
        return len(self.v) - 1

    def tri2(self, a, b, c, nx, ny, nz):
        """Double-sided triangle: (a, b, c) with normal n and (a, c, b) with -n."""
        self.f.append((a, b, c, self.n(nx, ny, nz)))
        self.f.append((a, c, b, self.n(-nx, -ny, -nz)))

    def quad_up(self, p, z):
        ids = [self.vert(x, y, z) for x, y in p]
        # orient CCW seen from +Z
        area = sum(p[i][0] * p[(i + 1) % 4][1] - p[(i + 1) % 4][0] * p[i][1] for i in range(4))
        if area < 0:
            ids = ids[::-1]
        self.tri2(ids[0], ids[1], ids[2], 0, 0, 1)
        self.tri2(ids[0], ids[2], ids[3], 0, 0, 1)

    def wall(self, a, b, z0, z1):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return
        nx, ny = dy / length, -dx / length
        i0 = self.vert(a[0], a[1], z0)
        i1 = self.vert(b[0], b[1], z0)
        i2 = self.vert(b[0], b[1], z1)
        i3 = self.vert(a[0], a[1], z1)
        self.tri2(i0, i1, i2, nx, ny, 0)
        self.tri2(i0, i2, i3, nx, ny, 0)

    def disc(self, cx, cy, r, z, z0=None, sides=DISC_SIDES):
        c = self.vert(cx, cy, z)
        ring = [(cx + r * math.cos(2 * math.pi * k / sides), cy + r * math.sin(2 * math.pi * k / sides)) for k in range(sides)]
        ids = [self.vert(x, y, z) for x, y in ring]
        for k in range(sides):
            self.tri2(c, ids[k], ids[(k + 1) % sides], 0, 0, 1)
        if z0 is not None:
            for k in range(sides):
                self.wall(ring[k], ring[(k + 1) % sides], z0, z)

    def bounds(self):
        xs = [p[0] for p in self.v]
        ys = [p[1] for p in self.v]
        zs = [p[2] for p in self.v]
        return [min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]

    def write_obj(self, path, name):
        lines = ["# Belagavi street pass - Unreal centimetres, X east, Y north, Z up",
                 "# Road data: OpenStreetMap contributors, ODbL 1.0", "o " + name]
        lines += ["v %.1f %.1f %.1f" % p for p in self.v]
        lines += ["vt %.4f %.4f" % (p[0] / 500.0, p[1] / 500.0) for p in self.v]
        lines += ["vn %g %g %g" % n for n in self.normals]
        for a, b, c, n in self.f:
            n += 1
            lines.append("f %d/%d/%d %d/%d/%d %d/%d/%d" % (a + 1, a + 1, n, b + 1, b + 1, n, c + 1, c + 1, n))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def tile_of(x_m, y_m, half):
    size = 2.0 * half / TILES
    i = min(TILES - 1, max(0, int((x_m + half) // size)))
    j = min(TILES - 1, max(0, int((y_m + half) // size)))
    return i, j


def offset_polyline(points, d):
    """Mitred offset to the left by d metres (negative = right)."""
    out = []
    n = len(points)
    for k in range(n):
        if k == 0:
            tx, ty = points[1][0] - points[0][0], points[1][1] - points[0][1]
            l = math.hypot(tx, ty)
            nx, ny = -ty / l, tx / l
            out.append((points[0][0] + nx * d, points[0][1] + ny * d))
        elif k == n - 1:
            tx, ty = points[k][0] - points[k - 1][0], points[k][1] - points[k - 1][1]
            l = math.hypot(tx, ty)
            nx, ny = -ty / l, tx / l
            out.append((points[k][0] + nx * d, points[k][1] + ny * d))
        else:
            ax, ay = points[k][0] - points[k - 1][0], points[k][1] - points[k - 1][1]
            bx, by = points[k + 1][0] - points[k][0], points[k + 1][1] - points[k][1]
            la, lb = math.hypot(ax, ay), math.hypot(bx, by)
            n1 = (-ay / la, ax / la)
            n2 = (-by / lb, bx / lb)
            mx, my = n1[0] + n2[0], n1[1] + n2[1]
            ml = math.hypot(mx, my)
            if ml < 1e-6:
                mx, my, scale = n1[0], n1[1], 1.0
            else:
                mx, my = mx / ml, my / ml
                cos_half = max(0.35, mx * n1[0] + my * n1[1])
                scale = 1.0 / cos_half
            out.append((points[k][0] + mx * d * scale, points[k][1] + my * d * scale))
    return out


def max_rectangle(free):
    """Largest all-True axis-aligned rectangle in a 2-D bool grid. Returns (area, r0, r1, c0, c1)."""
    rows = len(free)
    cols = len(free[0]) if rows else 0
    heights = [0] * cols
    best = (0, 0, -1, 0, -1)
    for r in range(rows):
        for c in range(cols):
            heights[c] = heights[c] + 1 if free[r][c] else 0
        stack = []
        for c in range(cols + 1):
            h = heights[c] if c < cols else 0
            start = c
            while stack and stack[-1][1] >= h:
                start, sh = stack.pop()
                area = sh * (c - start)
                if area > best[0]:
                    best = (area, r - sh + 1, r, start, c - 1)
            stack.append((start, h))
    return best


def rect_corners(cx, cy, w, d, yaw_deg):
    yaw = math.radians(yaw_deg)
    ux, uy = math.cos(yaw), math.sin(yaw)
    vx, vy = -uy, ux
    return [(cx + sx * w * 0.5 * ux + sy * d * 0.5 * vx, cy + sx * w * 0.5 * uy + sy * d * 0.5 * vy)
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def rects_overlap(a, b, margin):
    for poly in (a, b):
        for p, q in zip(poly, poly[1:] + poly[:1]):
            dx, dy = q[0] - p[0], q[1] - p[1]
            l = math.hypot(dx, dy)
            if l < 1e-9:
                continue
            nx, ny = -dy / l, dx / l
            pa = [x * nx + y * ny for x, y in a]
            pb = [x * nx + y * ny for x, y in b]
            if max(pa) + margin <= min(pb) or max(pb) + margin <= min(pa):
                return False
    return True


class RectGrid:
    def __init__(self, cell=25.0):
        self.cell = cell
        self.cells = {}
        self.rects = []

    def _keys(self, poly, pad):
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        for i in range(int(math.floor((min(xs) - pad) / self.cell)), int(math.floor((max(xs) + pad) / self.cell)) + 1):
            for j in range(int(math.floor((min(ys) - pad) / self.cell)), int(math.floor((max(ys) + pad) / self.cell)) + 1):
                yield i, j

    def hits(self, poly, margin):
        seen = set()
        for key in self._keys(poly, margin):
            for idx in self.cells.get(key, ()):
                if idx in seen:
                    continue
                seen.add(idx)
                if rects_overlap(poly, self.rects[idx], margin):
                    return True
        return False

    def add(self, poly):
        idx = len(self.rects)
        self.rects.append(poly)
        for key in self._keys(poly, 0.0):
            self.cells.setdefault(key, []).append(idx)


# --------------------------------------------------------------------------- main
def main():
    city = json.loads(CITY_PATH.read_text(encoding="utf-8"))
    half = float(city["half_extent_m"])
    roads = city["roads"]

    # ---- road capsule index
    grid = SegmentGrid()
    for ri, road in enumerate(roads):
        pts = road["points_m"]
        for a, b in zip(pts, pts[1:]):
            grid.add(a, b, road["width_m"] * 0.5, ri)

    # ---- continuation pairs (way splits of the same street) so markings run through them
    def end_dirs(road):
        p = road["points_m"]
        # direction pointing *out of* the road at each end
        return [(p[0], (p[0][0] - p[1][0], p[0][1] - p[1][1])), (p[-1], (p[-1][0] - p[-2][0], p[-1][1] - p[-2][1]))]

    ends = [end_dirs(r) for r in roads]
    node_degree = {}
    for ri, road_ends in enumerate(ends):
        for point, _ in road_ends:
            key = (round(point[0], 0), round(point[1], 0))
            node_degree.setdefault(key, set()).add(ri)
    continuation = {ri: set() for ri in range(len(roads))}
    for ri in range(len(roads)):
        for rj in range(ri + 1, len(roads)):
            for pa, da in ends[ri]:
                for pb, db in ends[rj]:
                    if math.dist(pa, pb) > 0.5:
                        continue
                    la, lb = math.hypot(*da), math.hypot(*db)
                    if la < 1e-6 or lb < 1e-6:
                        continue
                    # out-of-road directions of a straight continuation are opposite
                    cos = (da[0] * db[0] + da[1] * db[1]) / (la * lb)
                    degree = len(node_degree.get((round(pa[0], 0), round(pa[1], 0)), ()))
                    if cos < -math.cos(math.radians(35)) and degree <= 2 and abs(roads[ri]["width_m"] - roads[rj]["width_m"]) < 0.01:
                        continuation[ri].add(rj)
                        continuation[rj].add(ri)

    # ---- road surface meshes
    tiles = {}

    def tile_mesh(kind, x, y):
        key = (kind,) + tile_of(x, y, half)
        if key not in tiles:
            tiles[key] = Mesh()
        return tiles[key]

    disc_count = 0
    for road in roads:
        pts = road["points_m"]
        hw = road["width_m"] * 0.5
        for a, b in zip(pts, pts[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dx, dy)
            if length < 0.05:
                continue
            nx, ny = -dy / length * hw, dx / length * hw
            left = ((a[0] + nx) * 100, (a[1] + ny) * 100), ((b[0] + nx) * 100, (b[1] + ny) * 100)
            right = ((a[0] - nx) * 100, (a[1] - ny) * 100), ((b[0] - nx) * 100, (b[1] - ny) * 100)
            m = tile_mesh("Streets", (a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
            m.quad_up([left[0], left[1], right[1], right[0]], ROAD_TOP_CM)
            m.wall(left[1], left[0], GROUND_TOP_CM, ROAD_TOP_CM)
            m.wall(right[0], right[1], GROUND_TOP_CM, ROAD_TOP_CM)
        for k, p in enumerate(pts):
            if 0 < k < len(pts) - 1:
                ax, ay = p[0] - pts[k - 1][0], p[1] - pts[k - 1][1]
                bx, by = pts[k + 1][0] - p[0], pts[k + 1][1] - p[1]
                turn = abs(math.degrees(math.atan2(ax * by - ay * bx, ax * bx + ay * by)))
                if turn < 1.0:
                    continue
            m = tile_mesh("Streets", p[0], p[1])
            m.disc(p[0] * 100, p[1] * 100, hw * 100, ROAD_TOP_CM, GROUND_TOP_CM)
            disc_count += 1

    # ---- markings
    def marking_runs(points, road_index, pad, dashed):
        """Walk a polyline and return kept [start, end] point pairs per straight segment."""
        skip = {road_index} | continuation[road_index]
        runs = []
        s_total = 0.0
        for a, b in zip(points, points[1:]):
            length = math.dist(a, b)
            if length < 1e-6:
                continue
            ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            steps = max(1, int(math.ceil(length / SAMPLE_M)))
            current = None
            for k in range(steps):
                t0 = k * length / steps
                t1 = (k + 1) * length / steps
                tm = 0.5 * (t0 + t1)
                x, y = a[0] + ux * tm, a[1] + uy * tm
                keep = True
                if dashed and ((s_total + tm) % (DASH_LEN_M + GAP_LEN_M)) >= DASH_LEN_M:
                    keep = False
                if keep and grid.blocked(x, y, pad, skip):
                    keep = False
                if keep and (abs(x) > half - 1.0 or abs(y) > half - 1.0):
                    keep = False
                if keep:
                    if current is None:
                        current = [t0, t1]
                    else:
                        current[1] = t1
                elif current is not None:
                    runs.append(((a[0] + ux * current[0], a[1] + uy * current[0]), (a[0] + ux * current[1], a[1] + uy * current[1])))
                    current = None
            if current is not None:
                runs.append(((a[0] + ux * current[0], a[1] + uy * current[0]), (a[0] + ux * current[1], a[1] + uy * current[1])))
            s_total += length
        return runs

    def emit_strip(p, q, width):
        length = math.dist(p, q)
        if length < 0.2:
            return 0
        ux, uy = (q[0] - p[0]) / length, (q[1] - p[1]) / length
        nx, ny = -uy * width * 0.5, ux * width * 0.5
        quad = [((p[0] + nx) * 100, (p[1] + ny) * 100), ((q[0] + nx) * 100, (q[1] + ny) * 100),
                ((q[0] - nx) * 100, (q[1] - ny) * 100), ((p[0] - nx) * 100, (p[1] - ny) * 100)]
        tile_mesh("Markings", (p[0] + q[0]) * 0.5, (p[1] + q[1]) * 0.5).quad_up(quad, MARKING_TOP_CM)
        return length

    centre_m = 0.0
    edge_m = 0.0
    for ri, road in enumerate(roads):
        pts = road["points_m"]
        total = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
        if road["width_m"] < 6.0 or total < 12.0:
            continue
        one_way = str(road.get("one_way", "no")).lower() in ("yes", "true", "1", "-1")
        if not one_way:
            for p, q in marking_runs(pts, ri, 1.0, True):
                centre_m += emit_strip(p, q, CENTRE_W_M)
        if road["width_m"] >= 9.0:
            d = road["width_m"] * 0.5 - EDGE_INSET_M
            for side in (1.0, -1.0):
                for p, q in marking_runs(offset_polyline(pts, side * d), ri, 0.6, False):
                    edge_m += emit_strip(p, q, EDGE_W_M)

    # ---- buildings
    rng = random.Random(20261125)
    placed = RectGrid()
    buildings = []
    stats = {"osm_in": 0, "osm_kept": 0, "osm_shrunk": 0, "osm_dropped": 0, "infill_candidates": 0}

    def fit(cx, cy, w, d, yaw):
        """Shrink a footprint until it clears every road capsule; returns (cx, cy, w, d) or None."""
        cols = max(1, int(round(w / BUILDING_CELL_M)))
        rows = max(1, int(round(d / BUILDING_CELL_M)))
        cw, cd = w / cols, d / rows
        yr = math.radians(yaw)
        ux, uy = math.cos(yr), math.sin(yr)
        vx, vy = -uy, ux
        free = []
        any_blocked = False
        for r in range(rows):
            row = []
            v = -d * 0.5 + (r + 0.5) * cd
            for c in range(cols):
                u = -w * 0.5 + (c + 0.5) * cw
                x, y = cx + u * ux + v * vx, cy + u * uy + v * vy
                # half-diagonal of a cell so a free cell is fully clear
                ok = not grid.blocked(x, y, BUILDING_CLEARANCE_M + 0.5 * math.hypot(cw, cd)) and abs(x) < half - 2 and abs(y) < half - 2
                any_blocked |= not ok
                row.append(ok)
            free.append(row)
        if not any_blocked:
            return cx, cy, w, d, False
        area, r0, r1, c0, c1 = max_rectangle(free)
        if area == 0:
            return None
        nw, nd = (c1 - c0 + 1) * cw, (r1 - r0 + 1) * cd
        u = -w * 0.5 + (c0 + c1 + 1) * 0.5 * cw
        v = -d * 0.5 + (r0 + r1 + 1) * 0.5 * cd
        return cx + u * ux + v * vx, cy + u * uy + v * vy, nw, nd, True

    def try_add(cx, cy, w, d, yaw, height, name, source, ident, allow_shrink):
        result = fit(cx, cy, w, d, yaw)
        if result is None:
            return "dropped"
        ncx, ncy, nw, nd, shrunk = result
        if shrunk and not allow_shrink:
            return "dropped"
        if nw < MIN_SIDE_M or nd < MIN_SIDE_M or nw * nd < MIN_AREA_M2:
            return "dropped"
        poly = rect_corners(ncx, ncy, nw, nd, yaw)
        if placed.hits(poly, BUILDING_GAP_M):
            return "dropped"
        placed.add(poly)
        buildings.append({
            "id": str(ident), "name": name, "source": source,
            "center_m": [round(ncx, 3), round(ncy, 3)],
            "size_m": [round(nw, 3), round(nd, 3), round(height, 3)],
            "yaw_deg": round(yaw, 3),
            "palette": zlib.crc32(str(ident).encode()) % PALETTE,
        })
        return "shrunk" if shrunk else "kept"

    # OSM footprints first (largest first so landmarks win)
    osm = sorted([b for b in city["buildings"] if b["source"] == "osm"], key=lambda b: -b["size_m"][0] * b["size_m"][1])
    for b in osm:
        stats["osm_in"] += 1
        w, d, h = b["size_m"]
        outcome = try_add(b["center_m"][0], b["center_m"][1], w, d, b["yaw_deg"], h, b["name"], "osm", b["id"], True)
        stats["osm_" + ("dropped" if outcome == "dropped" else outcome)] += 1
        if outcome == "shrunk":
            stats["osm_kept"] += 1

    # Dense street-front infill (old-city fabric), then a second row behind it
    heights = (6.0, 7.5, 9.0, 9.0, 10.5, 12.0, 12.0, 13.5, 15.0, 18.0)
    for row in (0, 1):
        for ri, road in enumerate(roads):
            if road["class"] == "service":
                continue
            hw = road["width_m"] * 0.5
            pts = road["points_m"]
            for a, b in zip(pts, pts[1:]):
                length = math.dist(a, b)
                if length < 10.0:
                    continue
                ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
                nx, ny = -uy, ux
                yaw = math.degrees(math.atan2(uy, ux))
                for side in (-1.0, 1.0):
                    s = rng.uniform(2.0, 5.0)
                    front_offset = hw + BUILDING_CLEARANCE_M + 0.6
                    while s < length - 4.0 and len(buildings) < MAX_BUILDINGS:
                        frontage = rng.uniform(7.0, 13.0)
                        depth = rng.uniform(9.0, 15.0)
                        centre_s = min(s + frontage * 0.5, length - frontage * 0.5)
                        offset = front_offset + depth * 0.5 + rng.uniform(0.0, 0.6)
                        if row == 1:
                            offset += 16.0 + rng.uniform(0.0, 2.0)
                        cx = a[0] + ux * centre_s + nx * offset * side
                        cy = a[1] + uy * centre_s + ny * offset * side
                        stats["infill_candidates"] += 1
                        try_add(cx, cy, frontage, depth, yaw, rng.choice(heights), "Blockout Building",
                                "procedural", "infill_%d" % stats["infill_candidates"], True)
                        s += frontage + rng.uniform(0.9, 2.5)

    # ---- sanity checks against the RL route
    route = json.loads(ROUTE_PATH.read_text(encoding="utf-8"))
    route_pts = [(p["x"] / 100.0, p["y"] / 100.0) for p in route["points"]]
    building_on_route = 0
    for b in buildings:
        poly = rect_corners(b["center_m"][0], b["center_m"][1], b["size_m"][0], b["size_m"][1], b["yaw_deg"])
        cx, cy = b["center_m"]
        rad = math.hypot(b["size_m"][0], b["size_m"][1]) * 0.5 + 3.5
        for x, y in route_pts[::2]:
            if abs(x - cx) < rad and abs(y - cy) < rad:
                # 2.5 m lane half-width + 1 m vehicle margin around the route
                car = rect_corners(x, y, 3.5, 3.5, 0.0)
                if rects_overlap(poly, car, 0.0):
                    building_on_route += 1
                    break
    # independent capsule check of every final footprint
    road_overlaps = 0
    for b in buildings:
        for x, y in rect_corners(b["center_m"][0], b["center_m"][1], b["size_m"][0], b["size_m"][1], b["yaw_deg"]) + [tuple(b["center_m"])]:
            if grid.blocked(x, y, 0.0):
                road_overlaps += 1
                break
    building_pairs = 0
    check = RectGrid()
    for b in buildings:
        poly = rect_corners(b["center_m"][0], b["center_m"][1], b["size_m"][0], b["size_m"][1], b["yaw_deg"])
        if check.hits(poly, 0.0):
            building_pairs += 1
        check.add(poly)

    # ---- building meshes (one per tile per colour variant)
    for b in buildings:
        w, d, h = b["size_m"]
        poly = [(x * 100, y * 100) for x, y in rect_corners(b["center_m"][0], b["center_m"][1], w, d, b["yaw_deg"])]
        m = tile_mesh("Buildings%d" % b["palette"], b["center_m"][0], b["center_m"][1])
        top = GROUND_TOP_CM + h * 100.0
        m.quad_up(poly, top)
        area = sum(poly[i][0] * poly[(i + 1) % 4][1] - poly[(i + 1) % 4][0] * poly[i][1] for i in range(4))
        ring = poly if area > 0 else poly[::-1]
        for k in range(4):
            # CCW ring: outward normal of edge a->b is (dy, -dx)
            m.wall(ring[k], ring[(k + 1) % 4], GROUND_TOP_CM - 5.0, top)

    # ---- write meshes
    MESH_DIR.mkdir(parents=True, exist_ok=True)
    meshes = []
    for key in sorted(tiles):
        kind, i, j = key
        mesh = tiles[key]
        name = "%s_%d%d" % (kind, i, j)
        path = MESH_DIR / (name + ".obj")
        mesh.write_obj(path, name)
        lo, hi = mesh.bounds()
        meshes.append({
            "kind": kind, "tile": [i, j], "file": "SourceArt/Belagavi/" + name + ".obj",
            "asset_name": "SM_Belagavi_" + name,
            "bounds_min_cm": [round(c, 1) for c in lo], "bounds_max_cm": [round(c, 1) for c in hi],
            "vertices": len(mesh.v), "triangles": len(mesh.f),
        })

    manifest = {
        "name": "Belagavi street pass",
        "source": city["source"],
        "ground_top_cm": GROUND_TOP_CM, "road_top_cm": ROAD_TOP_CM, "marking_top_cm": MARKING_TOP_CM,
        "half_extent_m": half,
        "palette": PALETTE,
        "meshes": meshes,
        "buildings": buildings,
        "route_spawn": route["spawn"],
        "route_check_points_cm": [[p["x"], p["y"]] for p in route["points"][::10]],
        "stats": {
            "roads": len(roads), "road_discs": disc_count,
            "centre_marking_m": round(centre_m, 1), "edge_marking_m": round(edge_m, 1),
            "buildings": len(buildings),
            "buildings_osm": sum(b["source"] == "osm" for b in buildings),
            "buildings_infill": sum(b["source"] == "procedural" for b in buildings),
            **stats,
            "check_buildings_touching_roads": road_overlaps,
            "check_building_pairs_overlapping": building_pairs,
            "check_buildings_on_route": building_on_route,
            "street_triangles": sum(m["triangles"] for m in meshes if m["kind"] == "Streets"),
            "marking_triangles": sum(m["triangles"] for m in meshes if m["kind"] == "Markings"),
            "building_triangles": sum(m["triangles"] for m in meshes if m["kind"].startswith("Buildings")),
        },
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps(manifest["stats"], indent=1))

    # ---- preview
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("Pillow not installed; preview skipped")
        return
    size = 2400
    scale = size / (2 * half)
    img = Image.new("RGB", (size, size), (66, 58, 44))
    draw = ImageDraw.Draw(img)

    def px(x, y):
        return ((x + half) * scale, (half - y) * scale)

    for road in roads:
        hw = road["width_m"] * 0.5
        for a, b in zip(road["points_m"], road["points_m"][1:]):
            draw.line([px(*a), px(*b)], fill=(48, 50, 53), width=max(1, int(round(road["width_m"] * scale))))
        for p in road["points_m"]:
            x, y = px(*p)
            r = hw * scale
            draw.ellipse([x - r, y - r, x + r, y + r], fill=(48, 50, 53))
    for key, mesh in tiles.items():
        if key[0] != "Markings":
            continue
        for a, b, c, n in mesh.f[::2]:
            pa, pb, pc = mesh.v[a], mesh.v[b], mesh.v[c]
            draw.polygon([px(pa[0] / 100, pa[1] / 100), px(pb[0] / 100, pb[1] / 100), px(pc[0] / 100, pc[1] / 100)], fill=(235, 235, 225))
    colours = [(214, 196, 160), (196, 150, 108), (170, 186, 196), (222, 214, 200), (190, 170, 140)]
    for b in buildings:
        poly = rect_corners(b["center_m"][0], b["center_m"][1], b["size_m"][0], b["size_m"][1], b["yaw_deg"])
        draw.polygon([px(*p) for p in poly], fill=colours[b["palette"]], outline=(90, 80, 60))
    draw.line([px(*p) for p in route_pts] + [px(*route_pts[0])], fill=(45, 220, 120), width=3)
    sx, sy = px(route["spawn"]["location_cm"][0] / 100, route["spawn"]["location_cm"][1] / 100)
    draw.ellipse([sx - 9, sy - 9, sx + 9, sy + 9], fill=(70, 200, 255))
    img.save(PREVIEW_PATH)
    print("Preview:", PREVIEW_PATH)


if __name__ == "__main__":
    main()
