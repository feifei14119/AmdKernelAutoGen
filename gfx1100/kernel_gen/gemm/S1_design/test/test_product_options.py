"""Prove the control budget depends on supported axes, not a particular winner."""
from copy import deepcopy

import pytest

from knowledge_review import prepare
from hardware import PROFILE_PATH, load_profile
from scheduler.product_options import handoff, space


def options(waves, ldc, capacity=65536, distance=None):
    ir = dict(problem=dict(dtype="fp16", layout="rcr", m=waves*16, n=16, k=16, ld=[16, 16, ldc]),
              block_mnk=[waves*16, 16, 16], wave_repeat_mn=[1, 1], waves_per_tg=waves,
              wave_mn=[16, 16], rings={}, resources=dict(lds_bytes=0),
              phases=dict(epilogue=[dict(access=dict(payload_B=1024*waves))]))
    hw = dict(load_profile(PROFILE_PATH), lds_granule=256, lds_per_block=capacity, lds_per_wgp=65536)
    return space(ir, hw, prepare()["controls"], distance)


@pytest.mark.parametrize("ldc,widths", [(17, [4]), (18, [4, 8]), (20, [4, 8, 16])])
@pytest.mark.parametrize("waves", [1, 3, 12, 16])
def test_legal_geometry(ldc, widths, waves):
    table = options(waves, ldc)
    direct, *routes = table["outputs"]
    assert direct["stores_per_wave"] == 8
    assert sorted({r["width_B"] for r in routes}) == widths
    assert {r["layout"] for r in routes} == {"compact", "padded", "xor"}
    for row in routes:
        assert row["stores_per_wave"] == row["ds_reads_per_wave"] == 32 // row["width_B"]
        assert row["transfer_B"] == 2 * waves * 1024
        assert row["additional_lds_B"] == waves * (1280 if row["layout"] == "padded" else 1024)
        assert not row["excluded"]
    assert table["alternatives"] == (len(widths)*3+1)*4


@pytest.mark.parametrize("distance", [None, 1, 3])
def test_balanced_matched_controls(distance):
    rows = [dict(id=str(i), rank=i, product_space=options(w, 16, distance=distance),
                 active_workgroups=1) for i, w in enumerate([1, 2, 3])]
    if distance:
        for row in rows:
            row["inst_prefetch_distance"] = distance

    def materialize(parent, output, d):
        result = deepcopy(parent)
        result.update(id=f"{parent['id']}/{output}/{d}")
        if output:
            result["writeback"] = dict(output, kind=f"lds_store_b{8*output['width_B']}")
        if d:
            result["inst_prefetch_distance"] = d
        return result

    extra, pairs = handoff(rows, materialize)
    assert len(pairs) == len(extra)
    assert {p["axis"] for p in pairs.values()} >= {"layout", "width_B", "output"}
    entries = {r["id"]:r for r in rows+extra}
    for child, pair in pairs.items():
        axis = pair["axis"]
        if axis in ("layout", "width_B"):
            a, b = (entries[k]["writeback"] for k in (child, pair["parent"]))
            assert {k for k in ("width_B", "layout", "fragments_per_pass") if a[k] != b[k]} == {axis}
    if distance is None:
        assert any("writeback" in r and "inst_prefetch_distance" in r for r in extra)
    for row in rows:
        row["product_space"] = options(8, 16, capacity=4096, distance=distance)
    extra, pairs = handoff(rows, materialize)
    assert all("writeback" not in r for r in extra)
    assert len(extra) == (0 if distance else 3)


def test_only_certified_strict_separation_is_exclusion():
    from scheduler.writeback_cost import separated
    winner = dict(lower=6., upper=12., certified=True)
    slow = dict(lower=13., upper=19., certified=True)
    assert separated(slow, [winner])
    assert not separated(dict(slow, lower=12.), [winner])
    assert not separated(dict(slow, certified=False), [winner])
    assert not separated(slow, [dict(winner, certified=False)])


@pytest.mark.parametrize("width", [4, 8, 16])
@pytest.mark.parametrize("layout", ["compact", "padded", "xor"])
def test_stripe_short_tail_and_bijection(layout, width):
    from scheduler.writeback_cost import operations

    ops = operations(2, 3, 64, width, 4, layout)
    pitch = 80 if layout == "padded" else 64
    reference = set()
    occupied = {}
    done = set()
    for op in ops:
        assert set(op["after"]) <= done
        done.add(op["id"])
        if "addresses" not in op:
            continue
        for addr in op["addresses"]:
            assert addr % op["width_B"] == 0
            for byte in range(addr, addr+op["width_B"], 4):
                if op["kind"] == "global_write":
                    assert byte not in reference
                    reference.add(byte)
                else:
                    assert byte < 4*16*pitch and byte % pitch < 64
                    if op["kind"] == "lds_write":
                        assert byte not in occupied
                        occupied[byte] = True
                    else:
                        occupied.pop(byte)
    assert not occupied
    assert reference == {4*(row*64+col) for row in range(32) for col in range(48)}


