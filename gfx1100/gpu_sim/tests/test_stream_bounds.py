import pytest
from gpu_sim.profile import load, CALIBRATION, read
from gpu_sim.bounds import predict
from gpu_sim.audit.write_stream import replay
from gpu_sim.write_service import identify
from gpu_sim.engine import simulate
from gpu_sim.isa import parse


def test_holdout():
    result=replay()
    assert result["all"]["count"]==108
    assert 0 < result["stable"]["count"] <= 108
    with pytest.raises(ValueError):
        identify(read(CALIBRATION/"write_stream.json")["rows"])


@pytest.mark.parametrize("width",[4,8,16])
def test_service(width):
    p=load()
    def stream(stride):
        return dict(id="store",kind="global_write",width_B=width,
                    addresses=[stride*i for i in range(32)])
    one=stream(width)
    solo=predict([one],4,p)
    split=predict([stream(128)],4,p)
    assert split["estimate"]>solo["estimate"]
    assert not solo["certified"]
    read=dict(one,kind="lds_read",id="read")
    then=predict([dict(one,after=["read"]),read],4,p)
    assert then["upper"]>=then["estimate"]>=then["lower"]>solo["lower"]
    with pytest.raises(ValueError):
        predict([dict(one,after=["missing"])],4,p)
    with pytest.raises(ValueError):
        predict([dict(one,after=["store"])],4,p)
    with pytest.raises(ValueError):
        predict([dict(one,addresses=[])],4,p)


def test_store_b64():
    code=parse("global_store_b64 v0, v[2:3], s[0:1]\ns_waitcnt_vscnt null, 0\ns_endpgm")
    result=simulate(load(),code,cache="GL2",waves=1,detail=True)
    assert result["events"][0]["done"]<=result["events"][1]["start"]


def test_acknowledgement_overlaps_sustained_service():
    p=load()
    op=dict(id="s",kind="global_write",width_B=16,addresses=list(range(0,512,16)))
    l=predict([op],1,dict(p,active_wgps=1))
    h=predict([op],1,p)
    assert h["estimate"] == l["estimate"]
    assert h["upper"] > l["upper"]
    assert h["lower"] < h["estimate"]


def test_burst_chip_volume_is_not_local_issue_gap():
    p = load()
    burst = [dict(id=str(i), kind="global_write", width_B=4,
                  addresses=[128*i+4*j for j in range(32)]) for i in range(4)]
    solo = predict(burst, 4, dict(p, active_wgps=1))
    full = predict(burst, 4, p)
    assert full["estimate"] == solo["estimate"]
    busy = predict(burst, 4, dict(p, gl2_write_GBs=p["gl2_write_GBs"]/100))
    assert busy["estimate"] == busy["evidence"]["resource_cycles"]["chip_write"]
    assert busy["estimate"] > full["estimate"]
