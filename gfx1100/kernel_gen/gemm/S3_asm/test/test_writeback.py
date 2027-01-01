"""Replay an independent, padded output tile from actual emitted operands."""

import pytest

from asm_opt.core import read
from asm_opt.depctr import validate
from asm_opt.frontend import parse
from asm_opt_plugin.mapping import mapping_for
from asm_opt_plugin.measure_core import stamp
from hardware import PROFILE_PATH, load_profile
from scheduler.search import pair_lds
from S3_asm import legacy_writeback
from S3_asm.lower import emit
from S3_asm.product import Product, admit, render
from S3_asm.product_isa import accumulator_base, addresses
from S3_asm.test.test_products import baseline


def replay(r, flat, acc, ldc):
    """Evaluate both lane halves of every wave at a nonzero TG origin."""
    code = flat.code[flat.labels[".Lconsume"]:]
    start = next(i for i, x in enumerate(code) if x.op == "s_lshl_b32" and "s31" in x.writes)
    seen = set()
    for tid in range(r.threads):
        wave, lane = divmod(tid, 32)
        row = r.bm + (wave // r.wn) * r.m * 16 + lane // 16
        col = r.bn + (wave % r.wn) * r.n * 16 + lane % 16
        regs = {"s3": wave * 32, "s15": ldc, "v6": 4 * (row * ldc + col)}
        pending = set()
        for x in code[start:]:
            assert not pending.intersection(x.writes)
            assert "v0" not in x.writes  # the independent timing log needs tid
            assert all(int(w[1:]) < acc for w in x.writes if w.startswith("v"))
            if x.text == "s_waitcnt_vscnt null, 0":
                pending.clear()
                continue
            if x.op in ("s_waitcnt_depctr", "s_endpgm"):
                continue
            _, dst, src, arg, *rest = x.text.replace(",", "").split()
            if x.op == "global_store_b32":
                pending.update(x.reads)
                cell, e = divmod(int(src[1:]) - acc, 8)
                m, n = divmod(cell, r.n)
                if r.pair_axis == "A":
                    m ^= wave % 2
                if r.pair_axis == "B":
                    n ^= wave % 2
                actual = regs[dst] + int(rest[0].split(":")[1])
                assert arg == "s[8:9]"
                assert actual == 4 * ((row + 16 * m + 2 * e) * ldc + col + 16 * n)
                assert actual not in seen
                seen.add(actual)
            else:
                a, b = (int(k) if k.isdigit() else regs[k] for k in (src, arg))
                regs[dst] = {
                    "s_and_b32": lambda: a & b,
                    "s_lshl_b32": lambda: a << b,
                    "s_sub_u32": lambda: a - b,
                    "s_mul_i32": lambda: a * b,
                    "v_add_nc_u32": lambda: a + b,
                }[x.op]()
        assert not pending
    assert len(seen) == r.bm * r.bn


@pytest.mark.parametrize("path,grid,repeats,pair", [
    ("", (1, 1), (2, 2), None),
    ("A", (1, 4), (4, 1), "A"),
    ("B", (4, 1), (1, 4), "B"),
    ("AB", (2, 2), (2, 3), None),
])
@pytest.mark.parametrize("force_wrap", [False, True])
def test_archived_independent_rows(path, grid, repeats, pair, force_wrap, tmp_path, monkeypatch):
    b = baseline(path, grid, repeats)
    if pair:
        assert pair_lds(b.pipe, load_profile(PROFILE_PATH)) == pair
    admit(b)
    previous = render(b, "s")
    b.cand["writeback_policy"] = "serial"
    assert render(b, "s") == previous
    if force_wrap:
        # Exercise a short final batch even when this allocation has room for all rows.
        monkeypatch.setattr(legacy_writeback, "batch_groups", lambda total, axis, acc: 3)
    from S3_asm.legacy_writeback import expected_choices
    b.cand["epilogue_choices"] = expected_choices(b.pipe)
    b.cand["writeback_policy"] = "independent_rows"
    r = Product(b)
    _, flat = emit(b, tmp_path)
    acc = accumulator_base(r, addresses(r)[1])
    before = parse(previous)
    assert [x.text for x in before.code[:before.labels[".Lconsume"]]] == [
        x.text for x in flat.code[:flat.labels[".Lconsume"]]
    ]
    groups = 8 * r.m // (2 if pair == "A" else 1)
    batch = legacy_writeback.batch_groups(8 * r.m, pair, acc)
    assert flat.source.count("s_waitcnt_vscnt") == (groups + batch - 1) // batch
    assert flat.source.count("global_store_b32") == 8 * r.m * r.n
    assert flat.source.count("s_waitcnt_vscnt") < previous.count("s_waitcnt_vscnt")
    replay(r, flat, acc, 2 * r.bn + 7)
    doc = read(tmp_path / "gemm_test.semantic.json")
    mapping = mapping_for(flat, b, doc)
    assert mapping.check(list(range(len(flat.code))))
    validate(parse(stamp(flat.source, 576, 768)), mandatory=True)


def test_unknown_policy_rejected_by_both_lowerings():
    b = baseline("")
    b.cand["writeback_policy"] = "unknown"
    for ext in ("s", "hip"):
        with pytest.raises(ValueError, match="writeback policy"):
            render(b, ext)


@pytest.mark.parametrize("extra", [
    {},
    dict(epilogue_choices=[dict(policy="independent_rows", eligible=False)]),
    dict(knowledge_review={}, epilogue_choices=[dict(policy="independent_rows", eligible=True)]),
])
def test_writeback_policy_is_not_a_new_baseline_option(extra):
    b = baseline("")
    b.cand.update(extra, writeback_policy="independent_rows")
    for ext in ("s", "hip"):
        with pytest.raises(ValueError, match="frozen historical choice"):
            render(b, ext)


def test_historical_address_pool_uses_only_dead_registers():
    for m in (2, 6, 4):
        for axis in (None, "A", "B"):
            for pool in (6, 7, 8, 13, 64):
                width = 2 if axis else 1
                rows = 2 if axis == "A" else 1
                batch = legacy_writeback.batch_groups(8*m, axis, pool)
                assert 6 + batch * width <= pool
                assert batch * rows <= 8*m
                assert 6 + (batch + 1) * width > pool or batch * rows == 8*m
    for args in ((3, "A", 16), (8, "C", 16), (0, None, 16), (8, "B", 8.5)):
        with pytest.raises(ValueError):
            legacy_writeback.batch_groups(*args)


def test_all_baselines_drain_vs_before_recycling_row_address():
    from S3_asm.generate import FAMILIES, StaticInput, render as generate
    from S3_asm.test.test_fragment import inputs

    cases = [inputs([2, 2], [2, 2], side) for side in ("", "A", "B")]
    cases += [baseline(side) for side in ("", "A", "B", "AB")]
    for slots, (bk, _, _, stagger) in FAMILIES.items():
        cases.append(StaticInput(dict(kernel_symbol="example", symbol="test"),
                                 dict(staged="AB", stagger=stagger), bk, slots))
    for b in cases:
        b.cand["knowledge_review"] = {}
        source = generate(b, "s")
        assert "addr_next_c" not in source
        pending = set()
        stores = drains = 0
        for x in parse(source).code:
            assert pending.isdisjoint(x.writes), (x.text, pending)
            if x.op == "global_store_b32":
                pending.update(x.reads)
                stores += 1
            if x.op == "s_waitcnt_vscnt":
                assert x.text == "s_waitcnt_vscnt null, 0" and pending
                pending.clear()
                drains += 1
        m, n = b.pipe.get("wave_repeat_mn", (3, 3))
        assert not pending and drains == 8*m and stores == 8*m*n


def test_historical_choice_cannot_forge_its_dead_vgpr_count():
    b = baseline("B")
    archive = legacy_writeback.expected_choices(b.pipe)
    archive[1]["address_vgprs"] += 1
    b.cand.update(epilogue_choices=archive, writeback_policy="independent_rows")
    with pytest.raises(ValueError, match="frozen historical choice"):
        render(b, "s")
