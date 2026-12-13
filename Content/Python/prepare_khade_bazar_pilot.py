"""Generate the Khade Bazar pilot from the project's OSM snapshot. Requires Shapely 2.1+."""

import json
import math
from itertools import pairwise
from pathlib import Path

from shapely import constrained_delaunay_triangles
from shapely.affinity import rotate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import substring, unary_union
from shapely.geometry.polygon import orient

from build_belagavi_streets import Mesh
from prepare_belagavi_city import project


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "SourceArt/KhadeBazarPilot"
ROAD_Z = 102.0
CURB_Z = 116.0
MIN_TURN_RADIUS_M = 4.6
# Way, name, carriageway width, through-lane width, roadside footway width.
PROFILE = (
    (154099303, "Khade Bazar", 8.0, 3.5, 1.5),
    (200702486, "Darbar Galli", 6.0, 2.75, 1.0),
    (200701614, "Bhendi Bazar", 5.6, 2.6, 0.9),
    (200702506, "Bhagwan Gali", 4.6, None, 0.75),
)
JUNCTIONS = {
    2106696581: "Bhendi Bazar junction",
    2106705832: "Darbar Galli junction",
    2106705933: "Bhagwan Gali junction",
}
STAGGERED_GROUP = {2106696581: 2106705832, 2106705832: 2106705832}
TERMINAL_LIMITS = {200702486: 112.0, 200701614: 112.0, 200702506: 70.0}


def sample(line, distance):
    return tuple(line.interpolate(distance).coords[0])


def tangent(line, distance):
    a = sample(line, max(0.0, distance - 0.25))
    b = sample(line, min(line.length, distance + 0.25))
    length = math.dist(a, b)
    return (b[0] - a[0]) / length, (b[1] - a[1]) / length


def left_point(line, distance, offset):
    x, y = sample(line, distance)
    dx, dy = tangent(line, distance)
    return x + dy * offset, y - dx * offset


def coords(line, spacing=1.0):
    count = max(1, math.ceil(line.length / spacing))
    return [sample(line, i * line.length / count) for i in range(count + 1)]


def projected(point):
    return [round(p * 100, 2) for p in point]


def polygons(shape):
    if shape.geom_type == "Polygon":
        if not shape.is_empty and shape.area > 1e-6:
            yield orient(shape, sign=1)
    elif hasattr(shape, "geoms"):
        for component in shape.geoms:
            yield from polygons(component)


def append_surface(mesh, shape, top, bottom=None):
    for polygon in polygons(shape):
        triangles = constrained_delaunay_triangles(polygon)
        for triangle in triangles.geoms:
            indices = [mesh.vert(x * 100, y * 100, top) for x, y in list(orient(triangle).exterior.coords)[:3]]
            mesh.tri2(*indices, 0, 0, 1)
        if bottom is not None:
            for ring in (polygon.exterior, *polygon.interiors):
                for a, b in pairwise(ring.coords):
                    mesh.wall(projected(a), projected(b), bottom, top)


def arrow(line, distance):
    x, y = sample(line, distance)
    dx, dy = tangent(line, distance)
    outline = [(1.3, 0), (0.15, -0.44), (0.15, -0.12), (-1.3, -0.12),
               (-1.3, 0.12), (0.15, 0.12), (0.15, 0.44)]
    return Polygon([(x + longitudinal * dx + lateral * dy,
                     y + longitudinal * dy - lateral * dx) for longitudinal, lateral in outline])


def minimum_radius(points):
    radii = []
    for a, b, c in zip(points, points[1:], points[2:]):
        twice_area = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        if twice_area > 1e-8:
            radii.append(math.dist(a, b) * math.dist(b, c) * math.dist(a, c) / (2 * twice_area))
    return min(radii, default=math.inf)


