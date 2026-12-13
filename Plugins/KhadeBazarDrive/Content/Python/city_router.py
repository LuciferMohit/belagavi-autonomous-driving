"""Shortest directed centreline distance between two road projections, in metres."""
import json, math
from collections import defaultdict, Counter
from heapq import heappush, heappop
from pathlib import Path
from khade_pilot_route import Path as Track

ROOT = Path(__file__).resolve().parents[4]
def mix(a,b,t):
    return tuple(x+(y-x)*t for x,y in zip(a,b))
def project(p,a,b):
    x,y=b[0]-a[0],b[1]-a[1]
    t=max(0,min(1,((p[0]-a[0])*x+(p[1]-a[1])*y)/(x*x+y*y)))
    q=mix(a,b,t)
    return math.dist(p,q),t,q

class Router:
    def __init__(self):
        self.roads=json.loads((ROOT/'SourceArt/BelagaviCity/layout.json').read_text(encoding='utf8'))['roads']
        raw=json.loads((ROOT/'Content/Python/belagavi_osm.json').read_text(encoding='utf8'))['elements']
        ways={e['id']:e['nodes'] for e in raw if e['type']=='way'}
        nodes={e['id']:((e['lon']-74.514969)*111320*math.cos(math.radians(15.860761)),
                        (e['lat']-15.860761)*110574) for e in raw if e['type']=='node'}
        ids={int(r['id'].split('_')[0]) for r in self.roads}
        count=Counter(n for w in ids for n in ways[w])
        self.xy={}
        self.edges=[]
        self.graph=defaultdict(list)
        matches=defaultdict(list)
        for r in self.roads:
            pts=r['points_m']
            parts=list(zip(pts,pts[1:]))
            # Restore shared OSM nodes removed by centreline simplification.
            splits=defaultdict(list)
            for n in ways[int(r['id'].split('_')[0])]:
                if count[n]<2 or n not in nodes:continue
                d,t,i=min((*project(nodes[n],a,b)[:2],j) for j,(a,b) in enumerate(parts))
                if d<1.51 and max(map(abs,nodes[n]))<=600.001:
                    splits[i].append((t,n,nodes[n]))
                    matches[n].append(parts[i])
            seq=[]
            for i,(a,b) in enumerate(parts):
                seq.append((r['id']+':'+str(i),tuple(a)))
                seq.extend((str(n),q) for _,n,q in sorted(splits[i]))
            seq.append((r['id']+':end',tuple(pts[-1])))
            clean=[]
            for key,q in seq:
                if clean and math.dist(clean[-1][1],q)<.01:
                    if key.isdigit():clean[-1]=(key,q)
                else:clean.append((key,q))
            for (u,a),(v,b) in zip(clean,clean[1:]):
                self.xy[u],self.xy[v]=a,b
                k=len(self.edges)
                self.edges.append((u,v,r))
                self.graph[u].append((v,k))
                if r['one_way']=='no':self.graph[v].append((u,k))

        # The mesh was generated from simplified polylines. Fit each shared node
        # to those centre lines without connecting any new street crossings.
        for n,lines in matches.items():
            if str(n) not in self.xy:continue
            x,y=nodes[n]
            aa=bb=.01
            ab=da=db=0.
            for a,b in lines:
                d=math.dist(a,b)
                nx,ny=(b[1]-a[1])/d,(a[0]-b[0])/d
                delta=(a[0]-x)*nx+(a[1]-y)*ny
                aa+=nx*nx
                ab+=nx*ny
                bb+=ny*ny
                da+=nx*delta
                db+=ny*delta
            det=aa*bb-ab*ab
            dx,dy=(da*bb-db*ab)/det,(db*aa-da*ab)/det
            scale=min(1,1.6/max(1e-6,math.hypot(dx,dy)))
            self.xy[str(n)]=(x+dx*scale,y+dy*scale)


    def snap(self,point):
        d,k,t,q=min((d,i,t,q) for i,(u,v,r) in enumerate(self.edges)
                    for d,t,q in [project(point,self.xy[u],self.xy[v])])
        return dict(edge=k,frac=t,xy=q,distance=d,name=self.edges[k][2]['name'])

    def route(self,start,end):
        if math.dist(start['xy'],end['xy'])<3:raise ValueError('Move the destination farther away.')
        cuts=defaultdict(list)
        xy=self.xy.copy()
        def insert(pin,key):
            k=pin['edge']
            u,v,_=self.edges[k]
            if pin['frac']<=1e-7:return u
            if pin['frac']>=1-1e-7:return v
            cuts[k].append((pin['frac'],key))
            xy[key]=pin['xy']
            return key
        src,dst=insert(start,'A'),insert(end,'B')
        extra=defaultdict(list)
        for k,c in cuts.items():
            u,v,r=self.edges[k]
            seq=[u]+[key for _,key in sorted(c)]+[v]
            for i,j in zip(seq,seq[1:]):
                extra[i].append((j,k))
                if r['one_way']=='no':extra[j].append((i,k))
        best={src:0}
        prev={}
        heap=[(0,src)]
        while heap:
            d,i=heappop(heap)
            if d!=best[i]:continue
            if i==dst:break
            arcs=[(j,k) for j,k in self.graph.get(i,[]) if k not in cuts]+extra[i]
            for j,k in arcs:
                candidate=d+math.dist(xy[i],xy[j])
                if candidate<best.get(j,math.inf):
                    best[j]=candidate
                    prev[j]=i,k
                    heappush(heap,(candidate,j))
        if dst not in prev:raise ValueError('No directed route. Choose another pin.')
        arcs=[]
        node=dst
        while node!=src:
            parent,k=prev[node]
            arcs.append((xy[parent],xy[node],self.edges[k][2]))
            node=parent
        arcs.reverse()
        track=lane_track(arcs)
        track.cost_m=best[dst]
        track.road_ids=[r['id'] for i,(_,_,r) in enumerate(arcs) if i==0 or arcs[i-1][2]!=r]
        return track

