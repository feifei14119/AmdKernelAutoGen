"""Theory stage: knowledge derived from the prior material without running the GPU.

    python3 -m selfstudy.theory extract      # prob + architecture PDFs -> text with page markers
    python3 -m selfstudy.theory check        # validate claims.json, run the assembler checks
    python3 -m selfstudy.theory verify       # status of every claim against the measurements

Directory: $SELFSTUDY_THEORY, default <project>/theory/

  *.md            topic documents written by the agent (slots, MSB, scale, hazards, waitcnt, method ...)
  claims.json     every conclusion of the documents, one record each (schema "wmma-claims/1")
  sources/        extracted text of the PDFs (`extract`; page markers "=== page N ==="); never distributed
  evidence/       hand-made hardware results that claims cite (copied into the skill)

claims.json:

  {"schema": "wmma-claims/1", "target": "gfx1100", "claims": [
    {"id": "scale.src_ignores_msb",            unique, <topic>.<name>
     "topic": "scale", "doc": "scale-operands.md",
     "statement": "...",                       one sentence, Chinese
     "sources": [{"path": "manual/X.pdf", "page": 123, "section": "11.3.7"}],   prob knowledge/, then shared ../knowledge/
     "verify": "none" | "assembler" | "hw",
     "fact": {...},                            optional: a priors fact (priors.KINDS), checked automatically
     "asm": {"accept": ["..."], "reject": ["..."]},   for verify = assembler
     "test": {"kind": "timing" | "correctness", "cases": {...}, "expect": [...]},
                                               for verify = hw without a fact: an executable test
                                               (claimtest.py; run by the pipeline step claimtest)
     "probe": "...",                           plan in words when no test can be written yet
     "evidence": {"status": "confirmed" | "contradicted" | "unverified",
                  "cases": ["case names or files"], "note": "...",
                  "override": true}}                 filled in after a hardware test / review
  ]}

Status: none -> derived; assembler -> confirmed / contradicted from llvm-mc;
hw -> from the claim test (results/claim_tests.json), else the fact against wmma_patterns.json,
else from evidence, else unverified.
evidence.override = true: the evidence status wins over the test / fact (the agent re-measured or
explained the automatic result); the note is shown next to the measured values either way.
`check` lists the hw claims that still have only a probe plan: write a test for them.
`verify` writes results/verification.json; the skill generator turns it into references/verification.md.
"""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Dict, List, Optional

from . import paths

SCHEMA = "wmma-claims/1"
ROOT = paths.PROJECT
DIR = os.environ.get("SELFSTUDY_THEORY") or os.path.join(ROOT, "theory")
FILE = os.path.join(DIR, "claims.json")
VERIFY_KINDS = ("none", "assembler", "hw")
STATUSES = ("derived", "confirmed", "contradicted", "unverified")
REPORT = os.path.join(paths.RESULTS, "verification.json")

_data: Optional[Dict] = None


def load() -> Dict:
    global _data
    if _data is None:
        _data = {}
        if os.path.exists(FILE):
            with open(FILE) as f:
                _data = json.load(f)
    return _data


def claims() -> List[Dict]:
    return load().get("claims", [])


def docs() -> List[str]:
    return sorted(f for f in os.listdir(DIR) if f.endswith(".md")) if os.path.isdir(DIR) else []


# --- extract --------------------------------------------------------------------
def extract() -> List[str]:
    """Prob and shared PDFs -> sources/<stem>.txt; local relative paths take priority."""
    from . import priors
    try:
        import pypdf
    except ImportError:
        raise SystemExit("extract needs pypdf: pip install --target /tmp/pylib pypdf; "
                         "then PYTHONPATH=/tmp/pylib:$PYTHONPATH")
    pdfs = {}
    for directory in priors.source_dirs():
        for root, dirs, files in os.walk(directory):
            dirs.sort()
            for name in sorted(files):
                if name.lower().endswith(".pdf"):
                    src = os.path.join(root, name)
                    pdfs.setdefault(os.path.relpath(src, directory), src)
    destinations = {}
    for rel, src in sorted(pdfs.items()):
        dst = os.path.join(DIR, "sources", os.path.splitext(os.path.basename(rel))[0] + ".txt")
        if dst in destinations:
            raise ValueError("PDFs {} and {} would both write {}".format(destinations[dst], src, dst))
        destinations[dst] = src
    out = []
    os.makedirs(os.path.join(DIR, "sources"), exist_ok=True)
    for dst, src in destinations.items():
        r = pypdf.PdfReader(src)
        with open(dst, "w") as fh:
            for i, page in enumerate(r.pages, 1):
                fh.write("=== page {} ===\n{}\n".format(i, page.extract_text() or ""))
        out.append("{} ({} pages) -> {}".format(os.path.relpath(src, ROOT), len(r.pages), os.path.relpath(dst, ROOT)))
    return out


