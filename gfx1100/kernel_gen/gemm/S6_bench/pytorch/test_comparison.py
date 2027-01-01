import pytest

from S6_bench.pytorch.comparison import ORDER, rotation, summarize


def fixture():
    spec = dict(batch="run", output="fp32", logical_bytes=2 * 192 * 256 + 4 * 128 * 64,
                problem=dict(m=128, n=64, k=256, ld=[264, 256, 64]))
    count, warm = rotation(spec)
    return spec, dict(identity=spec, verified=True, clock="auto", ring=count, warm=warm,
                      device="gpu", torch_version="torch", hip_version="hip",
                      samples=[dict(arm=arm, ns=1000 if arm == "asm" else 2000) for arm in ORDER])


def test_whole_kernel_pair():
    spec, record = fixture()
    record["samples"][0]["ns"] *= 10
    result = summarize(record, spec)
    assert result["asm"]["ns"] == 1000
    assert result["torch"]["bandwidth"] == spec["logical_bytes"] / 2000
    assert result["asm"]["bandwidth"] == spec["logical_bytes"] / 1000
    assert result["ld"] == [264, 256, 64]
    assert result["ring"] == 2 + (192 << 20) // (2 * 192 * 256)
    assert result["warm"] == result["ring"]


def test_pair_rejects_wrong_or_incomplete_evidence():
    spec, record = fixture()
    for change in (dict(clock="manual"), dict(warm=1), dict(verified=False),
                   dict(samples=record["samples"][:-1]), dict(identity=dict(spec, batch="other"))):
        with pytest.raises(ValueError):
            summarize(dict(record, **change), spec)
    record["samples"][0]["ns"] = float("inf")
    with pytest.raises(ValueError):
        summarize(record, spec)


def test_report_is_optional_and_keys_results_to_sources(tmp_path, monkeypatch):
    import json
    from S6_bench.pytorch import comparison as pair

    spec, record = fixture()
    root = tmp_path / "batch"
    root.mkdir()
    trace = root / "search/winner.att.json"
    trace.parent.mkdir()
    trace.write_text(json.dumps(dict(launch=dict(grid=1, threads=32))))
    asm = root / "recommended.s"
    asm.write_text("initial")
    candidate = dict(kernel_symbol="kernel", problem=spec["problem"],
                     frozen_ir={"block_mnk": [16, 16, 16]})
    args = (root, root, candidate, spec, spec["output"])
    receipt = root / "pair.json"
    monkeypatch.setattr(pair, "receipt", lambda batch: receipt)
    assert "error" in pair.comparison(*args)
    record["identity"] = pair.identity(*args)
    receipt.write_text(json.dumps(record))
    assert pair.comparison(*args)["asm"]["ns"] == 1000
    asm.write_text("changed")
    assert "error" in pair.comparison(*args)