def lane_track(arcs):
    # Offset to the left in UE coordinates, then round junctions for Chaos steering.
    normals=[]
    for a,b,r in arcs:
        length=math.dist(a,b)
        shift=0 if r['one_way']=='yes' else min(1.75,max(0,r['width_m']/2-1.75),r['width_m']/4)
        normals.append(((b[1]-a[1])/length,(a[0]-b[0])/length,shift))
    centres=[a for a,b,r in arcs]+[arcs[-1][1]]
    knots=[]
    for i,p in enumerate(centres):
        x,y,w=normals[max(i-1,0)]
        u,v,z=normals[min(i,len(normals)-1)]
        factor=min(1.5,1/max(.25,1+x*u+y*v))
        # Shift towards the outside of the bend before rounding an inside turn.
        if x*v-y*u<0:
            factor*=1-.68*min(1,1-x*u-y*v)
        knots.append((p[0]+factor*(x*w+u*z),p[1]+factor*(y*w+v*z)))
    out=[knots[0]]
    for a,b,c in zip(knots,knots[1:],knots[2:]):
        ab,bc=math.dist(a,b),math.dist(b,c)
        if min(ab,bc)<.01:continue
        trim=min(5.8,.45*ab,.45*bc)
        l,r=mix(b,a,trim/ab),mix(b,c,trim/bc)
        for j in range(13):
            t=j/12
            out.append(mix(mix(l,b,t),mix(b,r,t),t))
    out.append(knots[-1])
    dense=[out[0]]
    for a,b in zip(out,out[1:]):
        n=max(1,math.ceil(math.dist(a,b)/.85))
        dense.extend(mix(a,b,j/n) for j in range(1,n+1))
    return Track([(100*x,100*y) for x,y in dense])
