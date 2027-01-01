"""Prior knowledge for the target: what is known before the self-study runs.

    python3 -m selfstudy.priors [--check]

File: priors.json in $SELFSTUDY_KNOWLEDGE (default <project>/knowledge).
The prob owns its configuration and SOURCES.md. Referenced source material is
looked up here first, then in $SELFSTUDY_ARCH_KNOWLEDGE (default <project>/../knowledge).
(schema "wmma-priors/1"; every key optional):

  {
    "schema": "wmma-priors/1",
    "target": {"lds_bytes": 65536},              # facts the assembler cannot tell (target.py)
    "reference_wmma": "wmma_f32_16x16x32_f16",   # WMMA class used by the generic families
    "classes": [                                 # extra instructions to probe and model
      {"name": "s_sleep_0", "family": "nop", "text": "s_sleep 0"}],
    "window_x": ["v_sin_f32", "s_sleep_0"],      # extra X for the WMMA window family (wmmawin)
    "facts": [                                   # claims checked against the measurements
      {"kind": "wmma_interval",   "wmma": "wmma_f32_16x16x32_f16", "value": 8},
      {"kind": "wmma_valu_slots", "wmma": "wmma_f32_16x16x32_*",   "value": [2, 3, 6, 7]},
      {"kind": "wmma_valu_free",  "wmma": "...", "value": 9},
      {"kind": "wmma_latency",    "wmma": "...", "value": 28},
      {"kind": "no_coissue",      "wmma": "*", "x": "v_add_f64"},      # X in a W window delays the next W
      {"kind": "coissue",         "wmma": "...", "x": "ds_load_b128", "min": 2},
      {"kind": "switch_gap",      "a": "...", "b": "...", "value": 7},
      {"kind": "hazard",          "wmma": "...", "test": "d_valu0", "valu": 4},   # or "max": 4 (measured <= 4)
      {"kind": "param",           "name": "dep.fwd.core", "value": 5},  # learned model parameter
                                  # (results/knowledge.json, dotted path); "value" [+ "tol"] or "min" / "max"
      {"kind": "illegal",         "opcode": "swmmac_f16_16x16x32_f16"},
      {"kind": "note",            "text": "free text, copied into the generated skill"}],
    "notes": ["free text, copied into the generated skill"]
  }

"wmma" / "a" / "b" accept a class name, a window-group name or a glob (fnmatch)
over class names.  Measurements always win: a fact is reported as confirmed,
contradicted (with the measured value) or unverified (nothing measured), and
the report goes into the patterns document and the generated skill.  Every X
named in a coissue / no_coissue fact is added to the window family.
"""
from __future__ import annotations

import fnmatch
import json
import os
import sys
from typing import Dict, List, Optional

from . import paths

SCHEMA = "wmma-priors/1"
ROOT = paths.PROJECT
DIR = os.environ.get("SELFSTUDY_KNOWLEDGE") or os.path.join(ROOT, "knowledge")
SHARED_DIR = os.environ.get("SELFSTUDY_ARCH_KNOWLEDGE") or os.path.join(os.path.dirname(ROOT), "knowledge")
KINDS = ("wmma_interval", "wmma_valu_slots", "wmma_valu_free", "wmma_latency", "no_coissue", "coissue",
         "switch_gap", "hazard", "param", "illegal", "note")

_data: Optional[Dict] = None


def source_dirs() -> List[str]:
    """Knowledge roots in lookup order: prob-specific, then architecture-wide."""
    return list(dict.fromkeys(os.path.abspath(d) for d in (DIR, SHARED_DIR)))


def source_path(rel: str) -> str:
    """Resolve a registered source; keep missing paths relative to the prob root."""
    for directory in source_dirs():
        candidate = os.path.normpath(os.path.join(directory, rel))
        if os.path.exists(candidate):
            return candidate
    return os.path.abspath(os.path.join(DIR, rel))


FILE = os.path.join(DIR, "priors.json")


def load() -> Dict:
    global _data
    if _data is None:
        _data = {}
        if os.path.exists(FILE):
            with open(FILE) as f:
                _data = json.load(f)
            bad = [x.get("kind") for x in _data.get("facts", []) if x.get("kind") not in KINDS]
            if bad:
                raise SystemExit("{}: unknown fact kinds {} (known: {})".format(FILE, bad, ", ".join(KINDS)))
    return _data


def target() -> Dict:
    return load().get("target", {})


def classes() -> List[Dict]:
    return load().get("classes", [])


def facts() -> List[Dict]:
    """Facts of priors.json plus the "fact" of every theory claim (tagged with "claim": id;
    "override": status when the claim's evidence overrides the automatic check)."""
    from . import theory
    out = list(load().get("facts", []))
    for c in theory.claims():
        if c.get("fact"):
            ev = c.get("evidence", {})
            extra = {"override": ev["status"]} if ev.get("override") and ev.get("status") else {}
            out.append(dict(c["fact"], claim=c["id"], **extra))
    return out


def window_x() -> List[str]:
    d = load()
    xs = list(d.get("window_x", []))
    xs += [f["x"] for f in facts() if f.get("kind") in ("coissue", "no_coissue") and "x" in f]
    return list(dict.fromkeys(xs))


def notes() -> List[str]:
    d = load()
    return list(d.get("notes", [])) + [f["text"] for f in d.get("facts", []) if f.get("kind") == "note"]


