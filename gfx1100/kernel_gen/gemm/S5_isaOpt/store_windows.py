"""Two independent measurement windows for a fixed, already verified core."""
from contextlib import ExitStack
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from asm_opt import confirmation
from asm_opt.online import cycles, freeze_panel
from asm_opt.core import require, sha
from asm_opt_plugin.core_worker import Clock, OversizedWindow
from S3_asm.verify_intervals import build, instrument
from . import workpoint


def _cadence(rows, groups, cfg):
    for row, arm in zip(rows, groups, strict=True):
        for observation in arm:
            point = observation["point"]
            workpoint.verify_cadence(point, cfg["protocol"])
            require(point["copies"] == row["rotation"]["copies"], "store rotation drift")


def _freeze(rows, pilot, panels, cfg):
    """Only independent A/A observations may determine both panel lengths."""
    require(len(pilot) == 2 and all(len(g) == cfg["pilot_blocks"] for g in pilot),
            "incomplete store pilot")
    _cadence(rows[:2], pilot, cfg)
    samples = [pilot, *(panel["samples"] for panel in panels)]
    tokens = [(s["seed"], s["offset"]) for groups in samples for s in groups[0]]
    require(len(set(tokens)) == len(tokens), "reused store pilot or confirmation block")
    return freeze_panel(cfg, pilot)


def select(rows, panels, cfg, scope):
    """Compare every trial with the same frozen control, never a moving leader."""
    require(len(panels) == 2 and len(rows) >= 2 and
            rows[0]["id"] == rows[1]["id"] == "serial", "missing independent store controls")
    checked = []
    for panel in panels:
        samples = panel["samples"]
        require(len(samples) == len(rows) and all(len(arm) == cfg["blocks"] for arm in samples),
                "store panel dimensions")
        _cadence(rows, samples, cfg)
        aa, trials, stable = confirmation.decide(rows, samples, cfg, workpoint)
        checked.append(dict(samples=samples, aa=aa, trials=trials, stable=stable))
    if scope == "epilogue":
        # Nomination only. Each outer window includes the timestamp messages
        # and drain. Their fixed cost biases inferred MHz on short suffixes.
        # Keep the raw workpoint and A/A diagnostics; neither a short-window
        # win nor this nomination ever authorizes changing the delivered CO.
        eligible = []
        for j in range(2, len(rows)):
            comparisons = [p["trials"][j-2]["comparison"] for p in checked]
            if all(c["verdict"] == c["outer"]["verdict"] == "WIN" for c in comparisons):
                eligible.append(j)
        winner = min(eligible, default=0,
                     key=lambda i: cycles([s for p in checked for s in p["samples"][i]]))
    else:
        require(scope == "kernel", "unknown confirmation scope")
        winner, _, _ = confirmation.select(rows, checked, workpoint)
    return rows[winner]["id"], [{k:v for k,v in p.items() if k != "samples"} for p in checked]


def measure(root, tmp, device, rows, cfg, scope, serial):
    """Compile a fresh dual clock, preserving every byte in the measured span."""
    require(scope in ("epilogue", "kernel"), "unknown writeback scope")
    dest = root / scope
    dest.mkdir()
    for row in rows:
        key = row["id"]
        path = serial if key == "serial" else root / key
        text = path.with_suffix(".s").read_text()
        with TemporaryDirectory(dir=tmp) as td:
            stage = Path(td)
            proof = build(stage, row["kernel"], text, scope, row["m"], row["n"], row["plain_sha256"])
            row.setdefault("timing", {})[scope] = proof
            for ext in (".clock.s", ".clock.co"):
                shutil.copyfile(stage / (scope+ext), dest / (key+ext))
            shutil.copyfile(stage / (scope+".clock.co"), tmp / (key+".clock.co"))
    # A new worker avoids reusing a module compiled for a different clock.
    arms = [rows[0], *rows]
    requests = [dict(r, clock_sha256=r["timing"][scope]["clock_sha256"]) for r in arms]
    seed = cfg["seed"] + (600000003 if scope == "epilogue" else 700000003)
    panels = []
    with ExitStack() as stack:
        clock = Clock(stack, tmp, device)
        path = dest / "pilot/panel0"
        path.mkdir(parents=True)
        pilot = confirmation.measure(clock, requests[:2], seed-1, cfg["final_reps"],
                                     cfg["pilot_blocks"], path, invalid_window=OversizedWindow)
        cfg = _freeze(arms, pilot, [], cfg)
        for i in range(2):
            folder = dest / f"panel{i}"
            folder.mkdir()
            samples = confirmation.measure(clock, requests, seed+i, cfg["final_reps"],
                                           cfg["blocks"], folder, invalid_window=OversizedWindow)
            panels.append(dict(samples=samples))
    winner, reports = select(arms, panels, cfg, scope)
    return [r["id"] for r in arms], panels, winner, reports, pilot


def verify(root, rows, ids, panels, pilot, cfg, scope, serial, raw):
    """Recheck independent clock identities, cadence, decisions and raw stamps."""
    arms = [rows[0], *rows]
    require(ids == [r["id"] for r in arms], "store panel identity drift")
    for row in rows:
        key = row["id"]
        path = serial if key == "serial" else root / key
        proof = row["timing"][scope]
        folder = root / scope
        text, lo = instrument(path.with_suffix(".s").read_text(), scope, row["m"], row["n"])
        src = folder / (key+".clock.s")
        require(sha(src) == proof["source_sha256"] and src.read_text() == text
                and lo == proof["first_instruction"]
                and proof["plain_sha256"] == row["plain_sha256"]
                and sha(folder / (key+".clock.co")) == proof["clock_sha256"],
                "store timing binary or source drift")
    cfg = _freeze(arms, pilot, panels, cfg)
    result = select(arms, panels, cfg, scope)
    if raw:
        from .diagnostics.online_report import replay_samples
        replay_samples(root / scope, "pilot", [dict(samples=pilot)], cfg, waves=rows[0]["waves"])
        replay_samples(root, scope, panels, cfg, waves=rows[0]["waves"])
    return result
