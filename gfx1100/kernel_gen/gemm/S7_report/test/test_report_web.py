"""The Web report must stay usable after discarding the Online workspace."""
import json
import shutil

import pytest

from S7_report.report_web import build


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) if isinstance(value, dict) else value)


def _batch(root, delivery):
    queue = ["s_primary", "s_winner"]
    candidates = []
    for i, symbol in enumerate(queue):
        name = "gemm_" + symbol
        candidate = dict(
            symbol=symbol, kernel_symbol=name, score_Tops=100,
            problem=dict(m=64, n=64, k=320, layout="rcr", dtype="fp16"),
            model=dict(resources=dict(assigned_tgs_per_wgp=[1, 1]),
                       coreloop_k=16, vgpr_est=128+i, lds_bytes=0),
            frozen_ir=dict(wave_mn=[32, 32], wave_grid_mn=[2, 2], block_mnk=[64, 64, 16],
                           waves_per_tg=4, rounds=20, prefetch_tiles=0, tiles_per_round=1,
                           staged="", fragment_depths=dict(A=[2], B=[1]), lds_slots=0),
        )
        candidates.append(candidate)
        folder = root / "baseline/candidates" / symbol
        _write(folder / "verification/flat.json", dict(compiled=dict(
            sgpr_count=32, vgpr_count=128+i, group_segment_fixed_size=0)))
        for suffix in (".s", ".flat.s"):
            _write(folder / "asm/kernels" / (name + suffix), name + suffix)
        _write(folder / "hip" / (name + ".hip"), name)
        graph = "plan.pipeline.html" if i == 0 else f"plan.{symbol}.pipeline.html"
        _write(root / "baseline/design" / graph, symbol)
    profile = dict(card="gfx1100", clock_MHz=2400, wgp=48, normal_sgpr_per_wave=106,
                   vgpr_limit=256, lds_per_block=65536)
    _write(root / "baseline/design/plan.json", dict(
        profile=profile, model_reference=dict(compute_Tops=120), output_type="fp32",
        candidates=candidates, validation_order=queue))
    _write(root / "search/summary.json", dict(winner="a", tested=42))
    _write(delivery / "summary.json", dict(symbol="s_winner", kernel="gemm_s_winner", winner="a"))
    _write(delivery / "manifest.json", dict(batch=root.name))
    _write(delivery / "wmma.json", dict(winner="a", overall=dict(percent=90), ideal_sclk=100))
    _write(delivery / "recommended.s",
           ".vgpr_count: 156\n.sgpr_count: 48\n.group_segment_fixed_size: 0\n")
    for name in ("wmma.html", "ttrace.html", "ttrace.json"):
        _write(delivery / name, name)


def test_portable_report(tmp_path):
    root, hardware, dest = tmp_path / "batch", tmp_path / "hardware", tmp_path / "report"
    _batch(root, hardware)
    build(root, hardware, dest)
    shutil.rmtree(root)
    shutil.rmtree(hardware)
    html = (dest / "index.html").read_text()
    data = json.loads(html.split('type="application/json">')[1].split("</script>")[0])
    assert data["registers"] == [48, 156, 0]
    assert data["tested"] == 42
    assert [c["compiled"][1] for c in data["candidates"]] == [128, 129]
    for c in data["candidates"]:
        folder = dest / "assets" / c["symbol"]
        assert (folder / "pipeline.html").read_text() == c["symbol"]
        for suffix in (".s", ".flat.s", ".hip"):
            assert not (folder / (c["kernel"] + suffix)).exists()
            assert (dest / "baseline" / (c["kernel"] + suffix)).exists() == (c["symbol"] == "s_winner")
    assert (dest / "ttrace/ttrace.html").is_file()
    assert not (dest / "ttrace.html").exists()


def test_mismatched_delivery(tmp_path):
    root, hardware = tmp_path / "batch", tmp_path / "hardware"
    _batch(root, hardware)
    _write(hardware / "manifest.json", dict(batch="another"))
    with pytest.raises(ValueError, match="different deliveries"):
        build(root, hardware, tmp_path / "report")


