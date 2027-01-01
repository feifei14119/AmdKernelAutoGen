"""Freeze portable hints separately from identity-bound live comparisons."""

from asm_opt.core import read, require, sha
from asm_opt.micro.feedback import directions_prior


def transfer(delivery, *, reference):
    from S5_isaOpt.diagnostics.online_report import verify

    from S5_isaOpt.diagnostics.final_report import audit_path
    if read(delivery / "manifest.json").get("version") == 4:
        verify(delivery, raw=False)
        delivery = audit_path(delivery)
    summary = verify(delivery)
    root = delivery / "evidence"
    rounds = [read(path) for path in sorted(root.glob("round-*.json"))]
    selected = {x["symbol"]: x["winner"] for x in summary["kernels"]}
    rows = [x for rec in rounds for x in rec["rows"]]
    result = {
        "archive": sha(delivery / "manifest.json"),
        "hints": directions_prior(rows),
    }
    if reference:
        rivals = {}
        for rec in rounds:
            s = rec["symbol"]
            for x in rec["rows"]:
                if selected[s] == x["id"]:
                    rivals[s] = dict(
                        base=rec["base"]["source_sha256"],
                        **{k: x[k] for k in ("id", "family", "order", "source_sha256")},
                    )
        require(
            len(rivals) == sum(x["stage"] == "isa_opt" for x in summary["kernels"]),
            "missing reference order",
        )
        result.update(references=rivals)
    return result


def history(rounds):
    rows = [x for rec in rounds for x in rec["rows"]]
    actions = []
    for row in rows:
        actions.append(
            {
                k: row.get(k)
                for k in (
                    "symbol",
                    "round",
                    "id",
                    "parent",
                    "family",
                    "origin",
                    "action",
                    "prediction",
                    "rate",
                    "gain",
                    "ratios",
                    "confirmed",
                    "cost",
                )
            }
        )
    return dict(
        schema="isa-feedback/1",
        hints=directions_prior(rows),
        actions=actions,
        diagnostics=[
            dict(
                symbol=r["symbol"],
                round=r["round"],
                pressure=r["stats"].get("pressure", []),
            )
            for r in rounds
        ],
    )
