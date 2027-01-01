"""Non-matrix negative and positive tests for joint VA retirement."""

import functools
import operator
from copy import deepcopy

import pytest

from asm_opt.analysis import cfg, liveness
from asm_opt.depctr import DRAIN, MODE2, validate
from asm_opt.frontend import parse
from asm_opt.micro import coloring, rotation

READ = "ds_load_b32 v5, v0"
USE = "v_mul_f32 v7, v5, v1"
WAIT = "s_waitcnt lgkmcnt(0)"
GROUP = [DRAIN, READ, WAIT, USE]


def make(*, prefix=(), tail=(), rows=4):
    # Fill the file without offering an unused register. v6 has an actual
    # completed input version outside the loop and can be borrowed inside.
    before = [
        MODE2,
        *[f"v_mov_b32 v{i}, v1" for i in range(3, 256) if i not in (5, 6)],
        DRAIN,
        "global_load_b32 v6, v0, s[2:3]",
        "s_waitcnt vmcnt(0)",
        "v_mov_b32 v7, v6",
        DRAIN,
        *prefix,
    ]
    text = "\n".join(
        [
            *before,
            ".body:",
            *(GROUP * rows),
            "s_cbranch_scc0 .body",
            *tail,
            DRAIN,
            "s_endpgm",
            ".amdhsa_next_free_vgpr 256",
        ]
    )
    p = parse(text)
    start = p.labels[".body"]
    scopes = [list(range(i, i + 4)) for i in range(start, start + 4 * rows, 4)]
    ids = functools.reduce(operator.iadd, scopes, [])
    return p, [{"positions": ids}], {"allowed": set(ids), "scopes": scopes}


def test_ring_cuts_and_dead_slot():
    p, loops, args = make()
    assert not rotation._pool(p, liveness(p.code, cfg(p)[0]))[1]
    results = list(coloring.variants(p, loops, **args))
    assert results
    for _, q, proof in results:
        validate(q, mandatory=True)
        changed = sorted(map(int, proof["depctr"]["limits"]))
        assert len(changed) == 2 and len(q.code) == len(p.code)
        assert "ds_load_b32 v6, v0" in q.source
        assert q.labels == p.labels and cfg(q) == cfg(p)
        assert all(
            q.code[i].text == p.code[i].text
            for i in range(len(p.code))
            if i not in args["allowed"]
        )
        runs = proof["allocation"]["batch"]
        replayed, record = coloring.replay(p, loops, runs, changed, **args)
        assert replayed.source == q.source and record == proof
        with pytest.raises(ValueError):
            coloring.replay(p, loops, runs, [s[0] for s in args["scopes"]], **args)
        with pytest.raises(ValueError):
            coloring.replay(
                p,
                loops,
                runs,
                changed,
                **dict(args, allowed=args["allowed"] - {changed[0]}),
            )
        for key, value in [
            ("sites", runs[0]["sites"][:1]),
            ("target", 0),
            ("target", 7),
        ]:
            bad = deepcopy(runs)
            bad[0][key] = value
            with pytest.raises(ValueError):
                coloring.replay(p, loops, bad, changed, **args)


def test_exit_live_and_masked_inputs():
    p, loops, args = make(tail=[USE])
    _, segments = coloring.g.ranges(
        p, loops, args["allowed"], args["scopes"], include_fences=True
    )
    assert len(coloring.Network(p, segments).nodes) == 3
    for _, q, _ in coloring.variants(p, loops, **args):
        assert q.code[args["scopes"][-1][1]].text == READ
    p, loops, args = make(prefix=["s_mov_b32 exec_lo, 0"])
    assert not list(coloring.variants(p, loops, **args))


def test_pending_return_cannot_be_a_color():
    p, loops, args = make(
        prefix=["global_load_b32 v6, v0, s[2:3]"], tail=["s_waitcnt vmcnt(0)"]
    )
    assert not list(coloring.variants(p, loops, **args))
    group = args["scopes"][0]
    with pytest.raises(ValueError, match="pending transfer return"):
        coloring.replay(
            p,
            loops,
            [{"lo": 5, "width": 1, "target": 6, "sites": [group[1], group[3]]}],
            [group[0]],
            **args,
        )


def test_growth_is_explicit_and_budget_does_not_relax_proof():
    # No temporary location below v8, so widening the file is necessary.
    code = [
        MODE2,
        "v_mov_b32 v3, v1",
        "v_mov_b32 v4, v1",
        "v_mov_b32 v6, v1",
        DRAIN,
        READ,
        WAIT,
        USE,
        DRAIN,
        READ,
        WAIT,
        USE,
        DRAIN,
        "s_endpgm",
        ".amdhsa_next_free_vgpr 8",
        ".amdgpu_metadata",
        "    .vgpr_count: 8",
        ".end_amdgpu_metadata",
    ]
    p = parse("\n".join(code))
    scope = list(range(5, 13))
    loops = [{"positions": scope}]
    args = {"allowed": set(scope), "scopes": [scope]}
    assert not list(coloring.variants(p, loops, allow_growth=False, **args))
    assert not list(coloring.variants(p, loops, max_visits=0, **args))
    _, q, record = next(coloring.variants(p, loops, **args))
    assert record["allocation"]["after"] > 8 and record["depctr"]["limits"] == {
        "8": coloring.RELAXED
    }
    assert q.code[8].text == coloring.RELAXED
    assert not list(
        coloring.variants(
            parse(p.source.replace(".amdhsa_next_free_vgpr 8", "")), loops, **args
        )
    )
