"""Run directly with Python. No Unreal runtime or model required."""
import sys,math,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Plugins/KhadeBazarDrive/Content/Python'))
from city_router import Router,mix,project

class RoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=Router()

    def test_every_road(self):
        seen=set()
        for u,v,r in self.r.edges:
            a,b=self.r.xy[u],self.r.xy[v]
            if math.dist(a,b)<5:continue
            x,y=self.r.snap(mix(a,b,.15)),self.r.snap(mix(a,b,.85))
            self.assertAlmostEqual(self.r.route(x,y).cost_m,.7*math.dist(a,b))
            if r['one_way']=='no':
                self.assertAlmostEqual(self.r.route(y,x).cost_m,.7*math.dist(a,b))
            else:
                try:back=self.r.route(y,x)
                except ValueError:continue
                self.assertGreater(back.cost_m,.7*math.dist(a,b)+.01)
            seen.add(r['id'])
        self.assertGreater(len(seen),150)

    def test_same(self):
        a=self.r.snap((0,0))
        with self.assertRaises(ValueError):self.r.route(a,a)

    def test_raviwar_alignment(self):
        r=self.r
        path=r.route(r.snap((209.705,80.511)),r.snap((-137.67,-380.65)))
        segments=[(a,b,road['width_m']/2) for road in r.roads if road['id'] in path.road_ids
                  for a,b in zip(road['points_m'],road['points_m'][1:])]
        for x,y in path.points:
            self.assertTrue(any(project((x/100,y/100),a,b)[0]<width for a,b,width in segments))

    def test_multi(self):
        path=self.r.route(self.r.snap((210,80)),self.r.snap((95,175)))
        self.assertEqual(path.road_ids,['154099303_0','200702486_0'])
        self.assertTrue(220<path.length/100<240)

if __name__=='__main__':unittest.main()
