import unittest
from types import SimpleNamespace as Obj

from asm_opt_plugin.timing import timing_for


def example():
    key = ["work", 7, 0]
    other = ["work", 8, 0]
    bound = dict(period_tiles=1, period_cycles=10, repeats=2, services={"unit": 16},
                 edges=[dict(source=key, target=key, distance=3, lag=22)],
                 windows=[dict(id=key, earliest=1, latest=5, span=4)])
    calendar = dict(status="constructed", keys=[other, key], starts=[14, 2], period=20)
    cand = dict(model=dict(coreloop=dict(bound=bound)), assessment=dict(joint_service=calendar))
    return Obj(base=Obj(cand=cand, pipe=dict(tiles_per_round=2)),
               doc=dict(steps=[[0, 3], [3, 4], [4, 5], [5, 6]]),
               ops=[None, dict(event=key), dict(event=key), dict(event=other),
                    dict(event=key), dict(event=other)])


class DesignTimingTest(unittest.TestCase):
    def test_unroll(self):
        t = timing_for(example())
        self.assertEqual((t.period, t.target_ii, t.resources), (4, 10, {"unit": 8}))
        self.assertEqual([w.preferred for w in t.windows.values()], [2, 2, 14, 22, 34])
        self.assertEqual([(e.source, e.target, e.distance) for e in t.edges],
                         [(0, 3, 0), (1, 0, 1), (2, 1, 1), (3, 2, 1)])

    def test_distinct_steps(self):
        m = example()
        b = m.base.cand["model"]["coreloop"]["bound"]
        b.update(period_tiles=2, repeats=1, period_cycles=20)
        b["windows"].append(dict(id=m.ops[3]["event"], earliest=13, latest=14, span=5))
        t = timing_for(m)
        self.assertEqual((t.target_ii, t.windows[5].earliest, t.windows[5].span), (10, 33, 5))
        self.assertEqual(t.edges[0].distance, 1)

    def test_fallback(self):
        m = example()
        m.base.cand["assessment"]["joint_service"]["starts"][0] = 100
        t = timing_for(m)
        self.assertEqual((t.confidence, t.windows[1].preferred), ("bound", 3))
        del m.base.cand["model"]["coreloop"]["bound"]
        self.assertIsNone(timing_for(m))
