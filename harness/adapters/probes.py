"""Source adapter for the project's archived equal-work hardware experiment."""
import hashlib
import json
import lzma
from pathlib import Path
import sys


def features(instructions):
    """Dimensionless scheduling features, independent of names and register numbers."""
    n = len(instructions)
    last = {}
    separations = []
    waits = []
    depth = []
    switches = 0
    for i, ins in enumerate(instructions):
        parents = {last[r] for r in ins.read if r in last}
        depth.append(1 + max((depth[j] for j in parents), default=0))
        separations.extend(i - j for j in parents)
        for reg in ins.write:
            last[reg] = i
        if ins.wait:
            waits.append(i)
        if i and instructions[i - 1].unit != ins.unit:
            switches += 1
    return dict(raw_distance=sum(separations) / max(1, len(separations)) / n,
                dependence_depth=max(depth) / n, unit_transitions=switches / n,
                wait_position=sum(waits) / max(1, len(waits)) / n)


def load():
    # No candidate root, model outputs, custom data paths or external label import.
    gfx = Path(__file__).resolve().parents[2] / "gfx1100"
    sys.path.insert(0, str(gfx))
    try:
        from gpu_sim.audit import issue_report as report
        from gpu_sim.isa import decode
        if not Path(report.__file__).resolve().is_relative_to(gfx):
            raise ValueError("untrusted probe loader")
        path = report.ARCHIVE
        if path.resolve() != path or not path.is_relative_to(gfx / "gpu_sim/reports"):
            raise ValueError("untrusted archive path")
        raw = path.read_bytes()
        archive = json.loads(lzma.decompress(raw))
        data = archive["data"]
        frozen = data["frozen"]
        rows, split = report.evidence(path)
        if (report.digest(data) != archive["sha256"] or path.read_bytes() != raw
                or data["clocks"]["mode"] != "auto" or data["capture"]["policy"] != "auto"
                or frozen["policy"] != report.POLICY or frozen["rows"] != report.freeze()["rows"]):
            raise ValueError("archive, protocol or frozen forecast drift")
        result = []
        for r in rows:
            body = list(report.mixed.body(r["key"].split("/", 1)[1]))
            if report.digest(".Lwindow:\n" + "\n".join(body)) != r["source"]:
                raise ValueError("changed instruction body")
            graph, family = report.structure(body)
            result.append(dict(split=r["split"], family=family, graph=graph, source=r["source"],
                               group=report.digest(r["group"]), estimate=r["estimate"], actual=r["actual"],
                               stable=r["stable"], converged=r["converged"],
                               features=features([decode(line) for line in body])))
        return result, dict(archive=hashlib.sha256(raw).hexdigest(), split=split,
                            policy=frozen["policy"], profile=frozen["profile"], model=frozen["model"])
    finally:
        sys.path.pop(0)
