"""Optional, streaming trace of every decision in the GEMM design space.

Off by default: callers pass NULL_TRACE, whose methods do nothing, so the
untraced search path pays no serialization cost. When enabled, one compact
JSON object per line is written to a gzip stream; each row carries the stage
where the item was decided and the numbers behind that decision.
"""
import gzip
import json
import shutil
import tempfile
from collections import Counter
from dataclasses import asdict
from pathlib import Path

SUFFIX = ".trace.jsonl.gz"


def summary_destination(log):
    # Replace only the filename suffix. Parent directories may also contain ".gz".
    stem = log.name.removesuffix(SUFFIX).removesuffix(".gz")
    return log.with_name(stem + ".trace.summary.json").resolve()


def _plain(value):
    if hasattr(value, "__dataclass_fields__"):
        return asdict(value)
    if isinstance(value, (list, tuple)) and value and hasattr(value[0], "__dataclass_fields__"):
        return [asdict(v) for v in value]
    return value


class NullTrace:
    """No-op sink used when logging is disabled."""
    __slots__ = ()

    def emit(self, stage, decision, **fields):
        pass

    def skip(self, decision, **fields):
        pass

    def close(self):
        pass


NULL_TRACE = NullTrace()


class TraceLog:
    """Write one JSON object per line and optionally relocate the finished log."""

    def __init__(self, path=None):
        if path is None:
            fd, name = tempfile.mkstemp(prefix="gemm-design-", suffix=SUFFIX)
            import os
            os.close(fd)
            path = name
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._stream = gzip.open(self.path, "wt", encoding="utf-8", compresslevel=6)
        self._count = 0
        self.stages = Counter()
        self.decisions = Counter()
        self._closed = False

    def emit(self, stage, decision, **fields):
        self._count += 1
        row = {"id": self._count, "stage": stage, "decision": decision}
        row.update({key: _plain(value) for key, value in fields.items()})
        self._stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
        self.stages[stage] += 1
        self.decisions[f"{stage}/{decision}"] += 1

    def skip(self, decision, **fields):
        """Rejected while expanding the strategy search space, before any pipeline is built."""
        self.emit("search_space", decision, **fields)

    def summary(self):
        return {"records": self._count, "stages": dict(self.stages),
                "decisions": dict(self.decisions), "log": str(self.path)}

    def finalize(self, dest):
        """Close the stream, move it to dest and write a compact stage summary."""
        self.close()
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if Path(self.path).resolve() != dest.resolve():
            shutil.move(str(self.path), str(dest))
            self.path = dest
        summary = self.summary()
        summary_path = summary_destination(dest)
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary["summary"] = str(summary_path)
        return summary

    def close(self):
        if not self._closed:
            self._stream.close()
            self._closed = True