# --- check ----------------------------------------------------------------------
def problems() -> List[str]:
    """Format errors of claims.json (empty list = valid)."""
    from . import priors
    d = load()
    if not d:
        return []
    errs = []
    if d.get("schema") != SCHEMA:
        errs.append("schema must be {!r}".format(SCHEMA))
    seen = set()
    have_docs = set(docs())
    for c in claims():
        cid = c.get("id", "?")
        if cid in seen:
            errs.append("{}: duplicate id".format(cid))
        seen.add(cid)
        if not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_.]+", cid):
            errs.append("{}: id must be <topic>.<name> (lower case)".format(cid))
        for k in ("topic", "statement", "verify"):
            if not c.get(k):
                errs.append("{}: missing {}".format(cid, k))
        if c.get("verify") not in VERIFY_KINDS:
            errs.append("{}: verify must be one of {}".format(cid, VERIFY_KINDS))
        if c.get("doc") and c["doc"] not in have_docs:
            errs.append("{}: doc {} not found in {}".format(cid, c["doc"], DIR))
        if not c.get("sources"):
            errs.append("{}: no sources".format(cid))
        for s in c.get("sources", []):
            if not s.get("path") or not os.path.exists(priors.source_path(s["path"])):
                errs.append("{}: source {} not found under {}".format(cid, s.get("path"), priors.source_dirs()))
        if c.get("fact") and c["fact"].get("kind") not in priors.KINDS:
            errs.append("{}: fact kind {} unknown".format(cid, c["fact"].get("kind")))
        if c.get("verify") == "assembler" and not (c.get("asm", {}).get("accept") or c.get("asm", {}).get("reject")):
            errs.append("{}: verify = assembler needs asm.accept / asm.reject".format(cid))
        if c.get("verify") == "hw" and not (c.get("fact") or c.get("test") or c.get("probe") or c.get("evidence")):
            errs.append("{}: verify = hw needs a fact, a test, a probe plan or evidence".format(cid))
        if c.get("test"):
            from . import claimtest
            errs += claimtest.problems(c)
        ev = c.get("evidence")
        if ev and ev.get("status") not in STATUSES:
            errs.append("{}: evidence.status must be one of {}".format(cid, STATUSES))
    return errs


def assembler_status(c: Dict):
    from . import target
    acc, rej = c["asm"].get("accept", []), c["asm"].get("reject", [])
    lines = acc + rej
    bad = target.bad_lines(lines) if lines else set()
    wrong = [l for i, l in enumerate(acc) if i in bad] + [l for i, l in enumerate(rej, len(acc)) if i not in bad]
    return ("contradicted" if wrong else "confirmed"), {"unexpected": wrong} if wrong else {}


# --- verify ---------------------------------------------------------------------
def verify(patterns: Dict = None) -> List[Dict]:
    """[{id, topic, doc, statement, verify, status, measured}] for every claim."""
    from . import claimtest, priors
    if patterns is None and os.path.exists(os.path.join(paths.RESULTS, "wmma_patterns.json")):
        with open(os.path.join(paths.RESULTS, "wmma_patterns.json")) as f:
            patterns = json.load(f)
    tests = claimtest.load().get("claims", {}) if patterns else {}
    out = []
    for c in claims():
        measured: Dict = {}
        v = c["verify"]
        tr = tests.get(c["id"]) if c.get("test") else None
        if v == "none":
            status = "derived"
        elif v == "assembler":
            status, measured = assembler_status(c)
        elif tr and tr["status"] != "unverified" and not c.get("evidence", {}).get("override"):
            status = tr["status"]
            measured = {"test": "; ".join("{}：{} vs {} {}".format(x["expect"], x["lhs"], x["rhs"],
                                                                  "✓" if x["ok"] else "✗")
                                          for x in tr["checks"] if x["ok"] is not None)}
            if c.get("evidence", {}).get("note"):
                measured["note"] = c["evidence"]["note"]
        elif c.get("fact") and patterns:
            status, measured = priors.check_fact(c["fact"], patterns)
            if c.get("evidence") and (status == "unverified" or c["evidence"].get("override")):
                status = c["evidence"]["status"]
            if c.get("evidence", {}).get("note"):
                measured = dict(measured, note=c["evidence"]["note"])
        elif c.get("evidence"):
            status = c["evidence"]["status"]
            measured = {k: c["evidence"][k] for k in ("cases", "note") if c["evidence"].get(k)}
        else:
            status = "unverified"
        out.append({"id": c["id"], "topic": c["topic"], "doc": c.get("doc", ""), "statement": c["statement"],
                    "verify": v, "status": status, "measured": measured, "sources": c.get("sources", []),
                    "probe": c.get("probe", ""), "tested": bool(tr and tr["status"] != "unverified")})
    return out


