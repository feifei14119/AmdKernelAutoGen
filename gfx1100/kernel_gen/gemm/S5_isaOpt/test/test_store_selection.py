import pytest
from S5_isaOpt.store_selection import decide


def test_only_corroborated_writeback_changes_are_promoted():
    policy = dict(seed=1, method="paired_sign_v1", direction="lower", primary="core_sclk",
                  pair_order="balanced_random", family_alpha=.05, max_confirmations=1,
                  confirm_pairs=16, min_speedup_ratio=1.01, regression_ratio_floor=.99)
    def arm(cycles, ns, mhz=1000):
        return [dict(p50=cycles, point=dict(outer_ns=ns, khz=100000, effective_mhz=mhz))
                for _ in range(16)]
    names = ["serial", "trial"]
    base = arm(120, 120)
    for other in [arm(100, 120), arm(120, 100), arm(100, 100, 1300), arm(120, 120)]:
        assert decide(names, [base, other], policy)[0] == "serial"
    assert decide(names, [base, arm(100, 100)], policy)[0] == "trial"
    with pytest.raises(ValueError):
        decide(names, [base, base[:-1]], policy)


def test_incomplete_store_graph_cannot_publish(tmp_path, monkeypatch):
    from S5_isaOpt import writeback, store_selection
    from asm_opt.core import save
    best = dict(symbol="symbol", winner="winner")
    (tmp_path / "symbol").mkdir()
    (tmp_path / "symbol/winner.s").write_text("source")
    save(tmp_path / "writeback.json", dict(parent="winner", rows=[dict(id="serial", proof=None)]))
    def generate(source, *, reserved, exclusive_output):
        assert reserved == ("v0",) and exclusive_output
        return [("variant", dict(reserved=list(reserved)))]
    monkeypatch.setattr(writeback, "candidates", generate)
    with pytest.raises(ValueError, match="incomplete or changed"):
        store_selection.delivery(tmp_path, best, dict(store_graph=True))


def panel_fixture():
    from S5_isaOpt import workpoint
    cfg = dict(protocol=workpoint.SHORT_AUTO, blocks=16, policy=dict(
        seed=1, method="paired_sign_v1", direction="lower", primary="core_sclk",
        pair_order="balanced_random", family_alpha=.05, max_confirmations=1,
        confirm_pairs=16, min_speedup_ratio=1.01, regression_ratio_floor=.99))
    rows = [dict(id=k, rotation=dict(copies=4)) for k in ("serial", "serial", "trial")]
    def arm(cycles, ns, mhz):
        return [dict(p50=cycles, point=dict(outer_ns=ns, khz=100000, effective_mhz=mhz,
                                          gap_us=5000, warmed=128, copies=4, warm_ms=1.))
                for _ in range(16)]
    return cfg, rows, arm


def test_suffix_win_is_only_a_nomination():
    from S5_isaOpt.store_windows import select
    cfg, rows, arm = panel_fixture()
    base = arm(120, 120, 1000)
    panels = [dict(samples=[base, base, arm(60, 72, 833)]) for _ in range(2)]
    result, evidence = select(rows, panels, cfg, "epilogue")
    assert result == "trial"
    assert not evidence[0]["trials"][0]["comparison"]["comparable"]
    assert select(rows, panels, cfg, "kernel")[0] == "serial"
    panels[1]["samples"][-1] = arm(60, 120, 833)
    assert select(rows, panels, cfg, "epilogue")[0] == "serial"
    panels[1]["samples"][-1] = arm(120, 60, 833)
    assert select(rows, panels, cfg, "epilogue")[0] == "serial"


def test_whole_kernel_requires_aa_and_independent_paired_wins():
    from S5_isaOpt.store_windows import select
    cfg, rows, arm = panel_fixture()
    base = arm(120, 120, 1000)
    panels = [dict(samples=[base, base, arm(100, 100, 1000)]) for _ in range(2)]
    assert select(rows, panels, cfg, "kernel")[0] == "trial"
    panels[1]["samples"][1] = arm(140, 140, 1000)
    assert select(rows, panels, cfg, "kernel")[0] == "serial"
    panels[1]["samples"][1] = base
    panels[0]["samples"][-1] = arm(100, 120, 1000)
    assert select(rows, panels, cfg, "kernel")[0] == "serial"
    panels[1]["samples"][-1][0]["point"]["warmed"] = 256
    with pytest.raises(ValueError, match="minimum"):
        select(rows, panels, cfg, "kernel")
    with pytest.raises(ValueError, match="independent"):
        select(rows, panels[:1], cfg, "kernel")


def test_pilot_frozen_before_both_panels_and_cannot_be_reused():
    from S5_isaOpt.store_windows import _freeze
    cfg, rows, arm = panel_fixture()
    cfg.update(strategy="full", pilot_blocks=16, max_blocks=64, resolution=.005)
    pilot = [arm(120, 120, 1000), arm(120, 120, 1000)]
    for i in range(16):
        for group in pilot:
            group[i].update(seed=2*i+1, offset=i+2)
        pilot[1][i]["p50"] += (-1)**i * 10
    frozen = _freeze(rows, pilot, [], cfg)
    assert frozen["blocks"] == frozen["policy"]["confirm_pairs"] == cfg["max_blocks"]
    with pytest.raises(ValueError, match="reused"):
        _freeze(rows, pilot, [dict(samples=pilot)], cfg)
    with pytest.raises(ValueError, match="incomplete"):
        _freeze(rows, pilot[:1], [], cfg)
