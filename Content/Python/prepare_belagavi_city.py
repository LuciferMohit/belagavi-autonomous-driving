import json
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
SOURCE_PATH = ROOT / "Content/Python/belagavi_osm.json"
OUTPUT_PATH = ROOT / "Content/Python/belagavi_city.json"
PREVIEW_PATH = ROOT / "Content/Python/belagavi_city_preview.png"
CENTER_LAT = 15.860761
CENTER_LON = 74.514969
HALF_EXTENT_M = 600.0
ROAD_WIDTHS = {
    "trunk": 16.0,
    "primary": 14.0,
    "secondary": 11.0,
    "tertiary": 9.0,
    "residential": 6.5,
    "unclassified": 6.0,
    "service": 4.0,
}


def project(lat, lon):
    x = (lon - CENTER_LON) * 111320.0 * math.cos(math.radians(CENTER_LAT))
    y = (lat - CENTER_LAT) * 110574.0
    return x, y


def rdp(points, tolerance):
    if len(points) <= 2:
        return points
    ax, ay = points[0]
    bx, by = points[-1]
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    max_distance = -1.0
    split_index = 0
    for index, (px, py) in enumerate(points[1:-1], 1):
        if length_sq > 1e-9:
            t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
            qx, qy = ax + t * dx, ay + t * dy
        else:
            qx, qy = ax, ay
        distance = math.hypot(px - qx, py - qy)
        if distance > max_distance:
            max_distance = distance
            split_index = index
    if max_distance <= tolerance:
        return [points[0], points[-1]]
    left = rdp(points[:split_index + 1], tolerance)
    right = rdp(points[split_index:], tolerance)
    return left[:-1] + right


def clip_segment(a, b):
    x0, y0 = a
    x1, y1 = b
    dx, dy = x1 - x0, y1 - y0
    p = (-dx, dx, -dy, dy)
    q = (x0 + HALF_EXTENT_M, HALF_EXTENT_M - x0, y0 + HALF_EXTENT_M, HALF_EXTENT_M - y0)
    lower, upper = 0.0, 1.0
    for pi, qi in zip(p, q):
        if abs(pi) < 1e-9:
            if qi < 0.0:
                return None
            continue
        ratio = qi / pi
        if pi < 0.0:
            lower = max(lower, ratio)
        else:
            upper = min(upper, ratio)
        if lower > upper:
            return None
    return (x0 + lower * dx, y0 + lower * dy), (x0 + upper * dx, y0 + upper * dy)


def clip_polyline(points):
    parts = []
    current = []
    for a, b in zip(points, points[1:]):
        clipped = clip_segment(a, b)
        if clipped is None:
            if len(current) >= 2:
                parts.append(current)
            current = []
            continue
        ca, cb = clipped
        if not current:
            current = [ca, cb]
        elif math.dist(current[-1], ca) < 0.01:
            if math.dist(current[-1], cb) > 0.01:
                current.append(cb)
        else:
            if len(current) >= 2:
                parts.append(current)
            current = [ca, cb]
    if len(current) >= 2:
        parts.append(current)
    return parts


def convex_hull(points):
    points = sorted(set(points))
    if len(points) <= 1:
        return points

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for point in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper = []
    for point in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


