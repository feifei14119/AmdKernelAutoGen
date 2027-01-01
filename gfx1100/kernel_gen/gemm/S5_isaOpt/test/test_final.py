import pytest
from S5_isaOpt.diagnostics.final_report import metrics


def test_bandwidth():
    profile = dict(mem_clock_MHz=1250, bus_bits=384, clock_MHz=2500)
    b = metrics(dict(cycles=10000), profile, 32000, 192)
    assert b["theoretical_GBs"] == 960
    assert b["request_bytes"] == 6144000
    assert b["request_GBs"] == 1536 and b["percent"] == pytest.approx(160)
    assert metrics(dict(cycles=10000), profile, None, 192)["percent"] is None


def test_att_events_keep_hardware_clock_separate():
    from S5_isaOpt.att_view import describe
    table = [[42, "v_wmma_f32_16x16x16_f16 v[0:7], v[8:15], v[16:23], v[0:7]"]]
    streams = [["wave", [[0, 1, 0, 1], [11, 7, 6, 1]]]]
    r = describe(table, streams)
    assert r["clock_reference"] is None and r["per_cycle_busy"] is None
    assert r["waves"][0]["events"][-1] == dict(
        opcode="v_wmma_f32_16x16x16_f16", issue_tick=17, source_line=42, stall_ticks=6, net_ticks=1)
    r = describe(table, streams, dict(cycles=80, peak_percent=80))
    assert r["clock_reference"]["ideal_equivalent_sclk"] == 64
    assert r["waves"][0]["last_issue_tick"] == 17
    with pytest.raises(ValueError):
        describe(table, [["bad", [[0, 1, 2, 1]]]])


def test_att_periods_preserve_wait_and_overlap():
    from S5_isaOpt.att_view import windows
    code = [[3, "s_waitcnt lgkmcnt(1)"], [4, "v_wmma_f32_16x16x16_f16"]]
    rows = [[0, 6, 5, 1], [6, 1, 0, 2], [8, 2, 1, 1], [10, 1, 0, 2]]
    period, = windows(code, rows)
    assert period["issues"] == [6] and period["span_ticks"] == 8
    assert period["waits"] == [dict(line=3, op="s_waitcnt", attempt=0, decoded_stall=5)]
    assert windows(code, rows[:2]) == []
    with pytest.raises(ValueError):
        windows(code, [rows[0], rows[0]])


def test_same_amount_before_and_after():
    from S5_isaOpt.att_sensitivity import variants
    source = "label:\n    s_waitcnt lgkmcnt(0)\n    s_endpgm\n"
    before, after = variants(source, 2, 16)
    for text in (before, after):
        assert text.count("s_nop 0") == 16
        assert text.replace("    s_nop 0\n", "") == source
    assert before.index("s_wait") > after.index("s_wait")
    with pytest.raises(ValueError):
        list(variants(source, 3, 1))


def test_queue_wait_and_period():
    from S5_isaOpt.att_service import coverage, estimate
    mode = "s_setreg_imm32_b32 hwreg(26, 0, 2), 2"
    matrix = "v_wmma_f32_16x16x16_f16 v[30:37], v[8:15], v[17:24], v[30:37]"
    table = [[1,mode], [2,matrix], [3,"s_waitcnt_depctr depctr_va_vdst(1)"],
             [4,"s_waitcnt_depctr depctr_va_vdst(0)"]]
    rows = [[0,1,0,i] for i in (2,2,3,4)]
    axis = dict(model="gfx11-padded-block-v1", estimated_rows=[[0,0],[1,1],[2,50],[51,82]])
    model = estimate(table, rows, axis)
    assert model["display"] and model["max_error"] == 0
    assert model["events"][1]["start"] == 32
    assert coverage(model["events"], 12, 74) == 52
    axis["estimated_rows"][-1][1] += 9
    assert not estimate(table,rows,axis)["display"]
    table[1][1] = matrix.replace("17:24","16:23")
    assert estimate(table,rows,axis) is None
    table[1][1] = matrix
    table[0][1] = mode[:-1]+"0"
    assert estimate(table,rows,axis) is None


def test_corrected_wait_overlap():
    from S5_isaOpt.att_view import diagnostics
    table = [[1, "v_wmma_a"], [2, "s_waitcnt lgkmcnt(0)"]]
    rows = [[0,1,0,1], [1,4,3,2], [4,1,0,1], [5,1,0,1]]
    axis = dict(estimated_rows=[[0,0],[1,21],[21,21],[22,22]])
    item = dict(begin=0, end=3)
    diagnostics(table, rows, axis, item, None)
    q = item["estimated_sclk"]
    assert q["span"] == 22 and q["max_issue_gap"] == 21
    assert q["wait_stall"] == 20 and q["wait_outside_service"] is None
    model = dict(display=True, events=[dict(start=-4,end=6),dict(start=16,end=30)])
    diagnostics(table, rows, axis, item, model)
    assert item["estimated_service_sclk"] == 12
    assert item["estimated_sclk"]["wait_outside_service"] == 10


def test_masked_global_loads_keep_trace_without_extrapolating_bytes():
    from asm_opt.frontend import parse
    from S5_isaOpt.diagnostics.final_report import uniform_request_bytes
    p = parse("s_cselect_b32 exec_lo, -1, 0\nglobal_load_b128 v[4:7], v0, s[2:3]\ns_endpgm")
    assert uniform_request_bytes(p, 0, {512}) is None
    assert uniform_request_bytes(p, 0, {0, 512}) is None
    assert uniform_request_bytes(p, 1, {512}) == 512
    with pytest.raises(ValueError, match="unequal"):
        uniform_request_bytes(p, 1, {0, 512})
