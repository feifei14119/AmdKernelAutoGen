import pytest
from S5_isaOpt import measure_core as mc


def test_groups():
    def row(i, family, cost, hint=0):
        return dict(
            symbol="p",
            stage="asm" if not i else "isa_opt",
            variant=i,
            source=f"{i}.s",
            parent=None if not i else 0,
            family=family,
            sclk_per_k=cost,
            clause=hint,
            control=1,
        )

    choices = [
        row(0, "baseline", 20),
        row(1, "dag", 25),
        row(2, "burst_a", 16),
        row(3, "burst_b", 15),
        row(4, "vmem_clause_8", 24, 8),
        row(5, "vmem_clause_63", 30, 16),
        row(6, "dag", 10),
    ]
    selected = {x["variant"]: x["roles"] for x in mc.select(choices)}
    assert selected == {
        0: ["asm"],
        6: ["recommendation", "isa"],
        3: ["burst"],
        5: ["longest_clause"],
        1: ["control"],
    }
    assert len(mc.select(choices, True)) == len(choices)
    with pytest.raises(ValueError):
        mc.select(choices[:1] + choices[2:])


@pytest.mark.parametrize("fragment", [True, False])
def test_window(fragment):
    inst = "    v_wmma_f32_16x16x16_f16 v[8:15], v[16:23], v[24:31], v[8:15]\n"
    consume = ".Lconsume:\n"
    src = (
        """    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail0
.Lperiod:
.Ltail0:
"""
        + (inst + consume if fragment else consume + inst)
        + """    s_waitcnt_vscnt null, 0
    s_endpgm
.amdhsa_next_free_sgpr 32
.amdgpu_metadata
.sgpr_count: 32
.end_amdgpu_metadata
"""
    )
    result = mc.stamp(src, 576, 768)
    large = mc.stamp(src.replace(".sgpr_count:", ".reqd_workgroup_size: [512, 1, 1]\n.sgpr_count:"), 576, 768)
    assert "s_mul_i32 s43, s2, 512" in large
    assert "s_lshl_b32 s39, s2, 20" in large
    assert "s_lshl_b32 s43, s2, 20" not in large
    assert result.index("s_getreg_b32 s40") < result.index(".Lperiod:")
    assert result.index("s_getreg_b32 s41") > max(result.index(consume), result.index(inst))
    with pytest.raises(ValueError):
        mc.stamp("    s_mov_b32 s42, 0\n" + src, 576, 768)


def test_peak():
    row = dict(m=576, n=768, k=640, grid=48, design=100, sclk_per_k=20)
    mc.metrics(row, [11520] * 48, 2482)
    assert row["peak_percent"] == 100
    assert row["nominal_tflops"] == pytest.approx(121.995264)
    assert row["sim_sclk"] == 12800


def test_portal(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "ROOT", tmp_path)
    out = tmp_path / "S5_isaOpt/out/isa_opt/series & test"
    out.mkdir(parents=True)
    page = out.parent / "index.html"
    page.write_text("<section>old</section>")
    mc.register(out, dict(winner=0, entries=[dict(m=576, n=768, k=640, grid=48, waves=4, peak_percent=80)]))
    assert "series%20%26%20test/winner.s" in page.read_text()
    assert page.read_text().endswith("<section>old</section>")


@pytest.mark.parametrize("m,n", [(576, 768), (768, 1024), (960, 768)])
def test_intervening_input_bytes(m, n):
    profile = dict(gl2_chip=6 << 20, mall_bytes=96 << 20)
    row = mc.rotation(m, n, profile)
    assert row["warmup"] >= row["copies"] > 1
    assert row["intervening_bytes"] == (row["copies"] - 1) * 2 * (m+n) * 640
    assert row["intervening_bytes"] > 2 * max(profile.values())