def test_per_candidate_knowledge_options(tmp_path):
    root, hardware, dest = tmp_path / "batch", tmp_path / "hardware", tmp_path / "report"
    _batch(root, hardware)
    path = root / "baseline/design/plan.json"
    plan = json.loads(path.read_text())
    first, second = plan["candidates"]
    first["assessment"] = dict(wave_pair_lds="no_lds")
    second["frozen_ir"].update(lds_pair_axis="B", inst_prefetch_distance=3)
    _write(path, plan)
    build(root, hardware, dest)
    html = (dest / "index.html").read_text()
    data = json.loads(html.split('type="application/json">')[1].split("</script>")[0])
    a, b = data["candidates"]
    assert a["pair_status"] == "no_lds" and a["pair"] is a["distance"] is None
    assert b["pair"] == "B" and b["distance"] == 3


def test_periodic_measurements_remain_in_search_evidence(tmp_path):
    root, hardware, dest = tmp_path / "batch", tmp_path / "hardware", tmp_path / "report"
    _batch(root, hardware)
    seed = dict(symbol="s_winner", selected=3, measured=2, target=80, baseline=120, best=99)
    _write(root / "search/summary.json", dict(winner="a", tested=42, periodic=[seed]))
    build(root, hardware, dest)
    html = (dest / "index.html").read_text()
    data = json.loads(html.split('type="application/json">')[1].split("</script>")[0])
    a, b = data["candidates"]
    assert "periodic" not in a and "periodic" not in b
    assert json.loads((root / "search/summary.json").read_text())["periodic"] == [seed]


def test_result_dispatch_uses_winner_events_not_core_window():
    from S7_report.data import _dispatch

    model = dict(useful_ops=12000000, logical_bytes=90000, dram_GBs=500)
    record = dict(winner="b", ids=["a", "b"], panels=[dict(samples=[
        [dict(envelope_ns=[9000])], [dict(envelope_ns=[2000, 4000, 3000])]])])
    summary = dict(winner="b", outer_ns=800)
    assert _dispatch(record, summary, model) == dict(ns=3000, rate=4, bandwidth=30, peak_bw=500)
    record["panels"] = []
    assert _dispatch(record, summary, model) is None
    with pytest.raises(ValueError, match="winner mismatch"):
        _dispatch(record, dict(winner="a"), model)


def test_result_host_bundle(tmp_path):
    import subprocess

    root, delivery, dest = tmp_path / "batch", tmp_path / "delivery", tmp_path / "report"
    _batch(root, delivery)
    path = root / "baseline/design/plan.json"
    plan = json.loads(path.read_text())
    winner = plan["candidates"][1]
    winner["problem"]["ld"] = [320, 320, 64]
    winner["launch_contract"] = dict(shape="full_tiles", tile=[64, 64, 16], ld_multiple=[8, 8, 1])
    _write(path, plan)
    _write(delivery / "ttrace.json", dict(att_code_object_sha256="abc"))
    _write(root / "search/winner.att.json", dict(
        kernel_symbol=winner["kernel_symbol"], code_object_sha256="abc",
        launch=dict(grid=1, threads=128, lds=0), att=dict(directory="winner-att-1")))
    with pytest.raises(ValueError, match="missing raw winner ATT"):
        build(root, delivery, tmp_path / "incomplete")
    _write(root / "search/winner-att-1/gpu/trace.att", "raw")
    raw = root / "search/winner-att-1"
    _write(raw / "gpu/kernel.out", "binary")
    _write(raw / "ui_output_agent_1/filenames.json", {})
    _write(raw / "summary.json", {})
    build(root, delivery, dest)
    for path in raw.rglob("*"):
        if path.is_file():
            assert (dest / "ttrace" / path.relative_to(raw)).read_bytes() == path.read_bytes()
    assert not (dest / "ttrace/trace.att").exists()
    bundle = dest / "fp16gemm_64_64_320"
    assert not list(dest.glob("*.s"))
    assert (bundle / "gemm_s_winner.s").read_bytes() == (delivery / "recommended.s").read_bytes()
    assert "preshuffle.inc" not in (bundle / "host.cpp").read_text()
    script = bundle / "run.sh"
    assert script.stat().st_mode & 0o111 and winner["kernel_symbol"] in script.read_text()
    subprocess.run(["bash", "-n", script], check=True)
    html = (dest / "index.html").read_text()
    assert html.split("<nav>")[1].split("</nav>")[0].count("<a ") == 3
    assert 'href="#bench"' in html
    assert 'href="#asm"' not in html and 'href="#preschedule"' not in html


