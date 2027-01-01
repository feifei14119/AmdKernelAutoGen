"""One append-only return to the frozen in-batch Design archive."""

from copy import deepcopy
from hashlib import sha256
import json
from math import isclose

from contract import validate_plan
from gemm_pipeline import build_pipeline, serialize
from scheduler.artifacts import extract


def alternatives(source, plan):
    """Use the same evaluated space, including its constraints and nominal ties."""
    from import_reports import inputs

    _, rows, _ = inputs(source, plan)
    if rows is None:
        raise ValueError("missing in-batch Design archive")
    queue = set(plan["validation_order"])
    products = plan["constraints"].get("products_only")
    peak = plan["automatic"]["best_rates"]["nominal"]
    for row in sorted(rows, key=lambda r: r["rank"]):
        if (row["id"] not in queue and row["ranks"]["nominal"] == 1
                and isclose(row["rates"]["nominal"], peak, rel_tol=1e-10)
                and (not products or row["structure"].get("cells"))
                and not row.get("pre_shuffle")):
            yield row["id"]


def extend(source, plan, symbol):
    """Validate an additional co-leader without changing the original candidates."""
    if symbol not in alternatives(source, plan):
        raise ValueError("outside the eligible Design frontier")
    extra = extract(source, symbol)["candidates"][0]
    expanded = deepcopy(plan)
    expanded["validation_order"].append(symbol)
    expanded["design_order"].append(symbol)
    expanded["candidates"].append(extra)
    n = len(expanded["validation_order"])
    expanded["constraints"]["candidates"] = expanded["validation"]["requested"] = n
    validate_plan(expanded)
    return expanded


def write(plan, dest, symbols):
    """Recompute the plan binding of every emitted pipeline before admission."""
    validate_plan(plan)
    payload = json.dumps(plan, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    key = sha256(payload.encode()).hexdigest()
    dest.write_text(payload)
    for symbol in symbols:
        suffix = "" if symbol == plan["validation_order"][0] else "." + symbol
        pipeline = build_pipeline(plan, key, symbol)
        dest.with_suffix(suffix + ".pipeline.json").write_text(serialize(pipeline))
