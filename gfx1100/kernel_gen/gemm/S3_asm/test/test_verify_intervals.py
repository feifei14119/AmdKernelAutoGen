"""GPU-free checks for measured instruction boundaries and raw-clock replay."""

import pytest

from asm_opt.frontend import parse
from asm_opt.harness import ROCM
from asm_opt_plugin.core_worker import dual_clock
from S3_asm.lower import emit
from S3_asm.test.test_wide_writeback import wide
from S3_asm.test.test_products import baseline
from S3_asm import verify_intervals as iv


@pytest.mark.parametrize("lds", [False, True])
def test_instrumented_body_and_abi(lds, tmp_path):
    b = wide("AB", (2, 2), (2, 3), 8, 4, "xor") if lds else baseline("", (3, 4), (2, 2))
    if lds:
        b.pipe["inst_prefetch_distance"] = 1
    _, p = emit(b, tmp_path)
    name = b.cand["kernel_symbol"]
    for scope in iv.SCOPES:
        source, lo = iv.instrument(p.source, scope, 576, 768)
        timed = parse(source)
        assert timed.code[lo+2].text.startswith("s_getreg_b32 s40,")
        assert timed.code[lo+2+len(p.code)-1-lo].op == "s_waitcnt_vscnt"
        assert timed.code[len(p.code)+3].text.startswith("s_getreg_b32 s41,")
        assert [x.text for x in p.code[lo:-1]] == [x.text for x in timed.code[lo+3:len(p.code)+2]]
        if scope == "epilogue":
            assert lo == p.labels[".Lconsume"] + 2
        else:
            assert p.code[lo].op.startswith("s_load_")
        if (ROCM / "llvm/bin/clang").is_file():
            plain = iv.prepare_code_object(name, tmp_path / (name+".flat.s"), None, tmp_path / "verified")
            proof = iv.build(tmp_path, name, p.source, scope, 576, 768, plain["code_object_sha256"])
            assert proof["measured_instructions"] == len(p.code)-1-lo
    for reg in (38, 39, 40, 43, 47):
        edited = p.source.replace("    s_endpgm", f"    s_mov_b32 s{reg}, 1\n    s_endpgm")
        with pytest.raises(ValueError, match="SGPR collision"):
            iv.instrument(edited, "kernel", 576, 768)


def test_replay_wrap_and_raw_tampering():
    raw = "".join(f"0,131,0,{tg},0,{tg},0,1048570,94,10,100\n" for tg in range(iv.WGPS))
    point = dual_clock([100]*iv.WGPS, [10]*iv.WGPS, [2000], 100000, 128, 1., 4, 5000, waves=1)
    data = dict(seed=131, offset=3, envelope_ns=[2000], dispatch=[100], point=point, p50=100)
    cfg = dict(waves=1, rotation=dict(copies=4))
    assert iv.decode(raw, data, cfg, 131, 1) == ([100]*iv.WGPS, [100])
    for changed in (raw.replace("94,", "93,", 1), raw.replace(",1,0,1,", ",1,0,0,", 1),
                    raw[raw.index("\n")+1:]):
        with pytest.raises(ValueError):
            iv.decode(changed, data, cfg, 131, 1)


def test_uncertified_separation_reports_risk_not_rejection():
    def observation(lo, mid, hi, measured):
        bound = dict(lower=lo, estimate=mid, upper=hi, certified=False)
        return iv.evaluate(bound, [100], [measured], "kernel", dict(m=3, n=7, k=4))
    rows = dict(a=dict(kernel=observation(1, 3, 4, 7)), b=dict(kernel=observation(6, 7, 8, 5)))
    result = iv.compare(rows, "kernel", dict(a=[{}], b=[{}]))
    assert result["predicted"] == ["a", "b"] and result["observed"] == ["b", "a"]
    assert result["covered"] == 0 and result["mae"] == 3
    assert result["pairs"][0]["potential_false_prune"] == "b"
    assert result["pairs"][0]["certified_false_prune"] is None


def test_clock_entry_uses_release_semantics_not_local_label(tmp_path):
    b = baseline("", (2, 1), (2, 2))
    _, p = emit(b, tmp_path)
    source = p.source.replace(".Lconsume", ".Lother")
    for scope in iv.SCOPES:
        text, lo = iv.instrument(source, scope, 576, 768)
        assert text == iv.instrument(p.source, scope, 576, 768)[0].replace(".Lconsume", ".Lother")
        assert lo == (p.labels[".Lconsume"] + 2 if scope == "epilogue" else 1)
    unsafe = source.replace("s_waitcnt vmcnt(0) lgkmcnt(0)", "s_waitcnt vmcnt(1) lgkmcnt(0)")
    with pytest.raises(ValueError, match="release"):
        iv.instrument(unsafe, "epilogue", 576, 768)