@pytest.mark.parametrize("slots", [1, 2])
@pytest.mark.parametrize("width", [4, 8, 16])
@pytest.mark.parametrize("layout", ["compact", "xor", "padded"])
def test_store_ring(slots, width, layout):
    from scheduler.writeback_cost import operations
    from collections import Counter
    ops = operations(3, 3, 64, width, 4, layout, slots)
    serial = operations(3, 3, 64, width, 4, layout)
    def output(graph):
        return Counter(a for op in graph if op["kind"] == "global_write" for a in op["addresses"])
    assert output(ops) == output(serial)
    ancestors = {}
    readers = {}
    for op in ops:
        parents = set(op["after"])
        ancestors[op["id"]] = parents.union(*(ancestors[p] for p in parents))
        if "stripe" not in op:
            continue
        i = op["stripe"]
        assert op["tick"] == i + "WRS".index(op["stage"])
        if op["kind"] == "lds_read":
            readers.setdefault(i, set()).add(op["id"])
        if op["kind"] == "lds_write" and i >= slots:
            assert readers[i-slots] <= ancestors[op["id"]]
        if op["kind"] == "global_write":
            assert readers[i] <= ancestors[op["id"]]
    assert max(op.get("tick", 0) for op in ops) == len(readers)+1


@pytest.mark.parametrize("slots", [0, 1, 2])
def test_n16_ownership_and_b128_operations(slots):
    from gemm_pipeline import lds_writeback, replay_writeback
    from scheduler.writeback_cost import operations

    ir = dict(problem=dict(dtype="fp16", layout="rcr", m=32, n=48, k=16, ld=[16, 16, 48]),
              block_mnk=[32, 48, 16], wave_repeat_mn=[1, 3], waves_per_tg=2,
              wave_mn=[16, 48], rings={})
    wb = lds_writeback(ir, 16, 2, "compact", 16)
    assert wb == replay_writeback(ir, wb)
    for width, layout, permutation in [(8, "compact", 16), (16, "xor", 16), (16, "compact", 64)]:
        with pytest.raises(ValueError):
            lds_writeback(ir, width, 2, layout, permutation)
    ops = operations(1, 3, 48, 16, 2, "compact", slots, 16)
    for kind in ("lds_write", "lds_read", "global_write"):
        transfers = [op for op in ops if op["kind"] == kind]
        assert len(transfers) == 6
        assert all(op["width_B"] == 16 for op in transfers)
    writes = [op["addresses"] for op in ops if op["kind"] == "lds_write"]
    for lane in range(32):
        for e in range(8):
            n = 2*e + lane//16
            col = n//2 + 8*(n % 2)
            assert writes[e//4][lane] + 4*(e % 4) == 64*(lane % 16) + 4*col


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_n16_freezes_best_legal_ring(limit):
    from scheduler.product_options import plan_n16
    from scheduler.writeback_cost import selected
    ir = dict(problem=dict(dtype="fp16", layout="rcr", m=32, n=48, k=16, ld=[16, 16, 48]),
              block_mnk=[32, 48, 16], wave_repeat_mn=[1, 3], waves_per_tg=2,
              wave_mn=[16, 48], rings={})
    hw = dict(load_profile(PROFILE_PATH), lds_per_block=2048*limit)
    choices = plan_n16(ir, hw, 16, [1, 2])
    assert {x["capacity"] for x in choices if not x["slots"]} == set(range(1, limit+1))
    assert selected(ir, hw)["estimate"] == min(x["cycles"] for x in choices if x["slots"])
    wb = ir["writeback"]
    assert wb["scratch_B"] <= hw["lds_per_block"]
    ring = wb["pipeline"]
    assert ring["batch"] * ring["slots"] == wb["fragments_per_pass"]
    assert ring["stripes"] >= 2


def test_output_budget_independent_of_input(monkeypatch):
    from scheduler import product_options, writeback_cost
    ir = dict(problem=dict(dtype="fp16", layout="rcr", m=64, n=192, k=16, ld=[16, 16, 192]),
              block_mnk=[64, 192, 16], wave_repeat_mn=[4, 3], waves_per_tg=4,
              wave_mn=[64, 48], rings={})
    hw = dict(load_profile(PROFILE_PATH), lds_per_block=65536, lds_per_wgp=65536)
    # Force the largest legal double buffer to win, independent of today's predictor.
    monkeypatch.setattr(writeback_cost, "estimator", lambda ir, hw:
                        lambda width, capacity, layout, slots: {"estimate": 100 - capacity - slots})
    for input_bytes in (0, 8192, 65536):
        ir["resources"] = dict(input_lds_B=input_bytes, lds_bytes=input_bytes)
        choices = product_options.plan_n16(ir, hw, 16, [1, 2])
        assert {x["capacity"] for x in choices if x["slots"] == 2} == set(range(2, 13, 2))
        assert ir["writeback"]["scratch_B"] == 49152
    hw["lds_per_block"] = 32768
    ir["resources"] = dict(input_lds_B=8192, lds_bytes=8192)
    product_options.plan_n16(ir, hw, 16, [1, 2])
    assert ir["writeback"]["scratch_B"] == 32768


def test_global_copy_translation_preserves_n16_groups():
    from operand_profile import GLOBAL_POLICY, compress
    # Each owner advances eight rows. An odd stride would change P(n).
    hw = dict(global_addressing=GLOBAL_POLICY, vgpr_limit=256)
    ir = dict(block_mnk=[32, 32, 32], rings={"B": {}},
              writeback=dict(b_permute_at="global_copy"))
    layout = compress(ir, hw, 254, 4, 4, 32)
    assert layout["global_periods"] == {"B": 2}
    assert compress(ir, hw, 255, 4, 4, 32) == {}
    del ir["writeback"]
    assert compress(ir, hw, 255, 4, 4, 32)["global_periods"] == {"B": 1}
