import unittest
from dataclasses import replace

from asm_opt.timing import IssueWindow, TimingContract, TimingEdge


class TimingTest(unittest.TestCase):
    def test_identity_and_validation(self):
        w = IssueWindow(1, 2, 3, 0, 4)
        c = TimingContract(10, 3, {2: w, 9: w}, {"port": 7},
                           (TimingEdge(0, 1, 7, 1),), "bound", 2)
        self.assertEqual(c.digest, replace(c, windows={9: w, 2: w}).digest)
        self.assertNotEqual(c.digest, replace(c, target_ii=11).digest)
        for change in (dict(target_ii=float("inf")), dict(period=0), dict(event_count=1),
                       dict(resources={"port": -1}), dict(windows={2: w, 3: replace(w, span=7)})):
            with self.assertRaises(ValueError):
                replace(c, **change)
        with self.assertRaises(ValueError):
            replace(w, preferred=float("nan"))
