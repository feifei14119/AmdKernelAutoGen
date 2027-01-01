"""Never pass failed process text to a shell. Replay through the current trusted gate."""
import json
from . import evidence


def record(home, row, result, project):
    if result == "pass":
        return
    row = evidence.verify(home, row["id"])
    spec = dict(task=row["task"], gate=row["gate"], revision=row["meta"]["scope"]["revision"],
                outcome=result, error=row.get("error"), code=row["code"], evidence=row["id"],
                project=project, expected="pass")
    folder = home / "regressions"
    folder.mkdir(exist_ok=True)
    path = folder / (row["id"] + ".json")
    with path.open("x") as f:
        json.dump(spec, f, indent=2)
    with evidence._index(home) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS failures
                     (run TEXT PRIMARY KEY, project TEXT, gate TEXT, receipt TEXT)""")
        db.execute("INSERT INTO failures VALUES (?,?,?,?)",
                   (row["id"], project, row["gate"], evidence._digest(path)))


def failures(home, project):
    with evidence._index(home) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='failures'").fetchone():
            return []
        rows = db.execute("SELECT run,receipt FROM failures WHERE project=? ORDER BY rowid",
                          (project,)).fetchall()
    records = []
    for key, receipt in rows:
        path = home / "regressions" / (key + ".json")
        if evidence._digest(path) != receipt:
            raise ValueError("regression record changed")
        evidence.verify(home, key)
        records.append(json.loads(path.read_text()))
    return records


def replay(home, root, task, gpu=False):
    from . import core
    plan = core.load(home, task)
    required = core.scope(root, plan)["required"]
    records = failures(home, plan["project"])
    gates = sorted({r["gate"] for r in records if r["gate"] in required})
    if not gates:
        raise ValueError("no matching regressions")
    runs = [core.execute(home, root, task, gate, gpu) for gate in gates]
    return dict(status="pass" if all(r["status"] == "pass" for r in runs) else "unresolved",
                experiments=runs, covered=[r["evidence"] for r in records if r["gate"] in gates])
