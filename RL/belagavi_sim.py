"""Belagavi tactical driving in road-relative coordinates. Distances in m, speeds in m/s."""
import json
import math
from itertools import permutations
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins/KhadeBazarDrive/Content/Python"))
from khade_pilot_route import LOCATIONS, RoadNetwork

DT = 0.3
ACTIONS = ("cruise", "follow", "stop", "pass_right", "avoid_left", "avoid_right")
FEATURES = ("speed", "limit", "bend", "gap", "leader_speed", "stop_distance", "must_stop",
            "hole_distance", "hole_offset", "oncoming_ttc", "pass_clear", "lateral",
            "passing", "remaining", "lane_width", "red_brake", "follow_brake", "hole_near")


def profiles():
    layout = json.loads((ROOT/"SourceArt/BelagaviCity/layout.json").read_text(encoding="utf8"))
    data = json.loads((ROOT/"SourceArt/KhadeBazarPilot/khade_bazar_network.json").read_text())
    network = RoadNetwork(data)
    holes = np.array([(h["x"],h["y"]) for h in layout["potholes"]])/100
    routes = []
    # Reflect north/south and reverse travel to match the main level's left-hand lanes.
    for start, end in permutations(LOCATIONS, 2):
        path, keys = network.route(end,start)
        points = np.array(path.points[::-1]) * [0.01,-0.01] + [95.527766,56.978782]
        stops = []
        for key in keys[1:]:
            point = np.array(network.paths[key].points[0]) * [0.01,-0.01] + [95.527766,56.978782]
            index = np.linalg.norm(points-point,axis=1).argmin()
            stops.append((index,network.lanes[key]["street"]!="Khade Bazar"))
        routes.append((start+" to "+end,points,stops,3.5 if "Khade Bazar" in start else 2.7))
    circuit = json.loads((ROOT/"RL/circuit_track_points.json").read_text())
    loop = np.array([(p["x"],p["y"]) for p in circuit["points"]])/100
    # Include the signals physically near the city circuit, projected onto its travel direction.
    heads = []
    for _,points,stops,_ in routes:
        for idx,side in stops:
            distance = np.linalg.norm(loop-points[idx],axis=1)
            i = distance.argmin()
            if distance[i]<2.5 and all(abs(i-j)>10 for j,_ in heads):
                heads.append((i,side))
    routes.append(("Belagavi circuit",loop,heads,3.2))
    for road in layout["roads"]:
        if road["id"] not in {h["road"] for h in layout["potholes"]}:
            continue
        center = np.array(road["points_m"])
        tangent = np.gradient(center,axis=0)
        normal = np.column_stack((tangent[:,1],-tangent[:,0]))
        lane = min(3.5,road["width_m"]/2)
        points = center + normal/np.linalg.norm(normal,axis=1)[:,None]*min(1.3,lane/2)
        # Use the direction containing the mapped defect.
        if road["id"]=="154099303_0":
            continue
        routes.append((road["id"],points,[],lane))
    result = []
    for name,points,heads,width in routes:
        station = np.r_[0,np.cumsum(np.linalg.norm(np.diff(points,axis=0),axis=1))]
        samples = np.arange(0,station[-1],1.)
        xy = np.stack([np.interp(samples,station,axis) for axis in points.T],axis=1)
        tangent = np.gradient(xy,axis=0)
        angle = np.unwrap(np.arctan2(tangent[:,1],tangent[:,0]))
        curvature = np.abs(np.gradient(np.convolve(np.pad(angle,2,mode="edge"),np.ones(5)/5,"valid")))
        limit = min(36,10*width+2)/3.6
        speeds = np.minimum(limit,np.sqrt(2.1/np.maximum(curvature,0.001)))
        for i in range(len(speeds)-2,-1,-1):
            speeds[i] = min(speeds[i],math.sqrt(speeds[i+1]**2+4.5))
        mapped = []
        for hole in holes:
            distances = np.linalg.norm(xy-hole,axis=1)
            i = distances.argmin()
            if distances[i]<1.6:
                mapped.append((i,float((hole-xy[i])@[-math.sin(angle[i]),math.cos(angle[i])])))
        result.append((name,speeds,[(station[i]-0.95,side) for i,side in heads],width,mapped))
    return result