def test_sample_ring_gpu(tmp_path):
    """Optional hardware regression. Supply an independently validated flat CO pair."""
    import os
    import subprocess
    from pathlib import Path

    case = os.getenv("GEMM_TEST_RING_INPUT")
    if not case:
        pytest.skip("set GEMM_TEST_RING_INPUT to a one-row worker input file")
    case = Path(case).resolve()
    row = case.read_text().split()
    assert len(row) in (12, 13) and int(row[7]) > int(row[4]) >= 3
    if len(row) == 12:
        row.append("4")  # prior four-wave fixture
    source = Path(__file__).resolve().parents[2] / "asm_opt_plugin/measure_core.cpp"
    host = tmp_path / "host.cpp"
    exe = tmp_path / "host"
    hook = "auto &sample = *pending[i % copies];"
    code = source.read_text()
    assert code.count(hook) == 1
    host.write_text(code.replace(hook, hook + """
          if (i == 1 && getenv("INJECT_BAD_SLOT"))
            OK(hipMemset(sample.c, 0xff, 4));"""))
    subprocess.run([str(mc.ROCM / "bin/hipcc"), "-O3", "--offload-arch=gfx1100",
                    "-I", source.parent, host, "-o", exe], check=True)
    for inject in (False, True):
        env = os.environ.copy()
        env.pop("INJECT_BAD_SLOT", None)
        if inject:
            env["INJECT_BAD_SLOT"] = "1"
        result = subprocess.run([exe, "0", "0"], input=" ".join(row)+"\n", text=True,
                                cwd=case.parent, capture_output=True, env=env, timeout=60)
        if inject:
            slot = (int(row[9]) + 3) % int(row[4])
            assert result.returncode == 3 and f"slot={slot} " in result.stderr
            assert "DONE " not in result.stdout
        else:
            assert result.returncode == 0 and "DONE " in result.stdout, result.stderr


@pytest.mark.parametrize("waves", range(1, 17))
def test_offline_geometry(waves):
    p = dict(m=192, n=256, k=240, dtype="fp16", layout="rcr", ld=[240, 240, 256])
    ir = dict(block_mnk=[64, 128, 48], grid=6, waves_per_tg=waves)
    assert mc.geometry(p, ir)["tile"] == [64, 128, 48]
    assert mc.geometry(p, dict(ir, grid=7)) is None
    assert mc.geometry(p, dict(ir, waves_per_tg=17)) is None
    assert mc.geometry(p, dict(ir, block_mnk=[64, 128, 240])) is None
    assert mc.geometry(p, dict(ir, block_mnk=[64, 128, 64])) is None
    assert mc.geometry(dict(p, ld=[640, 640, 256]), ir) is None


def test_offline_mixed_launches(tmp_path):
    import gzip
    from S5_isaOpt.wmma import standalone
    rows = [dict(index=0, m=32, n=32, k=96, grid=2, waves=2),
            dict(index=1, m=64, n=64, k=160, grid=1, waves=16)]
    data = [f"{i},5,{r},{t},{w},{(t+r)<<10},{w%4},0,{800+w},{800+w}"
            for i in [1, 0] for r in range(2) for t in range(rows[i]["grid"])
            for w in range(rows[i]["waves"])]
    samples = {0: [], 1: []}
    mc.collect(rows, [1, 0], 5, 2, data, samples)
    assert samples == {0: [801]*4, 1: [815]*2}
    path = tmp_path / "sample.gz"
    with gzip.open(path, "wt") as f:
        f.write("header\n" + "\n".join(data))
    for row in rows:
        row.update(design=50, sclk_per_k=2, kernel="test")
        mc.metrics(row, samples[row["index"]], 2400)
        report = standalone(path, row, [5], 2)
        assert report["ideal_sclk"] == 2*row["m"]*row["n"]*row["k"]/(row["grid"]*1024)
        assert row["sim_sclk"] == row["k"]*2
        assert report["overall"]["percent"] == row["peak_percent"]
    for bad in [data[:-1], data + [data[0]], list(reversed(data))]:
        with pytest.raises(ValueError):
            mc.collect(rows, [1, 0], 5, 2, bad, samples)


@pytest.mark.parametrize("copies", [2, 3, 7, 64, 65, 100, 127, 128, 129, 192])
def test_standalone_complete_ring_receipt(copies):
    profile = dict(gl2_chip=1, mall_bytes=(copies-2)*8 or 1)
    rotation = mc.rotation(2, 2, profile, 2)
    assert rotation["copies"] == copies
    warm = rotation["warmup"]
    assert warm % copies == 0 and warm - copies < 128 <= warm
    row = dict(index=0, rotation=rotation)
    log = (f"index=0 copies={copies} warmup={warm} "
           f"intervening_AB={rotation['intervening_bytes']} stride=512\n"
           f"AUTO5 index=0 gap_us=5000 warmed={warm} copies={copies}\n")
    mc.verify_standalone(log, [row], [0])
    for bad in [log+log, log.replace("5000", "4999"), log.replace("AUTO5", "old"),
                log.replace("warmed="+str(warm), "warmed="+str(warm+copies)),
                log.replace("AUTO5 index=0", "AUTO5 index=1")]:
        with pytest.raises(ValueError):
            mc.verify_standalone(bad, [row], [0])
