import gzip
import pytest
from asm_opt_plugin.core_worker import dual_clock
from S5_isaOpt import workpoint as wp
from S5_isaOpt.diagnostics.online_report import replay_samples


def obs(mhz, ns=4000):
    return dict(point=dict(effective_mhz=mhz, outer_ns=ns, khz=100000),
                mclk_after_hz=1200000000)


def test_clock_guards():
    a = [obs(2000)] * 16
    assert wp.comparable(a, a)
    assert not wp.comparable(a, [obs(1100)] * 16)
    assert not wp.comparable(a, [obs(1920)] * 8 + [obs(2080)] * 8)
    assert not wp.comparable(a, [dict(obs(2000), mclk_after_hz=800000000)] * 16)
    assert not wp.win(dict(verdict="WIN", comparable=True, outer=dict(verdict="LOSS")))
    assert not wp.win(dict(verdict="WIN", comparable=False))
    with pytest.raises(ValueError):
        wp.best_of([dict(eligible=False)])
    stable = dict(eligible=True, protocol=wp.PROTOCOL, effective_mhz=2000, rate=99)
    assert wp.best_of([stable, stable, dict(stable, effective_mhz=1000, rate=130)]) == stable


@pytest.mark.parametrize("mode",[wp.PROTOCOL, wp.SHORT_AUTO, wp.AUTO])
def test_raw_replay(tmp_path, mode):
    point = dual_clock([8000]*192, [400]*192, [9000], 100000, 3000, 42, 100)
    if mode == wp.AUTO:
        point = dual_clock([8000]*192,[400]*192,[9000],100000,3000,42,100,5000,settle=True)
        for key, value in (("warm_ms",39.99), ("gap_us",4999), ("warmed",2999), ("settle_ms",0)):
            with pytest.raises(ValueError):
                wp.verify_cadence(dict(point, **{key:value}), wp.AUTO)
    if mode == wp.SHORT_AUTO:
        point = dual_clock([8000]*192,[400]*192,[9000],100000,200,1.5,100,5000)
    assert point["outer_ns"] == 4000 and point["effective_mhz"] == 2000
    path = tmp_path / "example/panel0"
    path.mkdir(parents=True)
    sample = dict(envelope_ns=[9000], point=point, p50=8000, dispatch=[8000],
                  position=0, seed=7, offset=1)
    for ticks in (400, 0):
        with gzip.open(path / "0-0.csv.gz","wt") as f:
            for i in range(192):
                f.write(f"0,7,0,{i//4},{i%4},{i//4},{i%4},0,8000,{ticks},8000\n")
        args = tmp_path, "example", [dict(samples=[[sample]])], dict(protocol=mode, final_reps=1)
        if ticks:
            replay_samples(*args)
        else:
            with pytest.raises(ValueError):
                replay_samples(*args)


@pytest.mark.parametrize("warm,ms,khz,ticks", [
    (201,40,100000,400), (200,39,100000,400), (200,40,0,400),
    (200,40,100000,100), (200,40,100000,901+1)])
def test_bad_clocks(warm, ms, khz, ticks):
    with pytest.raises(ValueError):
        dual_clock([8000]*192,[ticks]*192,[9000],khz,warm,ms,100)


@pytest.mark.parametrize("warm,gap",[(200,4999),(100,5000),(300,5000),(200,None)])
def test_bad_auto_cadence(warm,gap):
    with pytest.raises(ValueError):
        dual_clock([8000]*192,[400]*192,[9000],100000,warm,2,100,gap)


def test_auto_mode(monkeypatch):
    monkeypatch.delenv("GFX1100_STANDARD_MHZ", raising=False)
    monkeypatch.delenv("GFX1100_CLOCK_POLICY", raising=False)
    assert wp.auto_requested()
    monkeypatch.setenv("GFX1100_CLOCK_POLICY", "manual")
    assert not wp.auto_requested()
    monkeypatch.setenv("GFX1100_STANDARD_MHZ", "1904,1249,601")
    with pytest.raises(ValueError):
        wp.auto_requested()
    monkeypatch.delenv("GFX1100_CLOCK_POLICY")
    assert not wp.auto_requested()


def test_mixed_band_ignores_rates_and_requires_pairwise_closeness():
    freqs = [1000, 1010, 1020, 1030, 1050, 1490, 1500, 1550, 1900, 2000, 2100]
    rows = [dict(protocol=wp.AUTO, effective_mhz=f, rate=f, eligible=True) for f in freqs]
    rows += [dict(rows[-1], eligible=False)] * 9
    assert wp.best_of(rows)["rate"] == 1550  # old archive uses the median band
    chosen = wp.comparable_finals(rows, wp.MIXED_BAND)
    assert [r["effective_mhz"] for r in chosen] == freqs[:5]
    assert all(wp.close(a["effective_mhz"], b["effective_mhz"]) for a in chosen for b in chosen)
    for row in rows:
        row["rate"] *= -1
    assert wp.comparable_finals(rows[::-1], wp.MIXED_BAND) == chosen[::-1]
    with pytest.raises(ValueError):
        wp.best_of(rows, "unknown")