class Batch:
    def __init__(self, roads, count, seed):
        rng = np.random.default_rng(seed)
        self.n = count
        self.ids = rng.integers(len(roads),size=count)
        self.ids[:min(count,21)] = np.arange(min(count,21))
        self.names = []
        self.limits = np.zeros((count,201))
        self.signals = np.full((count,8),1e4)
        self.side = np.zeros((count,8),bool)
        self.width = np.empty(count)
        self.length = np.empty(count)
        self.hole = np.full(count,1e4)
        self.hole_y = np.zeros(count)
        self.mapped = np.zeros(count,bool)
        self.origin = np.zeros(count)
        for i,key in enumerate(self.ids):
            name,profile,heads,width,holes = roads[key]
            self.names.append(name)
            self.width[i] = width
            begin = rng.integers(max(1,len(profile)-179))
            if holes and rng.random()<0.8:
                begin = max(0,holes[0][0]-rng.integers(35,110))
            self.origin[i] = begin
            segment = profile[begin:begin+180]
            self.length[i] = len(segment)-1
            self.limits[i,:len(segment)] = segment
            for j,(s,side) in enumerate(sorted(heads)[:8]):
                if 6 < s-begin < self.length[i]:
                    self.signals[i,j],self.side[i,j] = s-begin,side
            for s,y in holes:
                if 5 < s-begin < self.length[i]-3:
                    self.hole[i],self.hole_y[i],self.mapped[i] = s-begin,y,True
            if not self.mapped[i] and self.length[i]>45 and rng.random()<0.55:
                self.hole[i] = rng.uniform(20,self.length[i]-10)
                self.hole_y[i] = rng.uniform(-0.45,0.45)
        self.amber_stop = np.zeros_like(self.side)
        self.phase = rng.uniform(0,66,count)
        self.lead = np.where(rng.random(count)<0.7,rng.uniform(14,32,count),1e4)
        self.lead_v = rng.uniform(2.5,7.8,count)
        self.lead_cruise = self.lead_v.copy()
        self.oncoming = rng.uniform(40,410,count)
        self.on_v = rng.uniform(6,11,count)
        self.x = np.zeros(count)
        self.y = np.zeros(count)
        self.v = np.zeros(count)
        self.pass_mode = np.zeros(count,bool)
        self.returning = np.zeros(count,bool)
        self.idle_time = np.zeros(count)
        self.drive_time = np.zeros(count)
        self.arrived = np.zeros(count,bool)
        self.done = np.zeros(count,bool)
        self.time = 0.
        self.metrics = {k:np.zeros(count) for k in
            "crash red hole_hit passed unsafe overspeed slow free stops avoided red_wait steps speed_sum peak queue_wait stalled timed_out intervention pass_window mitigated blocked_pass started_pass dangerous_pass".split()}
        self.stopped = np.zeros(count,bool)

    def observe(self):
        ix = np.arange(self.n)
        self.limit = self.limits[ix,self.x.astype(int).clip(0,200)]
        bend = self.limits[ix,(self.x+10).astype(int).clip(0,200)]
        self.gap = self.lead-self.x
        self.remaining = self.length-self.x
        phase = ((self.time+self.phase)%66)[:,None]
        distances = self.signals-self.x[:,None]
        self.red = np.where(self.side,(phase<2)|(phase>=23),phase<25)
        amber = np.where(self.side,(phase>=20)&(phase<23),phase>=63)
        # A driver already too close to brake at amber may clear the junction.
        braking_room = self.v[:,None]*DT+self.v[:,None]**2/7+1.2
        # Once committed to stopping, do not alternate braking and accelerating on amber.
        self.amber_stop = amber & (self.amber_stop | (distances>braking_room))
        self.signal_blocked = self.red | self.amber_stop
        next_head = np.where(distances>0,distances,1e4)
        self.red_distance = np.where(self.red,next_head,1e4).min(1)
        self.stop = np.where(self.signal_blocked,next_head,1e4).min(1)
        self.head = next_head.min(1)
        self.ttc = (self.oncoming-self.x)/(self.v+self.on_v)
        pass_time = (self.gap+10)/np.maximum(0.1,self.limit-self.lead_v)+3.5
        # Check the whole intended pass, including acceleration and the return to the left.
        pass_time += np.maximum(0,self.limit-self.v)**2/(4.8*np.maximum(.1,self.limit-self.lead_v))
        horizon = np.ceil(pass_time*self.limit).clip(0,180).astype(int)
        minimum = np.minimum.reduce([self.limits[ix,(self.x+horizon*f).astype(int).clip(0,200)]
                                     for f in (0.25,0.5,0.75,1.)])
        self.clear = ((self.v>=3.0)&(minimum>=self.limit-0.6)&(self.width>=3.2)&((self.oncoming-self.x)>(self.limit+self.on_v)*(pass_time+0.6))&(self.head>pass_time*self.limit)&(self.remaining>pass_time*self.limit)&
                      (self.limit>8)&(bend>8)&(self.gap>11)&(self.gap<26)&((self.lead_v<5.8)&(self.lead_v>1.5))&
                      ((self.hole-self.x>pass_time*self.limit+15)|(self.hole<self.x)))
        self.brake = self.stop < 7+self.v**2/5+0.7*self.v
        self.follow = (self.gap>0)&(self.gap<10+self.v*1.8)&~self.pass_mode
        self.near = (self.hole-self.x<17)&(self.hole>=self.x)
        return np.stack([self.v/10,self.limit/10,bend/10,self.gap/35,self.lead_v/10,self.stop/40,
                         self.stop<45,(self.hole-self.x)/30,self.hole_y,self.ttc/10,self.clear,
                         self.y/3,self.pass_mode,self.remaining/50,self.width/3.5,self.brake,
                         self.follow,self.near],axis=1).clip(-1,1).astype("float32")

    def step(self,a,side_choice=None):
        m = self.metrics
        active = ~self.done
        unsafe = (a==3)&~self.clear&~self.pass_mode
        start_pass = (a==3)&self.clear&active&~self.pass_mode
        self.pass_mode |= start_pass
        passing = self.pass_mode.copy()
        target = self.limit.copy()
        target = np.where(a==2,np.minimum(self.limit,np.maximum(0,np.sqrt(5.6*np.maximum(0,self.stop-1.2)+0.84**2)-0.84)),target)
        target = np.where((a==2)&(self.stop>50),0,target)
        # Apply gap control while shifting around a defect or approaching a queue at red.
        following = np.clip(self.lead_v+(self.gap-6.7-self.v*1.15)*0.75,0,self.limit)
        target = np.where((a!=0)&self.follow,np.minimum(target,following),target)
        target = np.minimum(target,np.sqrt(4.8*np.maximum(self.remaining-0.5,0)))
        # Independent emergency braking. Charge the policy for requiring intervention.
        proposed = np.clip(target,self.v-4.5*DT,self.v+2.4*DT)
        closing = np.maximum(0,proposed-self.lead_v)
        stopping = (self.gap < 5.4+closing*DT+closing**2/7) & (self.y<1.95) & (self.gap>0)
        signal_risk = self.stop < 0.4+proposed*DT+proposed**2/9
        emergency = active & (stopping | signal_risk) & (proposed>np.maximum(0,self.v-4.5*DT)+0.01)
        target = np.where(emergency,0,target)
        # A lateral choice sets a target, the vehicle still needs time to move across.
        drift = ((a==4)|(a==5)) & ~self.near & active
        if side_choice is None:
            side_choice = np.where(a==4,-1,np.where(a==5,1,0))
        offset = np.where(self.near,side_choice*0.65,0.)
        offset = np.clip(offset,-self.width/2+0.85,self.width/2-0.85)
        # Preserve a chosen avoidance line through braking. A narrow lane may only allow
        # a low-speed crossing, which is recorded separately from a successful avoidance.

        self.can_avoid = self.width/2-0.85+abs(self.hole_y)>=0.53
        coping = self.near & ~self.can_avoid & (side_choice!=0)
        target = np.where(coping,np.minimum(target,2.5),target)
        lateral = np.where(passing,2.85,np.where(self.returning,0,offset))
        # Steering cannot translate a stopped car sideways.
        self.y += np.clip(lateral-self.y,-DT*1.3,DT*1.3)*active*np.minimum(1,self.v/3)
        self.v = np.clip(target,self.v-4.5*DT,self.v+2.4*DT).clip(0,12)*active
        dx = self.v*DT
        self.x += dx
        self.time += DT
        lead_stop = np.where(self.red & (self.signals>self.lead[:,None]),self.signals-self.lead[:,None],1e4).min(1)
        desired = np.minimum(self.lead_cruise,np.sqrt(5.0*np.maximum(0,lead_stop-5.0)))
        self.lead_v = np.minimum(desired,self.lead_v+2*DT)
        self.lead += np.minimum(self.lead_v*DT,np.maximum(0,lead_stop-5.0))
        self.oncoming -= self.on_v*DT
        oncoming_hit = (np.abs(self.oncoming-self.x)<4.3)&(self.y>1.15)
        self.oncoming += (self.oncoming<self.x-7)*300
        hit = active & (oncoming_hit | ((abs(self.lead-self.x)<4.4)&(self.y<1.95)))
        violation = (self.red_distance<=dx)&active
        hole = (self.hole>=self.x-dx)&(self.hole<self.x)&active
        impact = hole & (abs(self.y-self.hole_y)<0.53)
        mitigated = impact & ~self.can_avoid & (self.v<=2.8)
        self.pass_mode &= (self.lead-self.x)>-9
        cleared = passing & ~self.pass_mode & active & ~hit
        self.returning |= cleared
        self.lead[cleared] = 1e4
        complete = self.returning & (abs(self.y)<0.35) & active & ~hit
        self.returning &= ~complete
        wait = active & (self.v<0.3)&(self.stop<6)
        queue = active & (self.gap>0) & (self.gap<14) & (self.lead_v<0.5) & (self.v<0.5)
        blocked = wait | queue
        idle = active & ~blocked & (self.v<0.5) & (self.remaining>1)
        self.idle_time = np.where(idle,self.idle_time+DT,0)
        self.drive_time += DT*(active & ~blocked)
        stalled = active & (self.idle_time>=9)
        timeout = active & ((self.drive_time>=90) | (self.time>=179.9))
        free = active & (self.gap>28)&(self.stop>28)&(self.remaining>28)&(self.limit>7)&~self.near
        arrived = active & (self.x>=self.length-1) & (self.v<1.0) & ~hit & ~violation
        arrived &= ~self.pass_mode & ~self.returning
        self.arrived |= arrived
        timeout &= ~arrived & ~hit & ~violation & ~stalled
        events = dict(mitigated=mitigated,started_pass=start_pass,
                      dangerous_pass=active & passing & oncoming_hit,blocked_pass=unsafe&active,
                      intervention=emergency,queue_wait=queue,stalled=stalled,timed_out=timeout,
                      pass_window=self.clear&active&~passing,crash=hit,red=violation,hole_hit=impact,passed=complete,unsafe=unsafe&active,
                      overspeed=(self.v>self.limit+1)&active,slow=free&(self.v<self.limit*0.65),
                      free=free,stops=wait&~self.stopped,avoided=hole&~impact,red_wait=wait,
                      steps=active,speed_sum=self.v)
        for key,value in events.items():
            m[key] += value
        self.stopped |= wait
        self.stopped &= self.stop<10
        m["peak"] = np.maximum(m["peak"],self.v)
        self.done |= hit|violation|arrived|stalled|timeout
        reward = (0.09*dx-0.035*(~blocked)-0.05*abs(self.v-self.limit)*free-0.12*unsafe
                  -0.075*drift-0.08*(self.v>self.limit+1)-0.5*emergency
                  -12*hit-10*violation-3*impact+2.7*mitigated+1.5*(hole&~impact)+3*complete+3*arrived)
        # Losing a run cannot pay more than its accumulated progress and event bonuses.
        reward -= (stalled|timeout|hit|violation)*(0.09*self.x+3*m["passed"]+1.5*m["avoided"])
        return reward*active
