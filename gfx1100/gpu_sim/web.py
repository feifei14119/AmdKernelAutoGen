"""Self-contained timeline. One row per event to preserve overlapping service."""

import json

from .profile import ROOT, check


def render(result, tail=None):
    check(result.get("events"), "timeline requires an instruction loop")
    data = dict(result)
    if tail:
        start = max(e["iteration"] for e in data["events"]) + 1 - tail
        data["events"] = [e for e in data["events"] if e["iteration"] >= start]
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False).replace(
        "<", "\\u003c"
    )
    return (ROOT / "timeline.html").read_text().replace("/*DATA*/", payload)
