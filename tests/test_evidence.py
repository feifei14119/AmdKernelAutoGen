from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import unittest

from harness.evidence import history, run, verify


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "ledger"

    def record(self, script, timeout=5):
        return run(self.home, self.home.parent, "trial", "check",
                   [sys.executable, "-c", script], timeout, {"protocol": 1})

    def test_results(self):
        passed = self.record("import os; os.write(1, bytes([255]))")
        failed = self.record("import sys; sys.exit(7)")
        self.assertEqual((passed["status"], failed["status"], failed["code"]),
                         ("pass", "fail", 7))
        self.assertEqual(history(self.home, "trial"), [passed, failed])
        self.assertFalse(history(self.home, "other"))
        self.assertEqual((self.home / "runs" / passed["id"] / "stdout.log").read_bytes(), b"\xff")

    def test_incomplete(self):
        timeout = self.record("import time; time.sleep(5)", 0.1)
        missing = run(self.home, self.home.parent, "trial", "check", ["./missing"], 1, {})
        self.assertEqual(timeout["error"], "timeout")
        self.assertEqual([r["status"] for r in history(self.home, "trial")], ["unresolved"] * 2)
        self.assertIsNone(missing["code"])

    def test_concurrent_and_tampered(self):
        with ThreadPoolExecutor(4) as pool:
            rows = list(pool.map(self.record, ["pass"] * 4))
        self.assertEqual(len({r["id"] for r in history(self.home, "trial")}), 4)
        for row, name in zip(rows, ("stdout.log", "stderr.log", "record.json")):
            (self.home / "runs" / row["id"] / name).write_bytes(b"changed")
            with self.assertRaises(ValueError):
                verify(self.home, row["id"])
        with self.assertRaises(ValueError):
            verify(self.home, "../unknown")

    def test_corrupt_index(self):
        row = self.record("pass")
        (self.home / "evidence.sqlite3").write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            verify(self.home, row["id"])


def test_external_receipts(tmp_path):
    from harness import evidence
    import sys
    import pytest
    out = tmp_path / "output"
    out.mkdir()
    meta = {"output": str(out)}
    report = out / "report"
    report.write_bytes(b"ok")
    row = evidence.run(tmp_path, tmp_path, "project", "sample",
                       [sys.executable, "-V"], 10, meta)
    evidence.verify(tmp_path, row["id"])
    for change in ("add", "modify", "delete", "symlink"):
        report.unlink(missing_ok=True)
        report.write_bytes(b"ok")
        extra = out / "extra"
        extra.unlink(missing_ok=True)
        if change == "add":
            extra.touch()
        elif change == "modify":
            report.write_bytes(b"bad")
        elif change == "delete":
            report.unlink()
        else:
            extra.symlink_to(report)
        with pytest.raises(ValueError):
            evidence.verify(tmp_path, row["id"])


def test_managed_sampling_is_sealed(tmp_path):
    from contextlib import contextmanager
    import pytest

    @contextmanager
    def manage(folder):
        (folder / "device.jsonl").write_text('{"phase":"before"}\n')
        yield tmp_path, [sys.executable, "-V"]
        raise ValueError("telemetry drift")

    row = run(tmp_path, tmp_path, "t", "gate", ["requested"], 10, {}, manage=manage)
    assert row["status"] == "unresolved" and row["code"] == 0
    assert row["error"] == "telemetry drift"
    verify(tmp_path, row["id"])
    (tmp_path / "runs" / row["id"] / "device.jsonl").write_text("")
    with pytest.raises(ValueError, match="log modified"):
        verify(tmp_path, row["id"])