def summary(report: List[Dict]) -> Dict[str, int]:
    return {s: sum(1 for r in report if r["status"] == s) for s in STATUSES}


def _src(s: Dict) -> str:
    t = s["path"].split("/")[-1]
    if s.get("section"):
        t += " §" + str(s["section"])
    if s.get("page"):
        t += " p." + str(s["page"])
    return t


def markdown(report: List[Dict]) -> str:
    L = ["# 理论推导与实测核对（{}）".format(paths.TARGET), "",
         "理论知识由 Agent 阅读先验资料（手册、设计方图表、经验）推导，不经真机；每条结论的核对方式："
         "none = 方法 / 定义，无需验证（derived）；assembler = 用汇编器确认；hw = 用真机实测确认。"
         "状态：confirmed 一致，contradicted 与实测不符（**以实测为准**，排布时不要用该结论），"
         "unverified 尚无实测（作为参考使用，必要时上机确认）。", ""]
    s = summary(report)
    L += ["共 {} 条：derived {}，confirmed {}，contradicted {}，unverified {}。".format(
        len(report), s["derived"], s["confirmed"], s["contradicted"], s["unverified"]), ""]
    bad = [r for r in report if r["status"] == "contradicted"]
    if bad:
        L += ["## 与实测不符的结论（务必看）", ""]
        for r in bad:
            L.append("- `{}`：{} —— 实测：{}".format(r["id"], r["statement"], _measured(r)))
        L.append("")
    for topic in sorted({r["topic"] for r in report}):
        rs = [r for r in report if r["topic"] == topic]
        doc = next((r["doc"] for r in rs if r["doc"]), "")
        L += ["## {}{}".format(topic, "（详见 theory/{}）".format(doc) if doc else ""), "",
              "| id | 结论 | 来源 | 核对 | 状态 | 实测 / 待测 |", "|---|---|---|---|---|---|"]
        for r in rs:
            L.append("| `{}` | {} | {} | {} | {} | {} |".format(
                r["id"], r["statement"].replace("|", "\\|"), "; ".join(_src(x) for x in r["sources"]),
                r["verify"], r["status"], (_measured(r) or r["probe"] or "-").replace("|", "\\|")))
        L.append("")
    return "\n".join(L) + "\n"


def _measured(r: Dict) -> str:
    m = r["measured"]
    if not m:
        return ""
    items = sorted(m.items())
    t = ", ".join("{}={}".format(k, v) for k, v in items[:4])
    return t + (" …（共 {} 项）".format(len(items)) if len(items) > 4 else "")


def main(argv):
    if not argv or argv[0] in ("-h", "--help") or argv[0] not in ("extract", "check", "verify"):
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    cmd = argv[0]
    if cmd == "extract":
        for line in extract():
            print(line)
        return 0
    n_docs = len([d for d in docs() if d != "README.md"])
    print("{}: {}".format(FILE, "{} claims, {} topic documents (+ README)".format(len(claims()), n_docs)
                          if load() else "not found (no theory stage yet)"))
    errs = problems()
    for e in errs:
        print("  error:", e)
    if errs:
        return 1
    plans = [c["id"] for c in claims() if c["verify"] == "hw" and not (c.get("fact") or c.get("test")
                                                                       or c.get("evidence"))]
    if plans:
        print("  note: {} hw claims have only a probe plan (write a test): {}".format(len(plans), " ".join(plans)))
    rep = verify() if cmd == "verify" else [r for r in verify({}) if r["verify"] != "hw"]
    for r in rep:
        if cmd == "verify" or r["verify"] == "assembler":
            print("  {:12s} {:9s} {} {}".format(r["status"], r["verify"], r["id"], _measured(r)))
    if cmd == "verify":
        print("  summary:", summary(rep))
    else:
        hw = [c for c in claims() if c["verify"] == "hw"]
        print("  summary (none + assembler, checked now):", summary(rep))
        print("  hw claims: {} (fact {}, test {}, evidence only {}) - judged by `theory verify` after the "
              "measurements".format(len(hw), sum(bool(c.get("fact")) for c in hw), sum(bool(c.get("test")) for c in hw),
                                    sum(bool(c.get("evidence")) and not (c.get("fact") or c.get("test")) for c in hw)))
    if cmd == "verify":
        os.makedirs(paths.RESULTS, exist_ok=True)
        with open(REPORT, "w") as f:
            json.dump(rep, f, indent=1, ensure_ascii=False)
        print("wrote", REPORT)
    return 1 if any(r["status"] == "contradicted" and r["verify"] == "assembler" for r in rep) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
