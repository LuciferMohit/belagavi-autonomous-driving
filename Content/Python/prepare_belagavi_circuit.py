import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

from prepare_belagavi_city import project

ROOT = Path(__file__).resolve().parents[2]
CITY_PATH = ROOT / "Content/Python/belagavi_city.json"
OSM_PATH = ROOT / "Content/Python/belagavi_osm.json"
OUTPUT_PATH = ROOT / "RL/circuit_track_points.json"
PREVIEW_PATH = ROOT / "Content/Python/belagavi_circuit_preview.png"
VEHICLE_EDGE_MARGIN_M = 1.0


def unit(x, y):
    length = math.hypot(x, y)
    if length < 1e-9:
        raise ValueError("Cannot normalize a zero-length vector")
    return x / length, y / length


def angle_delta(a, b):
    return (a - b + 180.0) % 360.0 - 180.0


def closest_distance_to_roads(point, roads):
    best = None
    px, py = point
    for road in roads:
        for a, b in zip(road["points_m"], road["points_m"][1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            length_sq = dx * dx + dy * dy
            if length_sq < 1e-9:
                continue
            t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / length_sq))
            distance = math.hypot(px - a[0] - t * dx, py - a[1] - t * dy)
            clearance = road["width_m"] * 0.5 - distance
            if best is None or clearance > best[0]:
                best = clearance, road["name"]
    return best


def build_centerline(elements, nodes):
    ways = {element["id"]: element for element in elements if element["type"] == "way"}

    def shared(first, second):
        common = set(ways[first]["nodes"]) & set(ways[second]["nodes"])
        if len(common) != 1:
            raise ValueError(f"Expected one shared node between {first} and {second}")
        return common.pop()

    def section(way_id, start, end):
        way_nodes = ways[way_id]["nodes"]
        first = way_nodes.index(start)
        last = way_nodes.index(end)
        ordered = way_nodes[first:last + 1] if first < last else list(reversed(way_nodes[last:first + 1]))
        return [nodes[node] for node in ordered]

    khade_kaktives = shared(154099303, 321455344)
    khade_ramdev = shared(154099303, 202979918)
    ramdev_connector = shared(202979918, 202979919)
    connector_maruti = shared(202979919, 200694159)
    maruti_kaktives = shared(200694159, 321455344)
    sections = [
        section(154099303, khade_kaktives, khade_ramdev),
        section(202979918, khade_ramdev, ramdev_connector),
        section(202979919, ramdev_connector, connector_maruti),
        section(200694159, connector_maruti, maruti_kaktives),
        section(321455344, maruti_kaktives, khade_kaktives),
    ]
    centerline = []
    for part in sections:
        centerline.extend(part if not centerline else part[1:])
    if math.dist(centerline[0], centerline[-1]) > 0.01:
        raise ValueError("The route is not closed")
    return centerline[:-1]


def offset_to_left_lane(centerline, ways):
    result = []
    count = len(centerline)
    for index, point in enumerate(centerline):
        previous = centerline[(index - 1) % count]
        following = centerline[(index + 1) % count]
        incoming = unit(point[0] - previous[0], point[1] - previous[1])
        outgoing = unit(following[0] - point[0], following[1] - point[1])
        tx, ty = unit(incoming[0] + outgoing[0], incoming[1] + outgoing[1])
        incoming_yaw = math.degrees(math.atan2(incoming[1], incoming[0]))
        outgoing_yaw = math.degrees(math.atan2(outgoing[1], outgoing[0]))
        turn = abs(angle_delta(outgoing_yaw, incoming_yaw))
        offset = min(2.5, 2.5 * max(0.0, 1.0 - turn / 45.0))
        result.append((point[0] - ty * offset, point[1] + tx * offset))
    return result


def resample_closed(points):
    length = sum(math.dist(a, b) for a, b in zip(points, points[1:] + points[:1]))
    count = math.ceil(length)
    spacing = length / count
    result = []
    edge_index = 0
    edge_start = points[0]
    edge_end = points[1]
    edge_length = math.dist(edge_start, edge_end)
    edge_start_distance = 0.0
    for index in range(count):
        target = index * spacing
        while target > edge_start_distance + edge_length and edge_index < len(points) - 1:
            edge_start_distance += edge_length
            edge_index += 1
            edge_start = points[edge_index]
            edge_end = points[(edge_index + 1) % len(points)]
            edge_length = math.dist(edge_start, edge_end)
        fraction = 0.0 if edge_length < 1e-9 else (target - edge_start_distance) / edge_length
        result.append((
            edge_start[0] + (edge_end[0] - edge_start[0]) * fraction,
            edge_start[1] + (edge_end[1] - edge_start[1]) * fraction,
        ))
    return result, spacing