def turn_curve(inbound, outbound, asphalt):
    start, end = inbound.coords[-1], outbound.coords[0]
    chord = math.dist(start, end)
    ux, uy = tangent(inbound, inbound.length)
    vx, vy = tangent(outbound, 0)
    intervals = max(18, math.ceil(chord / 0.32))
    candidates = []
    best_radius = 0.0
    scales = (0.22, 0.29, 0.36, 0.43, 0.50, 0.58, 0.66, 0.74)
    for entry in scales:
        a = start[0] + ux * chord * entry, start[1] + uy * chord * entry
        for exit_scale in scales:
            b = end[0] - vx * chord * exit_scale, end[1] - vy * chord * exit_scale
            points = []
            for index in range(intervals + 1):
                t = index / intervals
                u = 1 - t
                points.append(tuple(u**3 * start[i] + 3 * u*u*t * a[i] + 3 * u*t*t * b[i] + t**3 * end[i]
                                    for i in range(2)))
            radius = minimum_radius(points)
            best_radius = max(best_radius, radius)
            if radius < MIN_TURN_RADIUS_M:
                continue
            curve = LineString(points)
            if curve.is_simple:
                extra = curve.buffer(1.15, cap_style="flat").difference(asphalt).area
                candidates.append((extra + 0.02 * curve.length, curve, radius))
    if not candidates:
        raise ValueError(f"No feasible turn from {start} to {end}; largest radius was {best_radius:.2f} m")
    _, curve, radius = min(candidates, key=lambda candidate: candidate[0])
    return curve, radius


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    data = json.loads((ROOT / "Content/Python/belagavi_osm.json").read_text(encoding="utf-8"))
    ways = {row["id"]: row for row in data["elements"] if row["type"] == "way"}
    nodes = {row["id"]: project(row["lat"], row["lon"]) for row in data["elements"] if row["type"] == "node"}
    origin_x, origin_y = nodes[2106705832]

    def local(point):
        return point[0] - origin_x, origin_y - point[1]

    junction_xy = {key: local(nodes[key]) for key in JUNCTIONS}
    apron = {2106705832: 10.0, 2106705933: 9.0}
    road_shapes, pavement_shapes, sections, markings, streets, width_checks = [], [], [], [], [], []
    for way, name, width, lane_width, footway in PROFILE:
        osm = ways[way]
        assert osm["tags"].get("oneway", "no") == "no", f"Review traffic direction for {name}"
        line = LineString([local(nodes[key]) for key in osm["nodes"]])
        if way == 154099303:
            line = substring(line, line.project(Point(118, -24)), line.project(Point(-162, 26)))
        elif osm["nodes"][0] in JUNCTIONS:
            line = substring(line, 0, TERMINAL_LIMITS[way])
        else:
            line = substring(line, line.length - TERMINAL_LIMITS[way], line.length)
        crossings = sorted((line.project(Point(junction_xy[key])), str(STAGGERED_GROUP.get(key, key)))
                           for key in osm["nodes"] if key in JUNCTIONS)
        breaks = [(0, f"{way}:a"), *crossings, (line.length, f"{way}:b")]
        breaks = [entry for entry in breaks
                  if not (":" in entry[1] and any(abs(entry[0] - cross[0]) < 0.01 for cross in crossings))]
        road_shapes.append(line.buffer(width / 2, cap_style="flat", join_style="round"))
        pavement_shapes.append(line.buffer(width / 2 + footway, cap_style="flat", join_style="round"))
        streets.append({"name": name, "osm_way": way, "length_m": round(line.length, 2),
                        "carriageway_m": width, "lane_width_m": lane_width, "footway_m": footway,
                        "profile": "two lanes" if lane_width else "shared two-way",
                        "centerline_cm": [projected(p) for p in coords(line, 3)]})
        widest_section = max(pairwise(breaks), key=lambda pair: pair[1][0] - pair[0][0])
        station = (widest_section[0][0] + widest_section[1][0]) / 2
        width_checks.append({"street": name,
                             "inside_cm": [projected(left_point(line, station, side * (width / 2 - 0.09)))
                                           for side in (-1, 1)],
                             "outside_cm": [projected(left_point(line, station, side * (width / 2 + 0.22)))
                                            for side in (-1, 1)]})
        for index, ((start, node_a), (end, node_b)) in enumerate(pairwise(breaks)):
            if end - start < 0.01 or node_a == node_b:
                continue
            section = substring(line, start, end)
            key = f"{way}:{index}"
            a_trim = apron.get(int(node_a), 0) if node_a.isdigit() else 0
            b_trim = apron.get(int(node_b), 0) if node_b.isdigit() else 0
            if a_trim + b_trim > section.length - 2:
                scale = (section.length - 2) / (a_trim + b_trim)
                a_trim, b_trim = a_trim * scale, b_trim * scale
            trim = substring(section, a_trim, section.length - b_trim)
            if lane_width:
                spacing = 7.5 if way == 154099303 else 6
                for dash in range(math.floor(trim.length / spacing)):
                    markings.append(substring(trim, dash * spacing + 1, dash * spacing + 4).buffer(
                        0.06, cap_style="flat"))
            for direction, start_node, end_node, oriented in (
                ("forward", node_a, node_b, trim),
                ("reverse", node_b, node_a, LineString(list(trim.coords)[::-1])),
            ):
                offset = lane_width / 2 if lane_width else 0.0
                stations = max(2, math.ceil(oriented.length))
                lane = LineString([left_point(oriented, oriented.length * i / stations, offset)
                                   for i in range(stations + 1)])
                sections.append(({"id": f"{key}:{direction}", "street": name, "section": key,
                                  "from": start_node, "to": end_node, "shared": lane_width is None}, lane))
                if lane_width and lane.length > 24:
                    markings.append(arrow(lane, lane.length - 13 if end_node.isdigit() else lane.length * 0.5))
                if way != 154099303 and lane_width and end_node.isdigit():
                    p = left_point(oriented, oriented.length - 1.0, offset)
                    dx, dy = tangent(oriented, oriented.length)
                    half = lane_width / 2 - 0.14
                    markings.append(LineString([(p[0] + dy * half, p[1] - dx * half),
                                                (p[0] - dy * half, p[1] + dx * half)]).buffer(
                                                    0.12, cap_style="flat"))

    asphalt = unary_union(road_shapes).buffer(1.2).buffer(-1.2)
    turns = []
    for incoming, lane_a in sections:
        for outgoing, lane_b in sections:
            if incoming["to"] != outgoing["from"] or incoming["section"] == outgoing["section"]:
                continue
            curve, radius = turn_curve(lane_a, lane_b, asphalt)
            junction = ("Darbar Galli–Bhendi Bazar staggered junction"
                        if incoming["to"] == "2106705832" else JUNCTIONS[int(incoming["to"])])
            turns.append(({"from_lane": incoming["id"], "to_lane": outgoing["id"],
                           "junction": junction, "min_radius_m": round(radius, 2)}, curve))
    # Widen only corner patches swept by a compact vehicle following a turn.
    turn_envelopes = [curve.buffer(1.15, cap_style="flat") for _, curve in turns]
    final_asphalt = unary_union([asphalt, *turn_envelopes]).buffer(0.55).buffer(-0.55)
    pavement = unary_union([*pavement_shapes, final_asphalt.buffer(0.85)]).difference(final_asphalt)
    markings.append(final_asphalt.buffer(-0.20).boundary.buffer(0.055).difference(
        unary_union([Point(p).buffer(11) for p in junction_xy.values()])))

    road, footways, paint, buildings = Mesh(), Mesh(), Mesh(), Mesh()
    append_surface(road, final_asphalt, ROAD_Z, 88)
    append_surface(footways, pavement, CURB_Z, 88)
    append_surface(paint, unary_union(markings).intersection(final_asphalt), ROAD_Z + 0.8)
    near_roads = final_asphalt.buffer(29)
    setback = unary_union([final_asphalt, pavement]).buffer(0.5)
    city = json.loads((ROOT / "Content/Python/belagavi_city.json").read_text(encoding="utf-8"))
    plots = 0
    for building in city["buildings"]:
        x, y = local(building["center_m"])
        w, d, h = building["size_m"]
        footprint = rotate(box(x - w/2, y - d/2, x + w/2, y + d/2), -building["yaw_deg"])
        if not footprint.intersects(near_roads):
            continue
        footprint = footprint.intersection(near_roads).difference(setback)
        for polygon in polygons(footprint):
            if polygon.area >= 14:
                append_surface(buildings, polygon, 90 + 100 * h, 90)
                plots += 1

    traces, rows, links = [], [], []
    for row, line in sections:
        clearance = final_asphalt.boundary.distance(line)
        # Terminal points lie on the cut, so test clearance inside the playable road.
        middle = substring(line, min(2, line.length / 3), line.length - min(2, line.length / 3))
        if not final_asphalt.buffer(0.02).covers(line) or final_asphalt.boundary.distance(middle) < 1.0:
            raise ValueError(f"Insufficient carriageway clearance on {row['id']}: {clearance:.2f} m")
        rows.append({**row, "points_cm": [projected(p) for p in coords(line)]})
        traces.extend(projected(p) for p in coords(middle, 9))
    for row, curve in turns:
        if not final_asphalt.buffer(0.02).covers(curve.buffer(1.0, cap_style="flat")):
            raise ValueError(f"Turn leaves the road: {row}")
        links.append({**row, "points_cm": [projected(p) for p in curve.coords]})
        traces.extend(projected(p) for p in coords(curve, 4))
    meshes = []
    for mesh, name, material, collision in (
        (road, "SM_KhadePilot_Asphalt", "MI_BelagaviRoad", True),
        (footways, "SM_KhadePilot_Curbs", "MI_KhadePilot_Concrete", True),
        (paint, "SM_KhadePilot_Markings", "MI_BelagaviMarking", False),
        (buildings, "SM_KhadePilot_Frontages", "MI_BelagaviBuilding_1", True),
    ):
        path = OUTPUT / f"{name}.obj"
        mesh.write_obj(path, name)
        obj = path.read_text(encoding="utf-8")
        header, body = obj.split("\n", 1)
        path.write_text(header.replace("Belagavi street pass", "Khade Bazar pilot").replace("Y north", "Y south")
                        + "\n" + body, encoding="utf-8")
        meshes.append({"name": name, "file": path.relative_to(ROOT).as_posix(), "material": material,
                       "collision": collision, "bounds_cm": mesh.bounds()})
    spawn_line = max((line for row, line in sections if row["street"] == "Khade Bazar"),
                     key=lambda line: line.length)
    px, py = sample(spawn_line, 16)
    ux, uy = tangent(spawn_line, 16)
    report = {
        "source": "OpenStreetMap contributors, ODbL 1.0",
        "map_reference": "https://www.google.com/maps/@15.86120,74.51573,18z",
        "width_method": "Simulation estimates informed by a visual Google Maps satellite comparison; not surveyed.",
        "axes": "Unreal centimeters; +X east, +Y south, +Z up",
        "streets": streets,
        "junctions": [{"id": str(key), "name": name, "xy_cm": projected(junction_xy[key])}
                      for key, name in JUNCTIONS.items()],
        "lanes": rows, "turns": links, "meshes": meshes, "trace_xy_cm": traces,
        "width_checks": width_checks,
        "spawn_cm": [px * 100, py * 100, 170],
        "spawn_yaw_deg": math.degrees(math.atan2(uy, ux)), "road_z_cm": ROAD_Z,
        "frontage_count": plots, "turn_clearance_m": 1.0,
    }
    (OUTPUT / "khade_bazar_network.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{len(streets)} streets, {len(JUNCTIONS)} junctions, {len(rows)} lanes, "
          f"{len(links)} turn and through connectors, {len(traces)} road traces")


if __name__ == "__main__":
    main()