@pytest.mark.parametrize("packed,suffix", [
    ("", ""), ("A", "_ASF"), ("B", "_BSF"), ("AB", "_ASF_BSF"),
])
def test_winner_path(packed, suffix):
    from S7_report.delivery import _winner_path

    path = _winner_path(dict(problem=dict(dtype="fp16", m=128, n=256, k=64),
                             kernel_symbol="gemm_fp16_auto_0123456789abcdef",
                             frozen_ir=dict(pre_shuffle=packed)))
    assert path.as_posix() == f"fp16gemm_128_256_64{suffix}/gemm_fp16_auto.s"


def test_render_portable_pages(tmp_path):
    from pathlib import Path
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js required to exercise the inline report script")
    root, delivery, dest = tmp_path / "batch", tmp_path / "delivery", tmp_path / "report"
    _batch(root, delivery)
    summary = delivery / "summary.json"
    _write(summary, dict(json.loads(summary.read_text()), rate=10, cycles=500, design_percent=80))
    build(root, delivery, dest)
    shutil.rmtree(root)
    shutil.rmtree(delivery)
    subprocess.run([node, Path(__file__).with_name("render.cjs").resolve()], cwd=dest, check=True)


@pytest.mark.parametrize("selected,ns", [("serial", 4000), ("trial2", 3000)])
def test_two_stage_metrics_use_final_kernel_and_selected_shape(tmp_path, selected, ns):
    from S5_isaOpt.stages import store_metrics

    root, hardware, dest = tmp_path / "batch", tmp_path / "hardware", tmp_path / "report"
    _batch(root, hardware)
    path = root / "baseline/design/plan.json"
    plan = json.loads(path.read_text())
    plan["candidates"][1]["model_reference"] = dict(
        compute_Tops=120, useful_ops=12000000, logical_bytes=90000, dram_GBs=500)
    _write(path, plan)
    doc = dict(schema="store-selection/2", parent="a", selected=selected, provisional="trial2",
               search=dict(generated=10, pruned=8), seconds=0.5,
               rows=[dict(id=k) for k in ["serial", "trial1", "trial2"]],
               panels=[dict(samples=[[dict(p50=x)] for x in (100, 110, 90, 80)])],
               kernel_ids=["serial", "serial", "trial2"],
               kernel_panels=[dict(samples=[[dict(envelope_ns=[x])] for x in (4000, 5000, 3000)])])
    _write(root / "search/writeback.json", doc)
    metrics = store_metrics(doc)
    for path in (hardware / "summary.json", root / "search/summary.json"):
        _write(path, dict(json.loads(path.read_text()), writeback=metrics))
    build(root, hardware, dest)
    html = (dest / "index.html").read_text()
    data = json.loads(html.split('type="application/json">')[1].split("</script>")[0])
    assert data["dispatch"] == dict(ns=ns, rate=12000/ns, bandwidth=90000/ns, peak_bw=500)
    assert data["writeback"]["tested"] == 2
    assert data["writeback"]["selected_cycles"] == (100 if selected == "serial" else 80)
    assert data["tested"] == 42
    _write(root / "search/writeback.json", dict(doc, selected="trial1"))
    with pytest.raises(ValueError, match="summary drift"):
        build(root, hardware, tmp_path / "tampered")


@pytest.mark.parametrize("packed,suffix", [
    ("", ""), ("A", "_ASF"), ("BD", "_BSF_DSF"), ("DAB", "_ASF_BSF_DSF"),
])
def test_archive_name(packed, suffix):
    from S7_report.report_web import archive_name
    row = dict(problem=[64, 128, 32], dtype="bf16", layout="crr", packed=packed)
    assert archive_name(row, "fp32") == "gemm_bf16fp32_64Mx128Nx32K_RCC" + suffix
