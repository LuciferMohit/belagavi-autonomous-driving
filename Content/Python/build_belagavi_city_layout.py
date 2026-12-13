"""Build the main Belagavi street surfaces, sidewalks and fitted blocks. Shapely 2.1+."""
import json
import math
import random
from pathlib import Path
from tempfile import TemporaryDirectory

import shapely as geo
import build_belagavi_streets as base

OUT = base.ROOT / "SourceArt/BelagaviCity"
OUT.mkdir(exist_ok=True)
city = json.loads(base.CITY_PATH.read_text(encoding="utf-8"))
roads = city["roads"]
widths = {"primary": 12, "secondary": 8, "tertiary": 7, "residential": 5.5,
          "unclassified": 5.5, "service": 4, "trunk": 14}
local = {"154099303_0": 8, "200701614_0": 5.6, "200702486_0": 6, "200702506_0": 4.6}
for road in roads:
    road["width_m"] = local.get(road["id"], widths[road["class"]])
lines = [geo.LineString(r["points_m"]) for r in roads]
surfaces = [line.buffer(r["width_m"]/2, quad_segs=5) for line, r in zip(lines, roads)]
asphalt = geo.union_all(surfaces, grid_size=0.002).simplify(0.015)
walks = asphalt.buffer(1.35, quad_segs=4).difference(asphalt)
rng = random.Random(154099303)
holes = []
damage = base.Mesh()
for i in [next(i for i,r in enumerate(roads) if r["id"]=="154099303_0"), *rng.sample(range(len(roads)), len(roads))]:
    line = lines[i]
    if line.length < 40 or any(h["road"] == roads[i]["id"] for h in holes):
        continue
    for fraction in [0.54, 0.33, 0.68, 0.21, 0.8]:
        d = line.length * fraction
        p, q = line.interpolate(d), line.interpolate(d+0.5)
        yaw = math.atan2(q.y-p.y, q.x-p.x)
        offset = min(1.3, roads[i]["width_m"]*0.23)
        x, y = p.x+offset*math.sin(yaw), p.y-offset*math.cos(yaw)
        if any(s.distance(geo.Point(x,y)) < 8 for j,s in enumerate(surfaces) if j != i):
            continue
        depth = rng.uniform(3.5, 6.5)
        ring = []
        for k in range(14):
            a = math.tau*k/14
            radius = rng.uniform(0.78,1.15)
            ring.append((x+0.53*radius*math.cos(a), y+0.38*radius*math.sin(a)))
        cut = geo.Polygon(ring)
        if not asphalt.contains(cut):
            continue
        asphalt = asphalt.difference(cut)
        center = damage.vert(x*100,y*100,102-depth)
        for a,b in zip(ring,ring[1:]+ring[:1]):
            u,v = [damage.vert(px*100,py*100,102) for px,py in (a,b)]
            damage.tri2(center,u,v,0,0,1)
        holes.append(dict(road=roads[i]["id"], name=roads[i]["name"], x=x*100,y=y*100,depth_cm=depth))
        break
    if len(holes)==round(len(roads)*0.05):
        break


def surface(shape, z):
    mesh = base.Mesh()
    for triangle in geo.constrained_delaunay_triangles(shape).geoms:
        a,b,c = [mesh.vert(x*100,y*100,z) for x,y in list(triangle.exterior.coords)[:3]]
        mesh.tri2(a,b,c,0,0,1)
    for polygon in geo.get_parts(shape):
        for ring in [polygon.exterior,*polygon.interiors]:
            for a,b in zip(ring.coords, list(ring.coords)[1:]):
                mesh.wall((100*a[0],100*a[1]),(100*b[0],100*b[1]),90,z)
    return mesh


with TemporaryDirectory(dir=OUT) as temp:
    # Reuse the existing capsule clearance, street-front packing and line painting.
    base.CITY_PATH = Path(temp)/"streets.json"
    base.CITY_PATH.write_text(json.dumps(city))
    base.BUILDING_CLEARANCE_M = 1.8
    base.BUILDING_GAP_M = 1.15
    base.MESH_DIR = Path(temp)
    base.PREVIEW_PATH = Path(temp)/"preview.png"
    base.MANIFEST_PATH = Path(temp)/"layout.json"
    base.tile_of = lambda x,y,half: (0,0)
    base.main()
    data = json.loads(base.MANIFEST_PATH.read_text())
    meshes = {}
    for entry in data["meshes"]:
        kind = entry["kind"]
        if kind != "Streets":
            (base.MESH_DIR/Path(entry["file"]).name).replace(OUT/(kind+".obj"))
            meshes[kind] = [entry["bounds_min_cm"], entry["bounds_max_cm"]]
for kind, mesh in [("Streets",surface(asphalt,102)),("Sidewalk",surface(walks,102)),("Potholes",damage)]:
    mesh.write_obj(OUT/(kind+".obj"), kind)
    meshes[kind] = mesh.bounds()
data["meshes"] = meshes
data["potholes"] = holes
data["roads"] = roads
data["stats"].pop("street_triangles",None)
data["stats"].pop("road_discs",None)
data["stats"]["pothole_roads"] = len(holes)
footprints = [geo.Polygon(base.rect_corners(*b["center_m"],*b["size_m"][:2],b["yaw_deg"])) for b in data["buildings"]]
data["stats"]["footprints_on_walk_or_street"] = int(geo.intersects(asphalt.union(walks),footprints).sum())
print(data["stats"])
assert not data["stats"]["footprints_on_walk_or_street"]
(OUT/"layout.json").write_text(json.dumps(data,indent=1),encoding="utf-8")
