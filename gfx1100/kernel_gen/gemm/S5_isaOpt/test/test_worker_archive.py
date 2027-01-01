from S5_isaOpt.online import archive_log


def test_resume_preserves_previous_device_fault(tmp_path):
    tmp, out = tmp_path / "tmp", tmp_path / "out"
    tmp.mkdir()
    out.mkdir()
    current = out / "worker.log"
    current.write_text("fault")
    archive_log(tmp, out)
    assert current.read_text() == "fault"
    (tmp / "worker.log").write_text("new")
    archive_log(tmp, out)
    assert current.read_text() == "new"
    assert [x.read_text() for x in out.glob("worker.interrupted-*.log")] == ["fault"]
