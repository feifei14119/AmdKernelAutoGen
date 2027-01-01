import pytest
from S5_isaOpt.diagnostics.coverage_report import coverage, markdown
from S5_isaOpt.online import configuration
from pathlib import Path


def test_cut_report():
    t = dict(
        size=6,
        widths=[1, 2, 3, 4, 5],
        attempts=[
            dict(width=1, status="dependency"),
            dict(width=2, status="measured", id="a"),
            dict(width=3, status="proof"),
            dict(width=4, status="budget"),
        ],
    )
    r = dict(
        symbol="test",
        round=0,
        stats=dict(cuts=[t]),
        rows=[dict(id="a", cycles=15, rate=5, origin="sync", confirmed=False)],
    )
    doc = coverage([r])
    info = doc["rounds"][0]
    assert info["counts"] == dict(
        dependency=1, measured=1, proof=1, budget=1, truncated=1, coarse=1
    )
    assert not info["groups"][0]["endpoint"] and info["groups"][0]["sampled_edge"]
    assert "coverage.json" in markdown(doc)[-1]
    with pytest.raises(ValueError):
        coverage([dict(r, rows=[])])
    assert coverage([dict(r, stats={})])["rounds"][0]["groups"] == []


def test_limits():
    path = Path(__file__).parents[1] / "config/default.json"
    for bad in [dict(cut_threshold=True), dict(shares={}), dict(cut_attempts=-1)]:
        with pytest.raises(ValueError):
            configuration(path, 1, bad)


def test_page_embeds_data_without_executable_source():
    import json
    from S5_isaOpt.diagnostics.coverage_report import page

    doc = {"rounds": [{"symbol": "</script><script>alert(1)</script>"}]}
    html = page(doc)
    assert "fetch(" not in html and html.count("</script>") == 2
    assert (
        json.loads(html.split('id="records">')[1].split("</script>")[0])
        == doc["rounds"]
    )
