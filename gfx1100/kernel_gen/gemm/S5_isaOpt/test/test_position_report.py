from S5_isaOpt.diagnostics.position_report import summary, page
import pytest, json


def test_replay_and_tamper(tmp_path):
    (tmp_path / "checkpoint.json").write_text('{"context":{"config":{}}}')
    (tmp_path / "test").mkdir()
    (tmp_path / "test/base.s").write_text("s_mov_b32 s3, 0\nv_mov_b32 v2, v4")
    edit = [dict(op="insert", source=1, position=0)]
    row = dict(
        id="trial",
        parent="base",
        order=[1, 0],
        cycles=20,
        rate=4,
        confirmed=False,
        gain=0.1,
        origin="position",
        action=dict(edits=edit),
    )
    branch = dict(
        parent="base",
        positions=[dict(position=1, source=1, allowed=[[0, 1]])],
        attempts=[dict(kind="insert", edits=edit, status="measured", id="trial")],
    )
    r = dict(
        symbol="test",
        round=0,
        base=dict(id="base", order=[0, 1]),
        stats=dict(positions=[branch]),
        rows=[row],
    )
    doc = summary(tmp_path, [r])
    assert doc["rounds"][0]["measured"] == 1
    assert json.loads(page(doc).split('id="records">')[1].split("</script>")[0]) == doc
    branch["attempts"][0]["status"] = "budget"
    with pytest.raises(ValueError, match="missing edit trace"):
        summary(tmp_path, [r])
    row.update(origin="release")
    row["action"]["continued_control"] = "transform"
    recovered = summary(tmp_path, [r])["rounds"][0]
    assert recovered["measured"] == 1
    assert recovered["parents"][0]["attempts"][0]["recorded_status"] == "budget"
    assert branch["attempts"][0]["status"] == "budget"
    row["order"] = [0, 1]
    with pytest.raises(ValueError, match="drift"):
        summary(tmp_path, [r])
