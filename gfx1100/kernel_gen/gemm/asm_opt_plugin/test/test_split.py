"""Independent of local plans, reports, ROCm and active results."""

from pathlib import Path
from types import SimpleNamespace
import unittest

from asm_opt.analysis import dependencies
from asm_opt.core import read
from asm_opt.frontend import parse
from asm_opt_plugin.mapping import Mapping
from asm_opt_plugin.semantics import check
from asm_opt_plugin.strategies import generate

DATA = Path(__file__).resolve().parent / "fixtures"


class Split(unittest.TestCase):
    def setUp(self):
        self.source = (DATA / "balanced.s").read_text()
        self.base = SimpleNamespace(
            pipe=read(DATA / "peak.pipeline.json"), slots=4, bk=32, cand={"lds": 49152}
        )

    def test_split_paths(self):
        m = Mapping(parse(self.source), self.base)
        cases = check(m, list(range(len(m.p.code))))
        self.assertEqual([x["tiles"] for x in cases], [*range(1, 9), 20])
        groups = [v for v in m.meta.values() if "split_offset" in v]
        self.assertEqual([len(v["ids"]) for v in groups], [6, 3] * 4)
        _, pool, _ = generate(m, dependencies(m.p, m.extra), 32)
        self.assertTrue(pool)
        for item in pool:
            q = parse(item["source"])
            for g in groups:
                for i in g["ids"]:
                    self.assertEqual(m.p.code[i].text, q.code[i].text)

    def test_reject_wrong_range_and_wrong_fragment(self):
        for bad in ("v_frag0, 5, 8", "v_frag0, 6, 8", "v_frag1, 6, 9"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Mapping(parse(self.source.replace("v_frag0, 6, 9", bad)), self.base)

    def test_one_tail_cannot_skip_suffix(self):
        src = self.source.replace("s_cbranch_scc0 .Lcomp0", "s_cbranch_scc0 .Lskip").replace(
            "compute_k16 v_frag0, 6, 9", "compute_k16 v_frag0, 6, 9\n.Lskip\\@:"
        )
        m = Mapping(parse(src), self.base)
        with self.assertRaises(ValueError):
            check(m, list(range(len(m.p.code))))

    def test_duplicate_accumulator(self):
        m = Mapping(parse(self.source), self.base)
        order = list(range(len(m.p.code)))
        g = next(g for g in m.meta.values() if "split_offset" in g)
        order[g["ids"][1]] = g["ids"][0]
        with self.assertRaisesRegex(ValueError, "duplicate accumulator"):
            check(m, order)


def test_publication_conflicts_follow_events_and_consumer_edges():
    from asm_opt_plugin.strategies import publication_conflicts

    publish = ("published", 7, 2)
    read = ("read_A", 7, 2)
    nodes = [("release", 7, 2), ("acc", 5, 3), publish, read]
    groups = [SimpleNamespace(name=n, ids=(n,)) for n in range(len(nodes))]
    m = SimpleNamespace(by_step={9: groups}, meta={i: {"node": n} for i, n in enumerate(nodes)},
                        design={read: {"after": [list(publish)]}})
    conflict, = publication_conflicts(m)
    assert conflict["step"] == 9 and conflict["barrier"] == 2
    m.design[read]["after"] = []
    assert not list(publication_conflicts(m))
    m.design[read]["after"] = [list(publish)]
    m.meta[1], m.meta[2] = m.meta[2], m.meta[1]
    assert not list(publication_conflicts(m))
