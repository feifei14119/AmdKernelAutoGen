"""Exercise terminal-store proofs with unrelated register files and DAGs."""
import json
import subprocess
import sys

import pytest

from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from S5_isaOpt.writeback import candidates, replay

VS = "s_waitcnt_vscnt null, 0"
RELEASE = "s_waitcnt vmcnt(0) lgkmcnt(0)"


def program(*body, scratch=()):
    init = [f"v_mov_b32 {reg}, 0" for reg in scratch]
    return "\n".join([MODE2, *init, RELEASE, DRAIN, *body, VS, "s_endpgm", ""])


def chain(address, n, scratch):
    code = []
    for i in range(n):
        if i:
            code.extend([VS, f"v_add_nc_u32 {address}, s20, {address}", DRAIN])
        code.append(f"global_store_b32 {address}, v{70+i}, s[4:5] offset:16")
    return program(*code, scratch=scratch)


def interpreted(text):
    """Concrete replay independent of the transformation's SSA proof."""
    values = {f"v{i}": 19 * i for i in range(256)}
    values["s20"] = 64
    seen, busy = [], set()
    for x in parse(text).code:
        if x.op == "s_waitcnt_vscnt":
            busy.clear()
        elif x.op == "v_add_nc_u32":
            _, dst, a, b = x.text.replace(",", "").split()
            assert dst not in busy
            values[dst] = values[a] + values[b]
        elif x.memory == "global:W":
            _, addr, src, _, off = x.text.replace(",", "").split()
            seen.append((values[addr] + int(off.split(":")[1]), values[src]))
            busy.update(x.reads)
    assert not busy
    return seen


@pytest.mark.parametrize("addr,rows,free", [
    ("v20", 5, ["v117"]), ("v1", 3, ["v3", "v33"]),
    ("v62", 9, ["v27", "v8", "v17"]), ("v30", 7, ["v12", "v210", "v11", "v9", "v24", "v45"]),
])
def test_reuse_after_drain_only(addr, rows, free):
    source = chain(addr, rows, free)
    results = candidates(source, exclusive_output=True)
    assert results
    for text, proof in results:
        assert interpreted(text) == interpreted(source)
        assert text.count(VS) == proof["drains"] < rows
        assert proof["stores"] == rows
        assert proof["first_changed"] >= proof["start"]
        assert all(r[2] in free for r in proof["renamed"])
        assert replay(source, json.loads(json.dumps(proof)), exclusive_output=True) == text


def test_conflicting_versions_and_unrelated_payloads():
    source = program(
        "global_store_b64 v33, v[20:21], s[10:11]", VS,
        "v_xor_b32 v33, 16, v33",
        "v_lshlrev_b32 v41, 1, v33", DRAIN,
        "global_store_b32 v41, v16, s[14:15] offset:12", VS,
        "v_add_nc_u32 v33, s22, v41", DRAIN,
        "global_store_b128 v33, v[28:31], s[10:11]",
        scratch=["v3", "v7", "v20", "v28"],
    )
    text, proof = candidates(source, reserved=("v3",), exclusive_output=True, limit=1)[0]
    assert proof["drains"] == 1
    assert "v_xor_b32 v7, 16, v33" in text
    assert "v_lshlrev_b32 v41, 1, v7" in text
    assert "global_store_b128 v7, v[28:31]" in text
    assert text.endswith(VS + "\ns_endpgm\n")


def test_no_address_update_needs_no_scratch():
    source = program("global_store_b32 v90, v8, s[0:1]", VS,
                     "global_store_b32 v92, v17, s[0:1]")
    text, proof = candidates(source, exclusive_output=True)[0]
    assert not proof["renamed"] and text.count(VS) == 1
    assert text.index("v90") < text.index("v92")


def test_require_explicit_owner_and_scratch_proof():
    source = chain("v23", 4, ["v66"])
    assert not candidates(source)
    assert not candidates(source, reserved=["v66"], exclusive_output=True)
    assert not candidates(source, reserved=["v23"], exclusive_output=True)
    assert not candidates(source, exclusive_output=True, limit=0)
    _, proof = candidates(source, exclusive_output=True, limit=1)[0]
    with pytest.raises(ValueError):
        replay(source, proof)
    for bad in (dict(proof, renamed=[]), dict(proof, source_sha256=""), dict(proof, width=0)):
        with pytest.raises(ValueError):
            replay(source, bad, exclusive_output=True)
    with pytest.raises(ValueError):
        replay(source.replace("s20", "s24"), proof, exclusive_output=True)


