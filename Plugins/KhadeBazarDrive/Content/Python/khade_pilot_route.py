"""Directed lane routing and low-speed route tracking for the Khade Bazar pilot."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from heapq import heappop, heappush
from itertools import pairwise
import math


LOCATIONS = {
    "Khade Bazar West": "154099303:b",
    "Khade Bazar East": "154099303:a",
    "Darbar Galli": "200702486:b",
    "Bhendi Bazar": "200701614:a",
    "Bhagwan Gali": "200702506:b",
}
START_INSET_CM = 750.0
DESTINATION_INSET_CM = 750.0
WHEELBASE_CM = 280.0
STEERING_LOCK_DEG = 32.0
PILOT_CRUISE_CM_S = 530.0
CITY_CRUISE_CM_S = 35.0 / 0.036
ARRIVAL_RADIUS_CM = 100.0
STOPPED_SPEED_CM_S = 9.0


def clamp(number, low, high):
    return min(high, max(low, number))


class Path:
    def __init__(self, points):
        self.points = []
        self.distances = []
        for point in points:
            pt = tuple(point)
            segment = math.dist(self.points[-1], pt) if self.points else 0.0
            if self.points and segment < 0.01:
                continue
            self.distances.append(self.distances[-1] + segment if self.distances else 0.0)
            self.points.append(pt)
        if len(self.points) < 2:
            raise ValueError("A driveable path requires two distinct points")
        self.length = self.distances[-1]

    def sample(self, distance):
        distance = clamp(distance, 0.0, self.length)
        index = min(len(self.points) - 2, bisect_right(self.distances, distance) - 1)
        a, b = self.points[index:index + 2]
        t = (distance - self.distances[index]) / (self.distances[index + 1] - self.distances[index])
        return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t

    def slice(self, start, end):
        if not 0 <= start < end <= self.length:
            raise ValueError("Invalid path slice")
        first = bisect_right(self.distances, start)
        last = bisect_left(self.distances, end)
        return Path([self.sample(start), *self.points[first:last], self.sample(end)])

    def project(self, position, previous=0.0):
        # Stay on the current branch when the route passes near itself at a junction.
        start = max(0, bisect_left(self.distances, previous - 240.0) - 1)
        end = min(len(self.points) - 1, bisect_right(self.distances, previous + 850.0))
        px, py = position
        best = None
        for index in range(start, end):
            a, b = self.points[index:index + 2]
            dx, dy = b[0] - a[0], b[1] - a[1]
            t = clamp(((px - a[0]) * dx + (py - a[1]) * dy) / (dx * dx + dy * dy), 0.0, 1.0)
            error_sq = (px - a[0] - dx * t) ** 2 + (py - a[1] - dy * t) ** 2
            distance = self.distances[index] + t * (self.distances[index + 1] - self.distances[index])
            if best is None or error_sq < best[0]:
                best = error_sq, distance
        return best[1], math.sqrt(best[0])

    def yaw(self, distance):
        a = self.sample(distance - 50.0)
        b = self.sample(distance + 50.0)
        return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))

    def curvature(self, distance):
        a = self.sample(distance - 95.0)
        b = self.sample(distance)
        c = self.sample(distance + 95.0)
        denom = math.dist(a, b) * math.dist(b, c) * math.dist(a, c)
        cross = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        return 2.0 * cross / denom if denom > 0.01 else 0.0


class RoadNetwork:
    def __init__(self, data):
        self.data = data
        self.lanes = {lane["id"]: lane for lane in data["lanes"]}
        self.paths = {key: Path(lane["points_cm"]) for key, lane in self.lanes.items()}
        self.turns = defaultdict(dict)
        for turn in data["turns"]:
            self.turns[turn["from_lane"]][turn["to_lane"]] = Path(turn["points_cm"])
        self.departures = self.location_lanes("from")
        self.arrivals = self.location_lanes("to")

    def location_lanes(self, field):
        result = {}
        for name, node in LOCATIONS.items():
            matches = [key for key, lane in self.lanes.items() if lane[field] == node]
            if len(matches) != 1:
                raise ValueError(f"Expected exactly one {field} lane for {name}")
            result[name] = matches[0]
        return result

    def route(self, start, destination):
        if start == destination:
            raise ValueError("Choose a different destination.")
        first, last = self.departures[start], self.arrivals[destination]
        queue = [(0.0, first)]
        distances = {first: 0.0}
        previous = {}
        while queue:
            distance, lane = heappop(queue)
            if distance != distances[lane]:
                continue
            if lane == last:
                break
            for other, connector in self.turns[lane].items():
                candidate = distance + self.paths[lane].length + connector.length
                if candidate < distances.get(other, math.inf):
                    previous[other] = lane
                    distances[other] = candidate
                    heappush(queue, (candidate, other))
        if last not in distances:
            raise ValueError("No connected route between these locations.")
        keys = [last]
        while keys[-1] != first:
            keys.append(previous[keys[-1]])
        keys.reverse()
        points = list(self.paths[first].points)
        for before, after in pairwise(keys):
            points.extend(self.turns[before][after].points)
            points.extend(self.paths[after].points)
        path = Path(points)
        return path.slice(START_INSET_CM, path.length - DESTINATION_INSET_CM), keys


class RouteFollower:
    def __init__(self, path, cruise_speed=PILOT_CRUISE_CM_S):
        self.path = path
        self.progress = 0.0
        self.worst_offset = 0.0
        self.settled_s = 0.0
        self.stationary_s = 0.0
        self.running_s = 0.0
        self.status = "Driving"
        self.speed_plan = [cruise_speed] * len(path.points)
        for i, distance in enumerate(path.distances):
            self.speed_plan[i] = min(cruise_speed, math.sqrt(170.0 / max(1e-6, path.curvature(distance))))
        self.speed_plan[-1] = 0.0
        for i in range(len(self.speed_plan) - 2, -1, -1):
            step = path.distances[i + 1] - path.distances[i]
            self.speed_plan[i] = min(self.speed_plan[i], math.sqrt(self.speed_plan[i + 1] ** 2 + 280.0 * step))

    def update(self, position, yaw_deg, speed, dt, traffic_stop=None):
        self.running_s += dt
        self.progress, offset = self.path.project(position, self.progress)
        self.worst_offset = max(self.worst_offset, offset)
        remaining = self.path.length - self.progress
        goal_distance = math.dist(position, self.path.points[-1])
        if self.status != "Driving":
            return 0.0, 0.0, 0.0, True
        if remaining <= ARRIVAL_RADIUS_CM and goal_distance <= ARRIVAL_RADIUS_CM:
            self.settled_s = self.settled_s + dt if speed <= STOPPED_SPEED_CM_S else 0.0
            if self.settled_s >= 0.6:
                self.status = "Arrived"
            return 0.0, 0.0, 1.0 if speed > 28.0 else 0.0, speed <= 28.0
        self.settled_s = 0.0
        waiting = traffic_stop is not None and traffic_stop - self.progress < 100.0
        self.stationary_s = self.stationary_s + dt if speed < 12.0 and not waiting else 0.0
        if offset > 225.0 or self.stationary_s > 6.0 or self.running_s > getattr(self,"timeout_s",240.0) or remaining < 10.0:
            self.status = "Stopped before arrival"
            return 0.0, 0.0, 0.0, True
        target = self.path.sample(self.progress + clamp(215.0 + speed * 0.29, 215.0, 395.0))
        if getattr(self,"ai_shift",0):
            angle = math.radians(self.path.yaw(self.progress+250))
            target = target[0]-math.sin(angle)*self.ai_shift, target[1]+math.cos(angle)*self.ai_shift
        dx, dy = target[0] - position[0], target[1] - position[1]
        angle = math.radians(yaw_deg)
        lateral = -dx * math.sin(angle) + dy * math.cos(angle)
        steer = math.degrees(math.atan2(2.0 * WHEELBASE_CM * lateral, max(100.0, dx * dx + dy * dy)))
        steer = clamp(steer / STEERING_LOCK_DEG, -1.0, 1.0)
        index = min(len(self.speed_plan) - 1, bisect_left(self.path.distances, self.progress + 25))
        target_speed = min(self.speed_plan[index], math.sqrt(250.0 * max(remaining - 45.0, 0.0)))
        target_speed = max(34.0, target_speed)
        if traffic_stop is not None:
            clearance = traffic_stop - self.progress
            if clearance <= 30:
                return steer, 0.0, float(speed > 22), speed <= 22
            target_speed = min(target_speed, math.sqrt(160 * clearance), max(25, clearance * 0.85))
        if hasattr(self,"ai_limit"):
            self.ai_clipped = self.ai_limit < target_speed
            target_speed = min(target_speed,self.ai_limit)
        error = target_speed - speed
        if error < -12.0:
            return steer, 0.0, clamp((-error - 5.0) / 285.0, 0.04, 1.0), False
        if error < -3.0:
            return steer, 0.0, 0.0, False
        throttle = clamp(0.06 + error / 800.0, 0.0, 0.64)
        return steer, throttle, 0.0, False
