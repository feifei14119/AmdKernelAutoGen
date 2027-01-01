"""Replay variable TG sizes without launching GPU code."""
import gzip

import pytest
from asm_opt_plugin.core_worker import dual_clock
from asm_opt_plugin.measure_core import clock_waves, dispatch_width
from S5_isaOpt.diagnostics.online_report import replay_samples
from S5_isaOpt.wmma import Profile, publish
from S5_isaOpt.workpoint import AUTO


@pytest.mark.parametrize("waves", range(1, 17))
def test_dispatch_replay(tmp_path, waves):
    size = dispatch_width(waves)
    assert size == 48 * waves
    assert clock_waves(f".reqd_workgroup_size: [{32 * waves}, 1, 1]") == waves
    path = tmp_path / "test/panel0"
    path.mkdir(parents=True)
    cycles = [8000 - j % waves for j in range(size)] * 2
    ticks = [400 - j % waves for j in range(size)] * 2
    envelope = [9000, 9100]
    point = dual_clock(cycles, ticks, envelope, 100000, 3000, 42, 100, 5000, waves=waves, settle=True)
    assert point["outer_ns"] == 4000
    assert len(point["dispatch_mhz"]) == 2
    sample = dict(envelope_ns=envelope, point=point, p50=8000, dispatch=[8000,8000],
                  position=0, seed=7, offset=1)
    args = tmp_path, "test", [dict(samples=[[sample]])], dict(protocol=AUTO, final_reps=2)
    for corrupt in (False, True):
        with gzip.open(path / "0-0.csv.gz", "wt") as f:
            for j, (c, t) in enumerate(zip(cycles, ticks)):
                rep, k = divmod(j, size)
                tg, w = divmod(k, waves)
                hw = ((tg//8)<<18) | (((tg//4)%2)<<16) | ((tg%4)<<10)
                simd = (w+1) % 4
                if corrupt and not j:
                    simd = 4 if waves == 1 else 2
                    if waves > 4:
                        w = 1
                f.write(f"0,7,{rep},{tg},{w},{hw},{simd},0,{c},{t},{c}\n")
        if corrupt:
            with pytest.raises(ValueError):
                replay_samples(*args, waves=waves)
            continue
        profile = Profile(48*16, 16*waves, 320, waves)
        replay_samples(*args, waves=waves, observe=profile.add)
        data = profile.report(8000)
        assert data["ideal_sclk"] == 8 * waves * 20
        assert data["count_per_wave"] == 20
        assert len(data["logical_wave"]) == size
        assert len(data["simd"]) == 48 * min(4, waves)
        assert (data["diagnostic_reference"] is not None) == (waves in (1, 2, 4))
        publish(tmp_path, dict(data, kernel="test", protocol=AUTO))
        assert f"每 TG 取 {waves} 波" in (tmp_path/"wmma.html").read_text()


@pytest.mark.parametrize("invalid", [0, -1, 17, True, 4.0])
def test_invalid_geometry(invalid):
    with pytest.raises(ValueError):
        dispatch_width(invalid)


@pytest.mark.parametrize("size", [0, 31, 33, 544])
def test_reject_bad_launch_metadata(size):
    with pytest.raises(ValueError):
        clock_waves(f".reqd_workgroup_size: [{size}, 1, 1]")
