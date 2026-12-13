"""Opt-in tactical controller for the main PIE map. Only standard Python is needed in UE."""
from pathlib import Path
import math,json,time

ROOT=Path(__file__).resolve().parents[4]
def infer(weights,obs):
    x=obs
    for key in ('base.0','base.2','actor'):
        y=[b+sum(w*v for w,v in zip(row,x)) for row,b in zip(weights[key+'.weight'],weights[key+'.bias'])]
        x=y if key=='actor' else [math.tanh(v) for v in y]
    return max(range(6),key=x.__getitem__),1 if weights['lateral_weight']*obs[8]>=0 else -1

class Driver:
    def __init__(self,p):
        spec=json.loads((ROOT/'Saved/live_actor.json').read_text())
        self.update=spec['update']
        self.w=spec['weights']
        self.actions=spec['actions']
        self.holes=[]
        self.widths=[]
        if hasattr(p.path,'road_ids'):
            from city_router import project
            selected=set(p.path.road_ids)
            segments=[(a,b,r['width_m']) for r in p.picker.router.roads if r['id'] in selected
                      for a,b in zip(r['points_m'],r['points_m'][1:])]
            for i in range(int(p.path.length/300)+1):
                point=tuple(coord/100 for coord in p.path.sample(i*300))
                width=min((project(point,a,b)[0],w) for a,b,w in segments)[1]
                self.widths.append(min(3.5,width/2))
        for hole in json.loads((ROOT/'SourceArt/BelagaviCity/layout.json').read_text())['potholes']:
            pos=hole['x'],hole['y']
            path=p.path
            k=min(range(len(path.points)),key=lambda i:math.dist(path.points[i],pos))
            s,dist=path.project(pos,path.distances[k])
            if dist<160:
                self.holes.append((s/100,self.side(path,s,pos)/100))
        self.info=dict(update=self.update,sha256=spec['sha256'],decisions=0,actions={},limited_frames=0,holes=self.holes)
        self.timer=1
        self.log=ROOT/'Saved'/('BelagaviLive_'+str(time.time_ns())+'.jsonl')
        self.write(dict(model=self.info,route=p.selected))
    def write(self,row):
        with self.log.open('a') as f:
            print(json.dumps(row),file=f)
    def side(self,path,s,pos):
        x,y=path.sample(s)
        a=math.radians(path.yaw(s))
        return (pos[1]-y)*math.cos(a)-(pos[0]-x)*math.sin(a)
    def decide(self,p,pos,speed,dt):
        f,t,path=p.follower,p.traffic,p.path
        self.info['limited_frames']+=int(getattr(f,'ai_clipped',False))
        self.timer+=dt
        if self.timer<.3:return
        self.timer=0
        s=path.project(pos,f.progress)[0]
        v=speed/100
        remaining=(path.length-s)/100
        limit=35/3.6
        bend=min(limit,math.sqrt(2.1/max(.001,path.curvature(s+1000)*100)))
        gap=(t.gap+408)/100 if t.gap is not None else 100
        leader=(t.leader_speed or 0)/100 if t.gap is not None else 6
        stop=min(((d-s-235)/100 for d,h in t.heads if h['key'] not in t.passed_heads and h['phase']!='Green'),default=1000)
        hole,hy=min(((d-s/100,y) for d,y in self.holes if d>=s/100),default=(1000,0))
        near=hole<17
        lateral=self.side(path,s,pos)/100
        width=3.5 if p.selected[0].startswith('Khade') else 2.7
        if self.widths:
            width=self.widths[min(len(self.widths)-1,int(s/300))]
            limit=min(limit,(width*10+2)/3.6)
            bend=min(limit,bend)
        braking=stop<7+v*v/5+.7*v
        follow=0<gap<10+1.8*v
        # No verified oncoming corridor in PIE. Never grant passing clearance.
        obs=[v/10,limit/10,bend/10,gap/35,leader/10,stop/40,stop<45,hole/30,hy,1,0,lateral/3,0,remaining/50,width/3.5,braking,follow,near]
        obs=[max(-1,min(1,float(z))) for z in obs]
        a,side=infer(self.w,obs)
        cap=limit
        if a==2 and stop<50:
            cap=min(cap,max(0,math.sqrt(5.6*max(0,stop-1.2)+.84**2)-.84))
        if a!=0 and follow:
            cap=min(cap,max(0,leader+(gap-6.7-v*1.15)*.75))
        # The existing Chaos controller enforces the tighter stop and destination bounds.
        if near and abs(hy)+width/2-.85<.53:cap=min(cap,2.5)
        f.ai_limit=cap*100
        f.ai_shift=side*min(65,width*50-85) if near else 0
        self.action=self.actions[a].replace('_',' ').title()
        if a==3:self.action='Pass blocked'
        if near:self.action+=' + '+('R' if side>0 else 'L')
        counts=self.info['actions']
        counts[self.action]=counts.get(self.action,0)+1
        self.info['decisions']+=1
        self.info.update(action=self.action,cap_kmh=round(cap*3.6,2),shift_cm=f.ai_shift)
        self.write(dict(seconds=f.running_s,progress=s/100,kmh=v*3.6,obs=obs,action=self.action,cap=cap,shift=f.ai_shift,reason=t.reason))
    def finish(self,p):
        self.write(p.state())
