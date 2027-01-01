"""No matrix ISA required for lifetime-aware wait scheduling."""

import itertools
import json
from copy import deepcopy

import pytest

from asm_opt.core import Edge
from asm_opt.frontend import parse
from asm_opt.micro import anchors, lead_cut
from asm_opt.test.test_alternation import BODY, READ, make
from asm_opt.test.test_rotation import make as pooled
from asm_opt.test.test_rotation import setup
from gpu_sim.fast import Model
from gpu_sim.profile import load


@pytest.mark.parametrize("fresh", [True, False])
def test_joint_replay_and_old_versions(fresh):
    p, loops = make(BODY)[:2] if fresh else pooled(setup())
    model = Model(load())
    rows = list(lead_cut.colored(p, loops, model, fifo=True))
    assert rows == list(lead_cut.colored(p, loops, model, fifo=True))
    name, q, z = next(r for r in rows if r[2].get("alternation", False) == fresh)
    assert name.startswith("anchors_color_")
    assert sorted(x.op for x in q.code) == sorted(x.op for x in p.code)
    assert (
        anchors.replay(parse(p.source), loops, json.loads(json.dumps(z))).source
        == q.source
    )
    assert not z.get("guards")
    corrupted = deepcopy(z)
    corrupted["allocation"]["batch"][0]["target"] = 1
    with pytest.raises(ValueError):
        anchors.replay(p, loops, corrupted)
    order = z["depctr"]["merged_order"]
    i, j = next((b, a) for a, b in itertools.pairwise(order) if a > b)
    with pytest.raises(ValueError, match="operator edge"):
        anchors.replay(p, loops, z, extra=[Edge(i, j, "Semantic", "must hold")])
    assert not list(lead_cut.colored(p, loops, model, deadline=0))
    assert not list(lead_cut.colored(p, loops, model, limit=0))
    assert not list(lead_cut.colored(p, loops, model, units={"matrix"}))
    assert len(list(lead_cut.colored(p, loops, model, limit=1))) <= 1


def test_full_version_is_required():
    model = Model(load())
    for body, tail in [(BODY, [READ]), (["s_mov_b32 exec_lo, 0", *BODY], [])]:
        p, loops, args = make(body, tail=tail)
        assert not list(lead_cut.colored(p, loops, model, **args))
    p, loops, args = make(BODY)
    args["scopes"] = [[1, 2, 3], [4, 5, 6]]
    assert not list(lead_cut.colored(p, loops, model, **args))
