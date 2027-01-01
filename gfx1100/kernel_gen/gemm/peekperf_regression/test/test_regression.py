import pytest

from peekperf_regression.regression import review


def entry(n, speed, cold=True, waves=4):
    return dict(batch=str(n), cold=cold, scope=dict(waves=waves), tested=n,
                design=str(n), selected=[str(n)], options=[], config="x",
                profile="p", mode="fresh" if cold else "optimize",
                metric=dict(rate=speed, baseline=1))


def test_history_is_stratified_and_not_a_fallback():
    history = [entry(1, 4), entry(2, 6, False), entry(3, 8, waves=8)]
    current = entry(4, 5)
    wins, report = review(current, history + [current])
    assert wins == ["cold"]
    assert "-16.67%" in report and "+25.00%" in report
    assert "best/3/" not in report and "best/4/" not in report
    assert current == entry(4, 5)
    assert review(entry(5, 7, False), history)[0] == ["overall"]


def test_diagnose_after_handoff():
    row = entry(2, 1)
    row["selected"].append("1")
    wins, report = review(row, [entry(1, 2)])
    assert not wins and "摘要在交接集中" in report
    assert review(row, [row])[0] == ["overall", "cold"]


@pytest.mark.parametrize("option", ["--history", "--reference"])
def test_history_not_allowed_in_production(option):
    from workflow.online import main

    for mode in ("fresh", "optimize"):
        with pytest.raises(ValueError, match="external optimize"):
            main([mode, option, "unused", "--dry-run"])


def test_motion_sets_detect_equal_count_replacement():
    from peekperf_regression.movement_audit import compare

    def sample(position, code):
        branch = {"positions":[dict(source=1,position=1,allowed=[position])]}
        return dict(code={"x":code}, rounds=[dict(symbol="x", round=0, measured=1, parents=[branch])])

    a, b = sample([0,1],"abc"), sample([1,2],"abc")
    result = compare(a,b)
    assert result["lost"] == result["gained"] == {"x":1}
    assert result["matched"] == 1
    assert compare(a, sample([0,1],"xyz"))["missing"] == ["x"]


def test_protocol_change_does_not_erase_old_guard_or_affect_ranking():
    rows = [entry(i, i) for i in range(1, 8)]
    for item, protocol in zip(rows, ("now", "old", "old", "now", "other", "old", "old")):
        item["scope"]["protocol"] = protocol
    rows[5]["cold"] = False
    rows[6]["scope"]["waves"] += 1
    rows[3]["metric"].update(cycles=200, effective_mhz=2100, outer_ns=96)
    wins, report = review(rows[3], iter(rows))
    assert wins == ["overall", "cold"]
    assert "|历史|old|3|3.000|" in report and "|历史|other|5|5.000|" in report
    assert "|本次|now|4|4.000|200.000|2100.000|96.000|" in report
    assert "回退待排查" not in report
    assert "|历史|old|6|" not in report and "|历史|old|7|" not in report


def test_record_snapshot_strict_improvement_and_replay(tmp_path):
    import tarfile
    from peekperf_regression.records import capture, snapshots
    from asm_opt.core import save, sha, read

    home = tmp_path / "peekperf_regression"
    report = tmp_path / "S7_report/out"
    report.mkdir(parents=True)
    (report / ".generated").write_text("2")
    run = tmp_path / "online/2"
    (run / "audit").mkdir(parents=True)
    (run / "baseline/design").mkdir(parents=True)
    save(run / "audit/manifest.json", {})
    save(run / "audit/positions.json", {})
    delivery = tmp_path / "hardware"
    (delivery / "history").mkdir(parents=True)
    save(delivery / "summary.json", {})
    save(delivery / "history/old.json", {})
    plan = run / "baseline/design/plan.json"
    save(plan, dict(candidates=[dict(symbol="s", problem=dict(dtype="bf16",m=64,n=32,k=16))]))

    def sample(n, speed):
        row = entry(n, speed)
        row["scope"]["mode"] = "peek-perf"
        row["metric"].update(eligible=True, symbol="s")
        return row

    def store(rate, previous):
        return capture(home, delivery, run, plan, sample(2, rate), [sample(1, previous)])

    assert not store(10, 11) and not store(11, 11)
    dest = store(11.125, 11)
    assert dest.name == "bf16_64_32_16_11.125"
    assert store(11.125, 11) == dest
    assert len(list(snapshots(home))) == 1
    assert all(sha(dest / f) == h for f, h in read(dest / "sha256.json").items())
    with tarfile.open(dest / "evidence.tar.gz") as tar:
        assert "online/2/baseline/design/plan.json" in tar.getnames()
        assert "hardware/summary.json" in tar.getnames()
        assert "hardware/history/old.json" not in tar.getnames()