def test_mixed_band_tie_breaks_by_spread():
    rows = [dict(protocol=wp.AUTO, effective_mhz=f, rate=1) for f in (1000,1040,1700,1710)]
    assert wp.comparable_finals(rows, wp.MIXED_BAND) == rows[2:]


def test_settled_search_checks_every_stage_independently_of_confirmation():
    from copy import deepcopy
    samples = [dict(point=dict(gap_us=5000, settle_ms=40, warm_ms=41, copies=20, warmed=140))]
    rec = dict(base=dict(rotation=dict(copies=20)), asm_screen=deepcopy(samples),
               asm_confirm=deepcopy(samples), incumbent_confirm=deepcopy(samples), rows=[
                   dict(confirmed=False, screen=deepcopy(samples)),
                   dict(confirmed=True, screen=deepcopy(samples), confirm=deepcopy(samples))])
    cfg = dict(protocol=wp.AUTO, search_protocol=wp.SETTLED_SEARCH)
    wp.verify_search(rec, cfg)
    for group in [rec[k] for k in ("asm_screen", "asm_confirm", "incumbent_confirm")] + [
            rec["rows"][0]["screen"], rec["rows"][1]["screen"], rec["rows"][1]["confirm"]]:
        group[0]["point"]["warm_ms"] = 5.
        with pytest.raises(ValueError):
            wp.verify_search(rec, cfg)
        wp.verify_search(rec, dict(protocol=wp.AUTO))  # legacy v4 search
        group[0]["point"]["warm_ms"] = 41
    with pytest.raises(ValueError):
        wp.verify_search(rec, dict(cfg, search_protocol="unknown"))
    with pytest.raises(ValueError):
        wp.verify_search(rec, dict(cfg, protocol=wp.SHORT_AUTO))
    with pytest.raises(ValueError):
        wp.verify_search(dict(rec, base=dict(rotation=dict(copies=10))), cfg)


def test_clock_selects_explicit_search_cadence_without_leaking_env(tmp_path, monkeypatch):
    from asm_opt_plugin import core_worker
    from contextlib import ExitStack
    from clock_control import lease
    from types import SimpleNamespace
    envs = []
    def worker(argv, folder, env):
        envs.append(env)
        return SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(core_worker, "Worker", worker)
    monkeypatch.setattr(lease, "current", lambda: None)
    monkeypatch.setenv("GEMM_SETTLE_AUTO", "stale")
    with ExitStack() as stack:
        assert not core_worker.Clock(stack, tmp_path, 0).settle
    assert "GEMM_SETTLE_AUTO" not in envs[0]


@pytest.mark.parametrize("copies", [1, 20, 128, 192])
def test_short_auto_rejects_extra_ring(copies):
    point = dict(gap_us=5000, warm_ms=5, copies=copies, warmed=((128+copies-1)//copies)*copies)
    samples = [dict(point=point)]
    rec = dict(base=dict(rotation=dict(copies=copies)), asm_screen=samples, asm_confirm=samples,
               incumbent_confirm=samples, rows=[])
    cfg = dict(protocol=wp.SHORT_AUTO, search_protocol=wp.SHORT_SEARCH)
    wp.verify_search(rec, cfg)
    point["warmed"] += copies
    with pytest.raises(ValueError, match="minimum"):
        wp.verify_search(rec, cfg)


def test_cpu_lookahead_preserves_balanced_samples():
    from asm_opt.confirmation import measure

    class Stub:
        def sample(self, row, reps, seed, offset, raw):
            return dict(row=row, seed=seed, offset=offset)

    clock = Stub()
    args = (clock, [0, 1, 2], 193, 7, 8)
    original = measure(*args)
    hints = []
    clock.plan_next_input = hints.append
    assert measure(*args) == original
    assert hints == [x["seed"] for x in original[0][1:]] + [None]


@pytest.mark.parametrize("bad", [
    dict(settle_ms=1), dict(settle_ms=0), dict(warm_ms=float("inf")),
    dict(gap_us=5000.5), dict(warmed=140.0), dict(copies=20.0),
])
def test_short_auto_never_accepts_an_extra_settle_or_invalid_clock_receipt(bad):
    point = dict(gap_us=5000, warm_ms=1.2, copies=20, warmed=140)
    with pytest.raises(ValueError):
        wp.verify_cadence(point | bad, wp.SHORT_AUTO)
