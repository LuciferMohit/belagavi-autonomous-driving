"""Run with python RL/test_city_analyser.py. No model or training files needed."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from city_analyser import Analyser, EVENTS, inspect

def trip(i=0, **fields):
    row=dict.fromkeys(EVENTS,0)
    row.update(seed=100,index=i,arrived=True,judge=.8,judge_raw=.8,return_total=10,
               intervention=0,steps=70,progress_m=99.5,length_m=100)
    row.update(fields)
    return row

class Tests(unittest.TestCase):
    def test_bad_credit(self):
        for r in [trip(arrived=False,stalled=1),trip(avoided=1,hole_hit=1),
                  trip(intervention=1),trip(passed=1),trip(progress_m=30),
                  trip(judge=float("nan")),trip(steps=601)]:
            with self.assertRaises(ValueError):
                inspect([r],1)

    def test_missing(self):
        with self.assertRaises(ValueError):
            inspect([trip()],2)
        with self.assertRaises(ValueError):
            inspect([trip(),trip()],2)

    def test_repeated_regression(self):
        with TemporaryDirectory() as tmp:
            a=Analyser(Path(tmp),1)
            ev=[trip(i,passed=1,started_pass=1) for i in range(192)]
            ev[1]=trip(1,arrived=False,red=1,judge=-1,return_total=-10)
            for i in (1,2):
                a.check(i,[trip()],ev,1,.1,.01)
            with self.assertRaises(RuntimeError):
                a.check(3,[trip()],ev,1,.1,.01)

if __name__=="__main__":
    unittest.main()