def make_track(points, spacing, start_index, road_z_cm):
    count = len(points)
    points = points[start_index:] + points[:start_index]
    samples = []
    for index, (x, y) in enumerate(points):
        previous = points[(index - 1) % count]
        following = points[(index + 1) % count]
        tx, ty = unit(following[0] - previous[0], following[1] - previous[1])
        before = points[(index - 1) % count]
        after = points[(index + 1) % count]
        before_yaw = math.atan2(y - before[1], x - before[0])
        after_yaw = math.atan2(after[1] - y, after[0] - x)
        curvature = angle_delta(math.degrees(after_yaw), math.degrees(before_yaw))
        curvature = math.radians(curvature) / (2.0 * spacing * 100.0)
        samples.append({
            "dist": index * spacing * 100.0,
            "x": x * 100.0,
            "y": y * 100.0,
            "z": road_z_cm,
            "tx": tx,
            "ty": ty,
            "yaw": math.degrees(math.atan2(ty, tx)),
            "curvature": curvature,
        })
    return samples, count * spacing * 100.0


def main():
    city = json.loads(CITY_PATH.read_text(encoding="utf-8"))
    data = json.loads(OSM_PATH.read_text(encoding="utf-8"))
    nodes = {
        element["id"]: project(element["lat"], element["lon"])
        for element in data["elements"]
        if element["type"] == "node"
    }
    ways = {element["id"]: element for element in data["elements"] if element["type"] == "way"}
    centerline = build_centerline(data["elements"], nodes)
    lane_points = offset_to_left_lane(centerline, ways)
    samples, spacing = resample_closed(lane_points)
    spawn = city["spawn"]["location_cm"]
    def start_key(index):
        previous = samples[(index - 1) % len(samples)]
        following = samples[(index + 1) % len(samples)]
        yaw = math.degrees(math.atan2(following[1] - previous[1], following[0] - previous[0]))
        wrong_direction = abs(angle_delta(yaw, city["spawn"]["yaw_deg"])) > 30.0
        in_junction = samples[index][0] > centerline[0][0] - 5.0
        distance = math.dist(samples[index], (spawn[0] / 100.0, spawn[1] / 100.0))
        return wrong_direction or in_junction, distance

    start = min(range(len(samples)), key=start_key)
    track_points, total_length = make_track(samples, spacing, start, city["road_top_m"] * 100.0)
    clearances = [closest_distance_to_roads(point, city["roads"]) for point in track_points_as_meters(track_points)]
    minimum_clearance = min(clearance for clearance, _ in clearances)
    if minimum_clearance < VEHICLE_EDGE_MARGIN_M:
        failures = [(index, clearance, road) for index, (clearance, road) in enumerate(clearances) if clearance < VEHICLE_EDGE_MARGIN_M]
        raise ValueError(f"Route lacks vehicle clearance: {failures[:10]}")

    first = track_points[0]
    track = {
        "name": "Belagavi Central City Training Loop",
        "direction": "left-hand traffic",
        "road_names": ["Khade Bazar", "Ramdev Galli", "Maruti Galli", "Kaktives Road"],
        "source": city["source"],
        "total_length": total_length,
        "point_spacing_cm": spacing * 100.0,
        "road_half_width": 250.0,
        "spawn": {
            "location_cm": [first["x"], first["y"], 160.0],
            "yaw_deg": first["yaw"],
        },
        "points": track_points,
    }
    OUTPUT_PATH.write_text(json.dumps(track, indent=2), encoding="utf-8")

    extent = city["half_extent_m"]
    image_size = 1400
    scale = image_size / (extent * 2.0)

    def pixel(point):
        return ((point[0] + extent) * scale, (extent - point[1]) * scale)

    image = Image.open(ROOT / "Content/Python/belagavi_city_preview.png").convert("RGB")
    draw = ImageDraw.Draw(image)
    route_pixels = [pixel(point) for point in track_points_as_meters(track_points)]
    draw.line(route_pixels + [route_pixels[0]], fill=(45, 220, 120), width=4, joint="curve")
    sx, sy = route_pixels[0]
    draw.ellipse((sx - 8, sy - 8, sx + 8, sy + 8), fill=(55, 170, 255))
    draw.text((12, 12), f"RL city loop: {total_length / 100.0:.0f} m | Left-hand traffic", fill=(240, 245, 250))
    draw.text((12, 32), "Khade Bazar - Ramdev Galli - Maruti Galli - Kaktives Road", fill=(240, 245, 250))
    image.save(PREVIEW_PATH)
    print(json.dumps({
        "length_m": total_length / 100.0,
        "points": len(track_points),
        "spacing_m": spacing,
        "minimum_edge_clearance_m": minimum_clearance,
        "spawn": track["spawn"],
        "output": str(OUTPUT_PATH),
        "preview": str(PREVIEW_PATH),
    }, indent=2))


def track_points_as_meters(points):
    return [(point["x"] / 100.0, point["y"] / 100.0) for point in points]


if __name__ == "__main__":
    main()