@pytest.mark.parametrize("old,new", [
    (RELEASE, DRAIN + "\nglobal_load_b32 v66, v5, s[4:5]\ns_waitcnt vmcnt(1) lgkmcnt(0)"),
    (VS, "s_waitcnt_vscnt null, 1"),
    (VS, VS + "\nnext_block:"),
    (VS, "s_barrier"),
    (VS, VS + "\ns_mov_b32 exec_lo, 0"),
    (VS, VS + "\nv_mov_b32 v70, v9"),
    (VS, VS + "\nv_mov_b32 v71, v9"),
    (VS, VS + "\nglobal_load_b32 v45, v23, s[4:5]"),
    (VS, VS + "\ns_waitcnt_depctr depctr_va_vdst(1)"),
    (VS, VS + "\nunknown_vop v10"),
    ("global_store_b32", "global_atomic_add"),
    (VS + "\ns_endpgm", "s_endpgm"),
])
def test_reject_incomplete_or_opaque_streams(old, new):
    source = chain("v23", 3, ["v66"]).replace(old, new, 1)
    assert not candidates(source, exclusive_output=True)


def test_cross_process_replay():
    source = chain("v19", 6, ["v23", "v63"])
    text, proof = candidates(source, exclusive_output=True)[0]
    check = """import sys,json
sys.path[:0] = json.loads(sys.argv[1])
from S5_isaOpt.writeback import replay
source,proof=json.load(sys.stdin)
sys.stdout.write(replay(source, proof, exclusive_output=True))
"""
    assert subprocess.check_output(
        [sys.executable, "-B", "-c", check, json.dumps(sys.path)],
        text=True, input=json.dumps([source, proof])) == text


def test_one_unreleased_predecessor_blocks_borrowing():
    source = chain("v23", 4, ["v66"])
    entry = DRAIN + "\nglobal_load_b32 v66, v5, s[4:5]\ns_cbranch_scc1 .Lalternate\n"
    join = "\ns_branch .Ljoin\n.Lalternate:\n{}\n.Ljoin:"
    for alternate, ok in [(RELEASE, True), ("s_waitcnt vmcnt(1)", False)]:
        text = source.replace(RELEASE, entry + RELEASE + join.format(alternate))
        assert bool(candidates(text, exclusive_output=True)) == ok


@pytest.mark.parametrize("path,grid,repeats,paired", [
    ("", (1, 1), (2, 2), False),
    ("A", (1, 4), (4, 1), True),
    ("B", (4, 1), (1, 4), True),
    ("AB", (2, 2), (2, 3), False),
    ("", (3, 4), (2, 3), False),
])
def test_frozen_wave_ownership(path, grid, repeats, paired, tmp_path):
    from S3_asm.lower import emit
    from S3_asm.product import Product, admit
    from S3_asm.product_isa import accumulator_base, addresses
    from S3_asm.test.test_products import baseline
    from S3_asm.test.test_writeback import replay as replay_coordinates
    from hardware import PROFILE_PATH, load_profile
    from scheduler.search import pair_lds

    b = baseline(path, grid, repeats)
    if paired:
        assert pair_lds(b.pipe, load_profile(PROFILE_PATH)) == path
    r = Product(admit(b))
    _, flat = emit(b, tmp_path)
    schedules = candidates(flat.source, reserved=("v0",), exclusive_output=True)
    assert schedules
    for text, proof in schedules:
        assert replay(flat.source, proof, exclusive_output=True) == text
        acc = accumulator_base(r, addresses(r)[1])
        replay_coordinates(r, parse(text), acc, 2 * r.bn + 7)


@pytest.mark.parametrize("path,grid,repeats,capacity,width,layout", [
    ("", (1, 2), (3, 3), 2, 16, "compact"),
    ("A", (1, 4), (4, 1), 3, 8, "padded"),
    ("B", (4, 1), (1, 4), 1, 4, "xor"),
])
def test_local_writeback_search(path, grid, repeats, capacity, width, layout, tmp_path):
    from asm_opt.core import digest
    from S3_asm.lower import emit
    from S3_asm.test.test_wide_writeback import wide
    from S5_isaOpt.writeback import search

    b = wide(path, grid, repeats, group=capacity, width=width, layout=layout)
    _, flat = emit(b, tmp_path)
    source = flat.source
    assert not search(source)[0]
    jobs, report = search(source, reserved=("v0",), limit=2, exclusive_output=True,
                          waves=grid[0]*grid[1])
    assert len(jobs) == 2 and report["pruned"] > 0
    assert report["preschedule_sha256"] == digest(jobs[0][0].encode())
    assert report["generated"] == len(jobs) + report["pruned"]
    assert report["waves"] == grid[0]*grid[1]
    for text, proof in jobs:
        assert replay(source, proof, exclusive_output=True) == text
        assert parse(text).code[:proof["start"]] == parse(source).code[:proof["start"]]
        assert proof["local"] and all(reg != "v0" for _, _, reg in proof["renamed"])
        with pytest.raises(ValueError):
            replay(source, dict(proof, graph_sha256="tampered"), exclusive_output=True)
