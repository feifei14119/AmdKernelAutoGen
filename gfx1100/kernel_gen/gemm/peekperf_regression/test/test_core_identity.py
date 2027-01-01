"""Synthetic archive interfaces. Real S5 raw replay remains mandatory in production."""
import pytest

from peekperf_regression.diagnostics import core_identity as ci
from peekperf_regression.diagnostics import cross_core as cc
from peekperf_regression.diagnostics import protocol_audit as pa
from asm_opt.core import save, sha


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    batch = tmp_path / "7"
    archive = batch / "audit"
    root = archive / "evidence"
    symbol = "example"
    winner = "a" * 64
    base = root / symbol / winner
    base.parent.mkdir(parents=True)
    base.with_suffix(".s").write_text("original")
    base.with_suffix(".co").write_bytes(b"code")
    (archive / "recommended.s").write_text("original")
    row = dict(symbol=symbol, id=winner, plain_sha256=sha(base.with_suffix(".co")),
               source_sha256=sha(base.with_suffix(".s")), clock_sha256="b"*64,
               m=1, n=1, kernel="test", same_core_bytes=[4, 8])
    summary = dict(winner=winner, kernels=[dict(symbol=symbol, winner=winner)])
    save(archive / "summary.json", summary)
    save(root / "summary.json", summary)
    step = "round-00000.json"
    save(root / step, dict(base=row, rows=[]))
    save(root / "checkpoint.json", dict(steps={step: sha(root / step)},
                                        context=dict(config=dict(policy={}))))
    save(archive / "manifest.json", dict(files=ci.online_report.files(archive)))

    def verify(folder, raw):
        assert folder == archive and raw is True
        return summary

    monkeypatch.setattr(ci.online_report, "verify", verify)
    return batch, row


def test_serial_archive(legacy, tmp_path, monkeypatch):
    batch, row = legacy
    monkeypatch.setattr(cc.measure_core, "build", lambda *a, **kw: row)
    assert cc.verified_row(batch, tmp_path / "arm") == row
    archive = batch / "audit"
    (archive / "recommended.s").write_text("different")
    save(archive / "manifest.json", dict(files=ci.online_report.files(archive)))
    with pytest.raises(ValueError, match="unbound source"):
        ci.frozen_core(archive)


@pytest.mark.parametrize("field", ["plain_sha256", "clock_sha256", "same_core_bytes"])
def test_timing_identity(legacy, tmp_path, monkeypatch, field):
    batch, row = legacy
    monkeypatch.setattr(cc.measure_core, "build", lambda *a, **kw: {**row, field: None})
    with pytest.raises(ValueError, match="window drift"):
        cc.verified_row(batch, tmp_path / "arm")


def test_cannot_bypass_delivery(legacy, tmp_path, monkeypatch):
    batch, row = legacy

    def reject(*args, **kwargs):
        raise ValueError("invalid delivery")

    monkeypatch.setattr(ci.online_report, "verify", reject)
    with pytest.raises(ValueError, match="invalid delivery"):
        cc.verified_row(batch, tmp_path / "arm")
    with pytest.raises(ValueError, match="invalid delivery"):
        pa.bind(tmp_path, tmp_path, batch.name, row)


def test_row_substitution(legacy, tmp_path):
    batch, row = legacy
    with pytest.raises(ValueError, match="archived measured"):
        pa.bind(tmp_path, tmp_path, batch.name, dict(row, same_core_bytes=[8, 12]))
