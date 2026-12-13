"""
Smooth the RL city loop so corners are drivable (the raw lane polyline had ~1 m radius kinks at junctions).

Reads RL/circuit_track_points.json, applies closed-loop Gaussian smoothing with a sigma chosen as large
as possible while every sample stays >= MIN_EDGE_CLEARANCE_M inside the road surface (checked against
the road capsules in belagavi_city.json), then resamples at ~1 m and recomputes tangent/yaw/curvature.
The original file is kept as RL/circuit_track_points_raw.json.
"""

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Content/Python"))
from build_belagavi_streets import SegmentGrid, seg_dist  # noqa: E402

ROUTE = ROOT / "RL/circuit_track_points.json"
RAW = ROOT / "RL/circuit_track_points_raw.json"
CITY = ROOT / "Content/Python/belagavi_city.json"
MIN_EDGE_CLEARANCE_M = 1.3      # car half-width ~0.95 m + margin
SPACING_M = 1.0
START_SHIFT_M = 40.0


def resample_closed(points, spacing):
    n = len(points)
    seg = [math.dist(points[i], points[(i + 1) % n]) for i in range(n)]
    total = sum(seg)
    count = int(round(total / spacing))
    step = total / count
    out, i, acc = [], 0, 0.0
    for k in range(count):
        target = k * step
        while acc + seg[i] < target:
            acc += seg[i]
            i = (i + 1) % n
        t = (target - acc) / seg[i] if seg[i] > 1e-9 else 0.0
        a, b = points[i], points[(i + 1) % n]
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out, step


def gaussian_smooth(points, sigma):
    n = len(points)
    if sigma <= 0:
        return list(points)
    half = int(math.ceil(3 * sigma))
    weights = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-half, half + 1)]
    wsum = sum(weights)
    out = []
    for i in range(n):
        x = sum(w * points[(i + k) % n][0] for w, k in zip(weights, range(-half, half + 1))) / wsum
        y = sum(w * points[(i + k) % n][1] for w, k in zip(weights, range(-half, half + 1))) / wsum
        out.append((x, y))
    return out


def clearance(grid, x, y):
    best = -1e9
    for idx in grid.near(x, y):
        ax, ay, bx, by, radius, _ = grid.items[idx]
        best = max(best, radius - seg_dist(x, y, ax, ay, bx, by))
    return best


def geometry(points, spacing):
    n = len(points)
    rows = []
    for i in range(n):
        p0, p1, p2 = points[i - 1], points[i], points[(i + 1) % n]
        tx, ty = p2[0] - p0[0], p2[1] - p0[1]
        l = math.hypot(tx, ty)
        tx, ty = tx / l, ty / l
        a = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        b = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
        dtheta = (b - a + math.pi) % (2 * math.pi) - math.pi
        curv_per_m = dtheta / spacing
        rows.append({
            "dist": round(i * spacing * 100.0, 3),
            "x": round(p1[0] * 100.0, 3), "y": round(p1[1] * 100.0, 3), "z": 102.0,
            "tx": round(tx, 6), "ty": round(ty, 6),
            "yaw": round(math.degrees(math.atan2(ty, tx)), 4),
            "curvature": curv_per_m / 100.0,   # 1/cm, as before
        })
    # light smoothing of curvature so the observation is not noisy
    raw = [r["curvature"] for r in rows]
    for i in range(n):
        rows[i]["curvature"] = round(sum(raw[(i + k) % n] for k in range(-2, 3)) / 5.0, 8)
    return rows


def main():
    source = RAW if RAW.exists() else ROUTE
    data = json.loads(source.read_text(encoding="utf-8"))
    if not RAW.exists():
        RAW.write_text(json.dumps(data), encoding="utf-8")
    pts = [(p["x"] / 100.0, p["y"] / 100.0) for p in data["points"]]
    pts, _ = resample_closed(pts, 0.5)

    city = json.loads(CITY.read_text(encoding="utf-8"))
    grid = SegmentGrid()
    for ri, road in enumerate(city["roads"]):
        for a, b in zip(road["points_m"], road["points_m"][1:]):
            grid.add(a, b, road["width_m"] * 0.5, ri)

    best = None
    for sigma_m in (10.0, 9.0, 8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0):
        sm = gaussian_smooth(pts, sigma_m / 0.5)
        sm, spacing = resample_closed(sm, SPACING_M)
        worst = min(clearance(grid, x, y) for x, y in sm)
        rows = geometry(sm, spacing)
        min_radius = 1.0 / max(abs(r["curvature"]) * 100.0 for r in rows)
        print(f"sigma {sigma_m:4.1f} m: min edge clearance {worst:5.2f} m, min radius {min_radius:5.1f} m")
        if worst >= MIN_EDGE_CLEARANCE_M:
            best = (sigma_m, sm, spacing, rows, worst, min_radius)
            break
    if best is None:
        raise SystemExit("No smoothing level keeps the route on the road")
    sigma_m, sm, spacing, rows, worst, min_radius = best
    # Start the loop on a straight (the raw start sat on the Khade Bazar / Kaktives corner).
    shift = int(round(START_SHIFT_M / spacing))
    sm = sm[shift:] + sm[:shift]
    rows = geometry(sm, spacing)

    data["points"] = rows
    data["total_length"] = round(len(rows) * spacing * 100.0, 3)
    data["point_spacing_cm"] = spacing * 100.0
    data["spawn"] = {"location_cm": [rows[0]["x"], rows[0]["y"], 160.0], "yaw_deg": rows[0]["yaw"]}
    data["smoothing"] = {"sigma_m": sigma_m, "min_edge_clearance_m": round(worst, 3), "min_radius_m": round(min_radius, 2),
                         "source": "circuit_track_points_raw.json"}
    ROUTE.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(json.dumps({k: data[k] for k in ("total_length", "spawn", "smoothing")}, indent=1))


if __name__ == "__main__":
    main()