def minimum_rectangle(points):
    hull = convex_hull(points)
    if len(hull) < 3:
        return None
    best = None
    for a, b in zip(hull, hull[1:] + hull[:1]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 1e-6:
            continue
        ux, uy = dx / length, dy / length
        vx, vy = -uy, ux
        projections = [(p[0] * ux + p[1] * uy, p[0] * vx + p[1] * vy) for p in hull]
        us = [p[0] for p in projections]
        vs = [p[1] for p in projections]
        min_u, max_u = min(us), max(us)
        min_v, max_v = min(vs), max(vs)
        width, depth = max_u - min_u, max_v - min_v
        area = width * depth
        if best is None or area < best[0]:
            center_u, center_v = (min_u + max_u) * 0.5, (min_v + max_v) * 0.5
            center = (center_u * ux + center_v * vx, center_u * uy + center_v * vy)
            best = area, center, width, depth, math.degrees(math.atan2(uy, ux))
    if best is None or best[2] < 3.0 or best[3] < 3.0 or best[0] < 20.0:
        return None
    return best[1], best[2], best[3], best[4]


def rectangle(center, width, depth, yaw_deg):
    yaw = math.radians(yaw_deg)
    ux, uy = math.cos(yaw), math.sin(yaw)
    vx, vy = -uy, ux
    cx, cy = center
    return [
        (cx + sx * width * 0.5 * ux + sy * depth * 0.5 * vx,
         cy + sx * width * 0.5 * uy + sy * depth * 0.5 * vy)
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]


def overlaps(a, b, margin=0.0):
    for poly in (a, b):
        for p, q in zip(poly, poly[1:] + poly[:1]):
            dx, dy = q[0] - p[0], q[1] - p[1]
            length = math.hypot(dx, dy)
            if length < 1e-9:
                continue
            nx, ny = -dy / length, dx / length
            a_proj = [x * nx + y * ny for x, y in a]
            b_proj = [x * nx + y * ny for x, y in b]
            if max(a_proj) + margin <= min(b_proj) or max(b_proj) + margin <= min(a_proj):
                return False
    return True


def inside_bounds(poly):
    return all(abs(x) < HALF_EXTENT_M - 2.0 and abs(y) < HALF_EXTENT_M - 2.0 for x, y in poly)


def main():
    data = json.loads(SOURCE_PATH.read_text(encoding="utf-8"))
    nodes = {
        element["id"]: project(element["lat"], element["lon"])
        for element in data["elements"]
        if element["type"] == "node"
    }
    roads = []
    road_rectangles = []
    for element in data["elements"]:
        if element["type"] != "way":
            continue
        tags = element.get("tags", {})
        road_class = tags.get("highway")
        if road_class not in ROAD_WIDTHS:
            continue
        points = [nodes[node] for node in element["nodes"] if node in nodes]
        for part_index, part in enumerate(clip_polyline(points)):
            simplified = rdp(part, 1.5)
            if len(simplified) < 2 or sum(math.dist(a, b) for a, b in zip(simplified, simplified[1:])) < 5.0:
                continue
            width = ROAD_WIDTHS[road_class]
            roads.append({
                "id": f"{element['id']}_{part_index}",
                "name": tags.get("name", road_class.replace("_", " ").title()),
                "class": road_class,
                "width_m": width,
                "lanes": 2 if road_class in ("trunk", "primary", "secondary", "tertiary") else 1,
                "one_way": tags.get("oneway", "no"),
                "points_m": [[round(x, 3), round(y, 3)] for x, y in simplified],
            })
            for a, b in zip(simplified, simplified[1:]):
                length = math.dist(a, b)
                if length < 0.1:
                    continue
                yaw = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
                center = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
                road_rectangles.append(rectangle(center, length, width, yaw))

    buildings = []
    building_rectangles = []

    def add_building(center, width, depth, yaw, height, name, source, identifier):
        poly = rectangle(center, width, depth, yaw)
        buildings.append({
            "id": str(identifier),
            "name": name,
            "source": source,
            "center_m": [round(center[0], 3), round(center[1], 3)],
            "size_m": [round(width, 3), round(depth, 3), round(height, 3)],
            "yaw_deg": round(yaw, 3),
        })
        building_rectangles.append(poly)

    for element in data["elements"]:
        if element["type"] != "way" or "building" not in element.get("tags", {}):
            continue
        points = [nodes[node] for node in element["nodes"] if node in nodes]
        if len(points) > 1 and math.dist(points[0], points[-1]) < 0.01:
            points = points[:-1]
        result = minimum_rectangle(points)
        if result is None:
            continue
        center, width, depth, yaw = result
        if not inside_bounds(rectangle(center, width, depth, yaw)):
            continue
        tags = element["tags"]
        name = tags.get("name", "OSM Building")
        rng = random.Random(element["id"])
        height = rng.choice((6.0, 9.0, 9.0, 12.0, 12.0, 15.0, 18.0))
        lower_name = name.lower()
        if "mall" in lower_name:
            height = 24.0
        elif "college" in lower_name:
            height = 12.0
        elif "depot" in lower_name:
            height = 8.0
        add_building(center, width, depth, yaw, height, name, "osm", element["id"])

    rng = random.Random(748)
    candidate_count = 0
    for road in roads:
        if road["class"] == "service":
            continue
        points = road["points_m"]
        for a, b in zip(points, points[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dx, dy)
            if length < 8.0:
                continue
            ux, uy = dx / length, dy / length
            nx, ny = -uy, ux
            yaw = math.degrees(math.atan2(uy, ux))
            for distance in (length * 0.33, length * 0.67):
                for side in (-1.0, 1.0):
                    if len(buildings) >= 650:
                        break
                    width = rng.uniform(8.0, 14.0)
                    depth = rng.uniform(8.0, 14.0)
                    offset = road["width_m"] * 0.5 + depth * 0.5 + 1.5
                    center = (
                        a[0] + ux * distance + nx * offset * side,
                        a[1] + uy * distance + ny * offset * side,
                    )
                    poly = rectangle(center, width, depth, yaw)
                    candidate_count += 1
                    if not inside_bounds(poly):
                        continue
                    if any(overlaps(poly, road_poly, 0.8) for road_poly in road_rectangles):
                        continue
                    if any(overlaps(poly, building_poly, 1.2) for building_poly in building_rectangles):
                        continue
                    height = rng.choice((6.0, 9.0, 9.0, 12.0, 12.0, 15.0, 18.0, 21.0))
                    add_building(center, width, depth, yaw, height, "Blockout Building", "procedural", f"infill_{candidate_count}")
                if len(buildings) >= 650:
                    break
            if len(buildings) >= 650:
                break
        if len(buildings) >= 650:
            break

    spawn = None
    spawn_candidates = []
    for road in roads:
        if road["name"] != "Khade Bazar":
            continue
        for a, b in zip(road["points_m"], road["points_m"][1:]):
            length = math.dist(a, b)
            spawn_candidates.append((length, road, a, b))
    if not spawn_candidates:
        raise RuntimeError("Khade Bazar was not found for the Player Start")
    _, spawn_road, a, b = max(spawn_candidates, key=lambda item: item[0])
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    lane_offset = spawn_road["width_m"] * 0.25
    spawn_x = (a[0] + b[0]) * 0.5 - uy * lane_offset
    spawn_y = (a[1] + b[1]) * 0.5 + ux * lane_offset
    spawn = {
        "road": "Khade Bazar",
        "location_cm": [round(spawn_x * 100.0, 2), round(spawn_y * 100.0, 2), 160.0],
        "yaw_deg": round(math.degrees(math.atan2(uy, ux)), 3),
    }

    city = {
        "name": "Belagavi Khade Bazaar Blockout",
        "source": {
            "attribution": "OpenStreetMap contributors",
            "license": "ODbL 1.0",
            "copyright": "https://www.openstreetmap.org/copyright",
            "center": [CENTER_LAT, CENTER_LON],
        },
        "coordinate_system": "UE centimeters; X east, Y north, Z up",
        "half_extent_m": HALF_EXTENT_M,
        "ground_top_m": 0.90,
        "road_top_m": 1.02,
        "roads": roads,
        "buildings": buildings,
        "spawn": spawn,
    }
    OUTPUT_PATH.write_text(json.dumps(city, indent=2), encoding="utf-8")

    image_size = 1400
    scale = image_size / (HALF_EXTENT_M * 2.0)
    image = Image.new("RGB", (image_size, image_size), (32, 35, 38))
    draw = ImageDraw.Draw(image)

    def pixel(point):
        return ((point[0] + HALF_EXTENT_M) * scale, (HALF_EXTENT_M - point[1]) * scale)

    for road in roads:
        color = (70, 73, 76) if road["class"] in ("residential", "service", "unclassified") else (91, 94, 97)
        for a, b in zip(road["points_m"], road["points_m"][1:]):
            draw.line((pixel(a), pixel(b)), fill=color, width=max(2, round(road["width_m"] * scale)))
    for building in buildings:
        poly = rectangle(building["center_m"], building["size_m"][0], building["size_m"][1], building["yaw_deg"])
        color = (176, 180, 183) if building["source"] == "osm" else (132, 137, 141)
        draw.polygon([pixel(point) for point in poly], fill=color)
    spawn_point = (spawn["location_cm"][0] / 100.0, spawn["location_cm"][1] / 100.0)
    sx, sy = pixel(spawn_point)
    draw.ellipse((sx - 8, sy - 8, sx + 8, sy + 8), fill=(70, 200, 255))
    draw.text((sx + 12, sy - 8), "Player Start - Khade Bazar", fill=(220, 240, 250))
    image.save(PREVIEW_PATH)

    print(f"Roads: {len(roads)}")
    print(f"Buildings: {len(buildings)} ({sum(b['source'] == 'osm' for b in buildings)} OSM, {sum(b['source'] == 'procedural' for b in buildings)} infill)")
    print(f"Spawn: {spawn}")
    print(f"City JSON: {OUTPUT_PATH}")
    print(f"Preview: {PREVIEW_PATH}")


if __name__ == "__main__":
    main()