def check_fact(f: Dict, p: Dict):
    """(status, measured) of one fact against patterns p."""
    k = f["kind"]
    got: Dict[str, object] = {}
    ok = None
    if k.startswith("wmma_"):
        key = {"wmma_interval": "interval", "wmma_valu_slots": "valu_slots",
               "wmma_valu_free": "valu_free", "wmma_latency": "latency"}[k]
        for w in _match(f["wmma"], p):
            got[w] = p["classes"][w]["issue"].get(key)
        ok = [v == f["value"] for v in got.values() if v is not None]
    elif k in ("coissue", "no_coissue"):
        for w in _match(f.get("wmma", "*"), p):
            g = p["classes"][w]["group"]
            win = p["groups"][g]["window"].get(f["x"])
            if win is not None:
                got[g] = win["capacity"]
        caps = [_cap(v) for v in got.values()]
        ok = [c == 0 for c in caps] if k == "no_coissue" else [c >= f.get("min", 1) for c in caps]
    elif k == "switch_gap":
        ga = {p["classes"][w]["group"] for w in _match(f["a"], p)}
        gb = {p["classes"][w]["group"] for w in _match(f["b"], p)}
        for a in ga:
            for b in gb:
                v = p["groups"][a]["interval"] if a == b else p["switch"].get("{}|{}".format(a, b), {}).get("gap")
                if v is not None:
                    got["{}|{}".format(a, b)] = v
        ok = [v == f["value"] for v in got.values()]
    elif k == "hazard":
        for w in _match(f["wmma"], p):
            h = p["classes"][w]["hazard"].get(f["test"])
            if h and h["status"] == "measured":
                got[w] = h["valu"]
        if "max" in f:
            ok = [v is not None and v <= f["max"] for v in got.values()]
        else:
            ok = [v == f["valu"] for v in got.values()]
    elif k == "param":
        v = _param(f["name"])
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            got[f["name"]] = v
            if "value" in f:
                ok = [abs(v - f["value"]) <= f.get("tol", 0)]
            else:
                ok = [f.get("min", v) <= v <= f.get("max", v)]
    elif k == "illegal":
        name = f["opcode"][2:] if f["opcode"].startswith("v_") else f["opcode"]
        if name in p["illegal_opcodes"]:
            got[name], ok = "illegal", [True]
        elif name in p["classes"]:
            got[name], ok = "executes", [False]
        else:
            ok = []
    status = "unverified" if not ok else "confirmed" if all(ok) else "contradicted"
    return status, got


# --- checking against the exported patterns -----------------------------------
def _match(pat: str, p: Dict) -> List[str]:
    if pat in p["classes"]:
        return [pat]
    if pat in p["groups"]:
        return list(p["groups"][pat]["members"])
    return sorted(fnmatch.filter(p["classes"], pat))


def _param(name: str):
    if not os.path.exists(paths.KNOWLEDGE):
        return None
    with open(paths.KNOWLEDGE) as f:
        d = json.load(f)
    d = d.get("params", d)
    for part in name.split("."):
        if not isinstance(d, dict) or part not in d:
            return None
        d = d[part]
    return d


def _cap(v) -> Optional[int]:
    if v is None:
        return None
    return 8 if v == ">=8" else int(v)


def check(p: Dict) -> List[Dict]:
    """[{fact, status, measured}] for every fact (priors.json and theory claims) against patterns p."""
    out = []
    for f in facts():
        if f["kind"] == "note":
            continue
        status, got = check_fact(f, p)
        r = {"fact": f, "status": f.get("override", status), "measured": got}
        if "override" in f and f["override"] != status:
            r["auto"] = status
        out.append(r)
    return out


def markdown(report: List[Dict]) -> List[str]:
    if not report and not notes():
        return []
    L = ["## 7. 先验知识核对", "",
         "来自 prob 专属 `knowledge/priors.json`"
         "与 `theory/claims.json`（来源列为 claim id）。"
         "实测优先：confirmed = 与实测一致；contradicted = 与实测不符"
         "（按实测排布，并复查先验来源）；unverified = 没有对应的测量，只能作为参考。"
         "claim 的 evidence 复核过（override）时以复核结论为准，括号里是自动核对的结果。", ""]
    if report:
        L += ["| 来源 | 先验 | 结论 | 实测 |", "|---|---|---|---|"]
        for r in report:
            f = {k: v for k, v in r["fact"].items() if k not in ("note", "claim", "override")}
            m = ", ".join("{}={}".format(k, v) for k, v in sorted(r["measured"].items())[:6])
            if len(r["measured"]) > 6:
                m += " …（共 {} 项）".format(len(r["measured"]))
            L.append("| {} | `{}`{} | {} | {} |".format(
                "`{}`".format(r["fact"]["claim"]) if r["fact"].get("claim") else "priors.json",
                json.dumps(f, ensure_ascii=False),
                                                    "<br>" + r["fact"]["note"] if r["fact"].get("note") else "",
                                                    r["status"] + (" （自动：{}，已复核）".format(r["auto"])
                                                                   if r.get("auto") else ""), m or "-"))
        L.append("")
    for n in notes():
        L.append("- " + n)
    if notes():
        L.append("")
    return L


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return
    d = load()
    print("{}: {}".format(FILE, "found" if d else "not found (no priors)"))
    if d:
        print("  {} classes, {} window X, {} facts".format(len(classes()), len(window_x()), len(d.get("facts", []))))
    if "--check" in argv:
        from . import patterns
        for r in check(patterns.build()):
            print("  {:12s} {} {}".format(r["status"], json.dumps(r["fact"], ensure_ascii=False), r["measured"]))


if __name__ == "__main__":
    main(sys.argv[1:])
