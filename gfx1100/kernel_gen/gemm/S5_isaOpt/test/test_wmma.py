import gzip
from math import isclose
import pytest

from S5_isaOpt.wmma import Profile, budget, peak_percent, standalone, publish
from hw_prob.gpu_sim_prob.matrix_service import ISA


def capture():
    p = Profile(384,1536,320)
    for b,cycles in enumerate([8000,8400,9000]):
        for tg in range(48):
            for wave in range(4):
                hw=((tg//8)<<18)|(((tg//4)%2)<<16)|((tg%4)<<10)
                p.add(0,b,0,tg,wave,hw,(wave+1)%4,cycles-3+wave)
    return p


def test_profile(tmp_path):
    p=capture()
    att=dict(waves=[dict(wmma_count=240,events=[dict(opcode=ISA)]*240)])
    data=p.report(8400,att)
    assert data["ideal_sclk"]==7680 and data["overall"]["cycles"]==8400
    assert len(data["wgp"])==48 and len(data["logical_wave"])==len(data["simd"])==192
    assert data["simd"][0]["cycles"]==8400 and data["logical_wave"][0]["cycles"]==8397
    assert all(x["n"]==3 for x in data["wgp"])
    assert data["excess_sclk"]==720 and data["per_cycle_busy"] is None
    assert data["diagnostic_reference"]["service"]==pytest.approx(32,abs=.1)
    assert isclose(peak_percent(dict(m=384,n=1536,k=320,clock=2482),8400),
                   data["overall"]["percent"])
    publish(tmp_path,dict(data,kernel="matrix",protocol="test"))
    assert "WMMA" in (tmp_path/"wmma.html").read_text()
    assert budget(576,768,640)==11520
    for incorrect in [dict(waves=[]),dict(waves=[dict(wmma_count=1,events=[])]),
                      dict(waves=[dict(wmma_count=240,events=[dict(opcode='other')]*240)])]:
        with pytest.raises(ValueError,match="ATT matrix"):
            p.report(8400,incorrect)
    with pytest.raises(ValueError,match="drift"):
        p.report(8500)
    next(iter(p.groups.values())).pop()
    with pytest.raises(ValueError,match="incomplete"):
        p.report(8400)


def test_replay_rejects_clock_or_lane_corruption(tmp_path):
    path=tmp_path/"samples.csv.gz"
    row=dict(index=1,m=576,n=768,p50=12000,kernel="matrix")
    for end in [0,12000]:
        with gzip.open(path,"wt") as f:
            f.write("header\n")
            f.write(f"1,1,0,0,0,0,0,0,{end},12000\n"*2)
        with pytest.raises(ValueError,match="invalid standalone"):
            standalone(path,row,[1],1)
