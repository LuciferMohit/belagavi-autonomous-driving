"""Signal-controlled mixed traffic for Belagavi's two Khade Bazar junctions."""
import math
import json
from pathlib import Path as FilePath
from khade_pilot_route import Path
import unreal
from khade_pilot_traffic import Traffic, EAST, WEST, EGO_NOSE, BLACK, WHITE, RED_SECONDS
from bisect import bisect_left, bisect_right


class CityTraffic(Traffic):
    def __init__(self, world, network, build=False):
        self.network = network
        self.signals = []
        self.passed_heads = set()
        self.opposing = network.route(WEST, EAST)[0]
        self.crossing = network.route("Bhendi Bazar", "Darbar Galli")[0]
        super().__init__(world, network, build)
        self.background = []
        project = FilePath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
        layout = json.loads((project/"SourceArt/BelagaviCity/layout.json").read_text(encoding="utf8"))
        for road in layout["roads"]:
            if road["one_way"] != "no" or road["width_m"] < 7 or road["name"] == "Khade Bazar":
                continue
            center = Path([(x*100,y*100) for x,y in road["points_m"]])
            if center.length < 29000:
                continue
            points = []
            for i in range(0,int(center.length),150):
                x,y = center.sample(i)
                a = math.radians(center.yaw(i))
                points.append((x+165*math.sin(a),y-165*math.cos(a)))
            path = Path(points)
            if min(math.dist(p,q) for p in path.points[::4] for q in self.path.points[::6])>1500:
                self.background.append(path)

        self.part_index = 38
        for key, cross, setback in [
            ("154099303:3:reverse", False, 255),
            ("154099303:1:forward", False, 255),
            ("154099303:1:reverse", False, 255),
            ("200702486:0:reverse", True, 200),
            ("200701614:0:forward", True, 180),
            ("200702506:0:reverse", True, 255),
        ]:
            lane = network.paths[key]
            station = lane.length - 95
            x,y = lane.sample(station)
            yaw = lane.yaw(station)
            a = math.radians(yaw)
            self.part("Stop bar", (x,y,self.z+1.6), (36, min(310,setback*1.35), 2), WHITE,yaw=yaw)
            sx,sy = x + setback*math.sin(a), y - setback*math.cos(a)
            self.part("Mast", (sx,sy,self.z+158), (14,14,316),BLACK,"Cylinder")
            self.part("Head", (sx,sy,self.z+335), (36,54,142),BLACK,yaw=yaw)
            lamps = {}
            for name,dz in [("Red",379),("Amber",335),("Green",291)]:
                _,lamps[name] = self.part("Signal "+name,(sx-22*math.cos(a),sy-22*math.sin(a),self.z+dz),
                                          (16,36,36),BLACK,"Sphere",yaw=yaw)
            self.signals.append(dict(point=(x,y), yaw=yaw, cross=cross, lamps=lamps, key=key))
        self.signals.append(dict(point=self.path.sample(self.line),yaw=self.path.yaw(self.line),
                                 cross=False,lamps=self.lamps,key=network.departures[EAST]))
        self.set_lights()

    def set_lights(self):
        super().set_lights()
        t = self.elapsed % 66
        side = "Green" if 2 <= t < 20 else "Amber" if 20 <= t < 23 else "Red"
        for signal in self.signals:
            phase = side if signal["cross"] else self.light
            if signal.get("phase")==phase:
                continue
            signal["phase"] = phase
            if not self.build:
                for name,color in (("Red",(1,0.005,0)),("Green",(0,1,0.02)),("Amber",(1,0.45,0))):
                    signal["lamps"][name].set_vector_parameter_value("Color",unreal.LinearColor(
                        *(color if name==phase else BLACK),1))

    def stops(self, path):
        result = []
        for signal in self.signals:
            point = signal["point"]
            idx = min(range(len(path.points)),key=lambda i: math.dist(path.points[i],point))
            d,err = path.project(point,path.distances[idx])
            if err < (145 if hasattr(path,"road_ids") else 40) and math.cos(math.radians(path.yaw(d)-signal["yaw"])) > 0.9:
                result.append((d,signal))
        return sorted(result,key=lambda item:item[0])

    def reset(self,start,populated):
        super().reset(start,populated)
        self.passed_heads.clear()
        self.route = None
        self.ego_path = None
        for label,actor in self.actors.items():
            if 39 <= int(label.split()[2]) <= 74:
                actor.set_actor_hidden_in_game(False)
        self.part_index = 74
        for car,cruise in zip(self.cars,[875,930,980]):
            car.update(path=self.path,cruise=cruise,release=RED_SECONDS+car["lag"])
        if populated:
            for name,half,d,cruise in [("Compact hatchback",173,9600,985),("Auto-rickshaw",135,6100,850),
                                        ("City scooter",92,3200,900)]:
                car = self.vehicle(name,d,half,0)
                car.update(path=self.opposing,cruise=cruise,release=0)
                self.cars.append(car)
            # Cross the staggered junction during the side-street green.
            for name,half,d in [("City scooter",92,4800),("Compact hatchback",173,2300)]:
                car = self.vehicle(name,d,half,0)
                car.update(path=self.crossing,cruise=745,release=0)
                self.cars.append(car)
            for i,path in enumerate(self.background):
                name,half,cruise = [("Compact hatchback",173,1000),("Auto-rickshaw",135,840),
                                    ("City scooter",92,920)][i%3]
                car = self.vehicle(name,500+900*(i%5),half,0)
                car.update(path=path,cruise=cruise,release=0,ambient=True)
                self.cars.append(car)
        for car in self.cars:
            car["stops"] = self.stops(car["path"])
            car["done"] = False
            self.move(car)

    def move(self,car):
        path,d = car["path"],car["distance"]
        car["root"].set_actor_location_and_rotation(unreal.Vector(*path.sample(d),self.z),
            unreal.Rotator(yaw=path.yaw(d)),False,True)

    def tick(self,dt):
        self.elapsed += dt
        self.set_lights()
        leaders = {}
        for car in self.cars:
            if car["done"]:
                if not car.get("ambient") or self.elapsed < car["return_at"]:
                    continue
                car.update(distance=0,speed=0,done=False)
                for actor in [car["root"],*car["parts"]]:
                    actor.set_actor_hidden_in_game(False)
            path,d,v = car["path"],car["distance"],car["speed"]
            gap = leaders.get(path,math.inf)-d-car["half"]
            target = car["cruise"] if self.elapsed >= car["release"] else 0
            if path is self.crossing or car.get("ambient"):
                bend = max(path.curvature(d+offset) for offset in (0,250,500,750,1000))
                target = min(target,math.sqrt(180/max(bend,1e-6)))
            for station,head in car["stops"]:
                clearance = station-d-car["half"]
                if clearance > 0 and head["phase"]!="Green":
                    if head["phase"]=="Amber" and clearance < v*v/500:
                        continue
                    target = min(target, math.sqrt(360*max(0,clearance-65)),max(0,clearance-65))
            target = min(target,max(0,(gap-210)/1.2))
            if path is getattr(self,"ego_path",None):
                ahead = self.ego_progress - d - car["half"] - EGO_NOSE
                if ahead > 0:
                    target = min(target,max(0,(ahead-210)/1.2))
            car["speed"] = max(v-320*dt,min(target,v+155*dt))
            car["distance"] += car["speed"]*dt
            leaders[path] = car["distance"]-car["half"]
            self.move(car)
            if car["distance"] >= path.length-350:
                car["done"] = True
                car["return_at"] = self.elapsed+3
                for actor in [car["root"],*car["parts"]]:
                    actor.set_actor_hidden_in_game(True)

    def constraint(self,progress,route):
        if self.route is not route:
            self.route = route
            self.heads = self.stops(route)
            self.ego_path = next((path for path in (self.opposing,self.crossing) if math.dist(route.points[0],path.points[0])<50),None)
        self.ego_progress = progress
        self.reason,self.gap,self.leader_speed = "",None,None
        limit = math.inf
        for station,head in self.heads:
            clearance = station-progress-EGO_NOSE
            if clearance <= 0:
                self.passed_heads.add(head["key"])
            if head["key"] not in self.passed_heads and head["phase"]!="Green":
                limit = station-EGO_NOSE-65
                self.reason = head["phase"]+" light"
                break
        for car in self.cars:
            if car["done"] or (car.get("ambient") and not hasattr(route,"road_ids")):
                continue
            loc = car["root"].get_actor_location()
            first = bisect_left(route.distances,progress)
            last = bisect_right(route.distances,progress+4100)
            if first == last:
                continue
            point = loc.x,loc.y
            idx = min(range(first,last),key=lambda i: math.dist(route.points[i],point))
            d,lateral = route.project(point,route.distances[idx])
            if d <= progress or lateral>130 or abs(d-progress)>3950:
                continue
            if math.cos(math.radians(route.yaw(d)-car["root"].get_actor_rotation().yaw))<0.7:
                continue
            gap = d-progress-EGO_NOSE-car["half"]
            if self.gap is None or gap<self.gap:
                self.gap,self.leader_speed = gap,car["speed"]
                stop = progress+gap-235
                if stop<limit:
                    limit = stop
                    self.reason = "Behind "+car["name"]
        return None if math.isinf(limit) else limit

    def state(self,progress):
        state = super().state(progress)
        state["vehicle_kmh"] = [round(c["speed"]*0.036,2) for c in self.cars if not c["done"]]
        state["signal_heads"] = len(self.signals)
        return state

