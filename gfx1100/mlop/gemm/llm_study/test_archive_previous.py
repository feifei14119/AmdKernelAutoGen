"""Offline identity and failure checks for the previous-winner control."""
from argparse import Namespace
import json

import pytest

from . import archive_previous as archive, rematch, table


@pytest.fixture
def record():
    key, problem = next(iter(table.inventory().items()))
    entry = archive.rows(table.ROOT.parent / "kernels.csv")[key]
    audit = archive.rows(table.ROOT / "final-audit.csv")[key]
    return key, problem, entry, audit


@pytest.mark.parametrize("field", ["co_sha256", "grid", "evidence", "winner"])
def test_drift(record, field):
    key, problem, entry, audit = record
    with pytest.raises(ValueError):
        archive.evidence(key, problem, entry, dict(audit, **{field: "0"}))


def test_incompatible_stride(record):
    key, problem, entry, audit = record
    with pytest.raises(ValueError, match="workload"):
        archive.evidence(key, dict(problem, lda=int(problem["lda"])+8), entry, audit)


def test_failed_rebuild_never_publishes(record, tmp_path, monkeypatch):
    asm, winner = archive.evidence(*record)
    dest = tmp_path/"previous"
    def fake(cmd, check):
        assert check and cmd[0].name in {"clang", "ld.lld"}
        cmd[-1].write_bytes(b"changed")
    monkeypatch.setattr(archive.subprocess, "run", fake)
    with pytest.raises(ValueError, match="CO mismatch"):
        archive.rebuild(asm, winner, dest, tmp_path)
    assert not (dest/"summary.json").exists()
    with pytest.raises(FileExistsError):
        archive.rebuild(asm, winner, dest, tmp_path)


def test_rematch_identity_and_conflict(record, tmp_path):
    _, winner = archive.evidence(*record)
    run, previous = tmp_path/"new", tmp_path/"previous"
    for dest in (run, previous):
        dest.mkdir()
        path = dest/"recommended.co"
        path.write_bytes(b"control")
        archive.serial.store(dest/"summary.json", dict(winner, co_sha256=archive.digest(path)))
    args = Namespace(rounds=24, run=run, previous=previous, llama=False, out=tmp_path/"out")
    cmd = rematch.command(args)
    assert [cmd[i+1] for i, arg in enumerate(cmd) if arg == "--candidate"] == ["ours","previous"]
    changed = archive.data(previous/"summary.json")
    changed["problem"]["ld"][0] += 8
    (previous/"summary.json").write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="incompatible workloads"):
        rematch.command(args)
