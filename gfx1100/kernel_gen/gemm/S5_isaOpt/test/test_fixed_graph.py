"""Fixed graph runs require an unambiguous workload and timing evidence."""
import unittest

from S5_isaOpt.fixed import FixedSpace, Space, check_problem, ranked


class FixedGraph(unittest.TestCase):
    def setUp(self):
        self.p = dict(m=256, n=512, k=768, dtype="bf16", layout="rrr", padding=[0, 0, 0])
        self.c = dict(symbol="test", problem=self.p, launch_contract=dict(shape="full_tiles"),
                      frozen_ir=dict(writeback=dict(n_permutation=16)))
        self.plan = dict(problem=self.p, objective="kernel", constraints=dict(mode="fixed"),
                         output_type="fp32", validation_order=["test"], candidates=[self.c])

    def test_separate_objectives(self):
        self.assertEqual((Space.objective, FixedSpace.objective), ("steady", "kernel"))
        self.assertEqual(check_problem(self.plan), self.p)
        for change in (dict(objective="steady"), dict(output_type="fp16"),
                       dict(validation_order=["test", "test"]), dict(constraints=dict(mode="peak"))):
            with self.assertRaises(ValueError):
                check_problem(self.plan | change)

    def test_reject_wrong_abi(self):
        for change in (dict(problem=self.p | dict(n=256)), dict(frozen_ir=dict(pre_shuffle=True)),
                       dict(frozen_ir=dict(writeback=dict(n_permutation=1))),
                       dict(launch_contract=dict(shape="partial"))):
            with self.assertRaises(ValueError):
                check_problem(self.plan | dict(candidates=[self.c | change]))

    def test_whole_seconds_and_ties(self):
        arms = dict(a=dict(median_us=2), b=dict(median_us=2), c=dict(median_us=1))
        self.assertEqual(ranked(arms, ["a", "b"]), "a")
        self.assertEqual(ranked(arms, list(arms)), "c")
        for value in [float("nan"), float("inf"), 0, -1]:
            arms["b"]["median_us"] = value
            with self.assertRaises(ValueError):
                ranked(arms, list(arms))
