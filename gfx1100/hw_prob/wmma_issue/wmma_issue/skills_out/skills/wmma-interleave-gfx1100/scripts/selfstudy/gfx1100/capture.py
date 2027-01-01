"""Assemble a probe kernel, capture one-wave ATT with rocprofv3, and turn the
decoded trace into per-case issue timelines.

Issue cycle of a traced instruction = time + stall (decoded wave tuple
[time, category, stall, duration, code_line]). ``s_set_vgpr_msb`` produces no
ATT token; it shows up with ``issue=None`` in the timeline.
"""
from __future__ import annotations

import json
from collections import Counter
import os
import re
import statistics
import subprocess
import tempfile
import uuid
from typing import Dict, List, Optional, Sequence

from . import kernel as K
from . import paths, provenance, target

HERE = paths.HERE
CORE = paths.CORE
DEVEL = paths.DEVEL
LLVM = paths.LLVM
_OBJ = re.compile(r"^\s+(\S.*?)\s*//\s*([0-9A-Fa-f]+):")


def runner() -> str:
    """HIP launcher executable; built from runner.cpp into the work dir on first use."""
    pre = os.environ.get("SELFSTUDY_RUNNER")
    if pre:
        return pre
    exe = os.path.join(paths.WORK, "runner")
    signature = provenance.digest({"source": provenance.file_hash(paths.RUNNER_SRC),
                                   "environment": provenance.environment(), "flags": ["-O2", paths.TARGET]})
    stamp = exe + ".json"
    if os.path.exists(exe) and os.path.exists(stamp) and json.load(open(stamp)).get("signature") == signature:
        return exe
    os.makedirs(paths.WORK, exist_ok=True)
    env = dict(os.environ)
    hipcc = os.environ.get("HIPCC")
    if not hipcc:
        # a pip ROCm SDK keeps the link-time libamdhip64.so in the devel tree only
        root = next((r for r in (DEVEL, CORE) if os.path.exists(os.path.join(r, "bin", "hipcc"))), None)
        hipcc = os.path.join(root, "bin", "hipcc") if root else "hipcc"
        if root:
            env.update(HIP_PATH=root, ROCM_PATH=root)
    r = subprocess.run([hipcc, "-O2", "--offload-arch=" + paths.TARGET, paths.RUNNER_SRC, "-o", exe],
                       capture_output=True, text=True, env=env)
    if r.returncode:
        raise RuntimeError("building runner failed ({}); set HIPCC or SELFSTUDY_RUNNER:\n{}".format(
            hipcc, r.stderr[-800:]))
    paths.atomic_json(stamp, {"signature": signature})
    return exe


def assemble(k: K.Kernel, out_dir: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    s = os.path.join(out_dir, k.name + ".s")
    o = os.path.join(out_dir, k.name + ".o")
    co = os.path.join(out_dir, k.name + ".co")
    with open(s, "w") as f:
        f.write(k.text())
    subprocess.run([os.path.join(LLVM, "clang"), "-x", "assembler", "-target", "amdgcn-amd-amdhsa",
                    "-mcpu=" + paths.TARGET, "-mcode-object-version=6", "-c", s, "-o", o],
                   check=True, capture_output=True, text=True)
    subprocess.run([os.path.join(LLVM, "ld.lld"), "-shared", o, "-o", co],
                   check=True, capture_output=True, text=True)
    return co


def objdump(co: str) -> List[tuple]:
    txt = subprocess.run([os.path.join(LLVM, "llvm-objdump"), "-d", "--mcpu=" + paths.TARGET, co],
                         check=True, capture_output=True, text=True).stdout
    return [(int(m.group(2), 16), m.group(1).split()[0]) for m in map(_OBJ.match, txt.splitlines()) if m]


@paths.serialized_gpu
def capture(co: str, symbol: str, out_dir: str, groups: int = 1024, launches: int = 4,
            cu: int = 1, timeout: int = 300, threads: int = 32) -> str:
    """Run rocprofv3 ATT; returns the decoded ui_output directory."""
    target.require_current()
    env = dict(os.environ)
    env["PATH"] = os.path.join(CORE, "bin") + ":" + env.get("PATH", "")
    env["LD_LIBRARY_PATH"] = ":".join(p for p in (os.path.join(DEVEL, "lib"), os.path.join(CORE, "lib"),
                                                  env.get("LD_LIBRARY_PATH")) if p)
    env.update(HSA_USE_SVM="0", HSA_XNACK="0", HSA_COREDUMP_PATTERN="/dev/null")
    d = os.path.join(out_dir, "att-" + uuid.uuid4().hex[:12])
    cmd = ["rocprofv3", "--att", "--att-simd-select", "0", "--att-target-cu", str(cu),
           "--att-library-path", os.path.join(DEVEL, "lib"),
           "--kernel-include-regex", "^{}$".format(symbol),
           "--kernel-iteration-range", "[{0}-{0}]".format(launches), "-d", d, "--",
           runner(), co, symbol, str(groups), str(launches), str(threads)]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    with open(os.path.join(out_dir, "rocprof.log"), "w") as f:
        f.write(" ".join(cmd) + "\n" + r.stdout + r.stderr)
    paths.atomic_json(os.path.join(out_dir, "capture.json"),
                      {"command": cmd, "groups": groups, "launches": launches, "threads": threads,
                       "cu": cu, "simd": 0, "returncode": r.returncode, "trace_directory": d})
    if r.returncode:
        raise RuntimeError("rocprofv3 rc={}: {}".format(r.returncode, r.stderr[-800:]))
    for root, _d, files in os.walk(d):
        if "code.json" in files and _waves(root):
            return root
    return None


def capture_retry(co: str, symbol: str, out_dir: str, groups: int = 1024, launches: int = 4,
                  tries=((1, 1024), (0, 1024), (2, 2048), (1, 4096)), threads: int = 32) -> str:
    """The traced CU/SIMD does not always receive a wave; retry other CUs."""
    for cu, g in tries:
        ui = capture(co, symbol, out_dir, groups=g, launches=launches, cu=cu, threads=threads)
        if ui:
            return ui
    raise RuntimeError("no wave traced on any tried CU for " + symbol)


def _waves(ui: str):
    out = []
    for f in sorted(os.listdir(ui)):
        if re.match(r"se\d+_.*wv\d+\.json$", f):
            with open(os.path.join(ui, f)) as fh:
                w = json.load(fh)["wave"]
            out.append((f, w))
    return out


def timelines(k: K.Kernel, co: str, ui: str, drop_head: int = 2, drop_tail: int = 1) -> Dict[str, Dict]:
    """Per case: positions [(line_idx, issue_rel_median, stall_median, min, max)], iteration span."""
    with open(os.path.join(ui, "code.json")) as f:
        code = json.load(f)["code"]
    rows = {r[2]: r for r in code}
    emitted = [i for i, ln in enumerate(k.lines) if ln.role != "label"]
    od = objdump(co)
    if len(od) != len(emitted):
        raise RuntimeError("objdump has {} insts, kernel emitted {}".format(len(od), len(emitted)))
    addr2line = {a: emitted[j] for j, (a, _m) in enumerate(od)}
    vaddrs = [r[5] for r in code if r[5]]
    delta = min(vaddrs) - od[0][0]
    waves = _waves(ui)
    if not waves:
        raise RuntimeError("no waves in " + ui)
    _f, wave = max(waves, key=lambda fw: len(fw[1].get("instructions", ())))
    seq = []
    for t, cat, stall, dur, cl in wave["instructions"]:
        r = rows.get(cl)
        if not r or not r[5]:
            continue
        li = addr2line.get(r[5] - delta)
        if li is None:
            continue
        seq.append((li, t + stall, stall, dur))
    # split into per-case iterations: an iteration is everything of the case up
    # to and including its loop branch
    iters: Dict[str, List[List[tuple]]] = {}
    cur: List[tuple] = []
    for x in seq:
        ln = k.lines[x[0]]
        if not ln.case or ln.role == "ctrl" and ln.text.startswith("s_mov_b32 s32"):
            cur = []
            continue
        cur.append(x)
        if ln.role == "branch":
            iters.setdefault(ln.case, []).append([y for y in cur if k.lines[y[0]].role != "ctrl"
                                                  and k.lines[y[0]].role != "branch"])
            cur = []
    out = {}
    for c in k.cases:
        all_its = list(enumerate(iters.get(c.name, [])))
        its = all_its[drop_head:len(all_its) - drop_tail] if len(all_its) > drop_head + drop_tail + 2 else all_its
        if not its:
            out[c.name] = {"error": "no iterations traced"}
            continue
        shapes = Counter(tuple(x[0] for x in it) for _, it in its)
        shape = max(shapes, key=lambda sh: (shapes[sh], len(sh)))
        retained = [(i, it) for i, it in its if tuple(x[0] for x in it) == shape]
        dropped = [{"iteration": i, "reason": "instruction shape mismatch"} for i, it in its
                   if tuple(x[0] for x in it) != shape]
        considered = len(its)
        its = [it for _, it in retained]
        if not shape:
            out[c.name] = {"error": "no traced instruction in the body"}
            continue
        ref_i = next((j for j, li in enumerate(shape) if k.lines[li].role == "W"), 0)
        pos = []
        for j, li in enumerate(shape):
            rel = [it[j][1] - it[ref_i][1] for it in its]
            pos.append({"line": li, "issue": statistics.median(rel), "min": min(rel), "max": max(rel),
                        "stall": statistics.median(it[j][2] for it in its)})
        span = [b[0][1] - a[0][1] for (ia, a), (ib, b) in zip(retained, retained[1:]) if ib == ia + 1]
        quality = {"total_iterations": len(all_its), "considered_iterations": considered,
                   "retained_iterations": len(its), "discarded": dropped,
                   "adjacent_pairs": len(span), "wave": _f,
                   "valid": len(its) >= 3 and bool(span) and len(dropped) / considered <= .2}
        out[c.name] = {"positions": pos, "iters": len(its), "quality": quality,
                       "iterations": [{"id": i, "start": it[0][1],
                                       "issues": [x[1] - it[ref_i][1] for x in it]} for i, it in retained],
                       "iter_cycles": statistics.median(span) if span else None,
                       "jitter": max(p["max"] - p["min"] for p in pos)}
        if not quality["valid"]:
            out[c.name]["error"] = "insufficient complete adjacent iterations or excessive trace loss"
    return out


def case_view(k: K.Kernel, tl: Dict, case: str) -> List[Dict]:
    """Ordered rows for one case incl. untraced lines (issue None), with the
    issue relative to the latest WMMA (``c``) and group/role tags."""
    traced = {p["line"]: p for p in tl[case].get("positions", [])}
    rows, last_w = [], None
    for i, ln in enumerate(k.lines):
        if ln.case != case or ln.role in ("label", "pad"):
            continue
        p = traced.get(i)
        iss = p["issue"] if p else None
        if ln.role in ("W", "warm", "sentinel") and iss is not None:
            last_w = iss
        rows.append({"line": i, "text": ln.text, "role": ln.role, "group": ln.group, "item": ln.item,
                     "cls": ln.cls, "issue": iss, "stall": p["stall"] if p else None,
                     "min": p["min"] if p else None, "max": p["max"] if p else None,
                     "c": (iss - last_w) if (iss is not None and last_w is not None
                                             and ln.role not in ("W", "warm", "sentinel")) else None})
    return rows


def _align_cases(name: str, cases: Sequence[K.Case], out_dir: str) -> None:
    """Set Case.pad so that every case with ``align`` enters its loop at
    address = align (mod 64)."""
    for c in cases:
        c.pad = 0
    k = K.build(name, cases)
    od = objdump(assemble(k, out_dir))
    emitted = [i for i, ln in enumerate(k.lines) if ln.role != "label"]
    addr = {li: od[j][0] for j, li in enumerate(emitted)}
    shift = 0
    for c in cases:
        first = next(i for i, ln in enumerate(k.lines) if ln.case == c.name and ln.role
                     not in ("ctrl", "label", "pad"))
        a = addr[first] + shift
        if c.align is not None:
            c.pad = ((c.align - a) % 64) // 4
            shift += 4 * c.pad


def run(name: str, cases: Sequence[K.Case], out_root: str, archive: bool = True, **kw) -> Dict:
    import uuid
    out_dir = os.path.join(out_root, name + "-" + uuid.uuid4().hex[:12])
    if any(c.align is not None for c in cases):
        _align_cases(name, cases, out_dir)
    threads = {c.threads for c in cases}
    if len(threads) != 1:
        raise ValueError("{}: cases of one kernel need the same threads, got {}".format(name, sorted(threads)))
    k = K.build(name, cases)
    co = assemble(k, out_dir)
    manifest = provenance.start(k, co, cases)
    manifest["capture_options"] = kw
    ui = capture_retry(co, name, out_dir, threads=threads.pop(), **kw)
    manifest["trace_directory"] = ui
    manifest["capture"] = json.load(open(os.path.join(out_dir, "capture.json")))
    tl = timelines(k, co, ui)
    od = objdump(co)
    emitted = [i for i, ln in enumerate(k.lines) if ln.role != "label"]
    addr = {li: od[j][0] - od[0][0] for j, li in enumerate(emitted)}
    res = {"kernel": name, "cases": {}}
    for c in k.cases:
        t = tl[c.name]
        rows = case_view(k, tl, c.name) if "positions" in t else []
        for r_ in rows:
            r_["addr"] = addr.get(r_["line"])
        w = [r["issue"] for r in rows if r["role"] in ("W", "sentinel") and r["issue"] is not None]
        res["cases"][c.name] = {"meta": c.meta, "wmma": c.wmma, "wmmas": c.wmmas, "groups": c.groups, "stream": c.stream,
                                "pre": c.pre, "threads": c.threads, "iters": t.get("iters"), "jitter": t.get("jitter"),
                                "iter_cycles": t.get("iter_cycles"), "error": t.get("error"),
                                "quality": t.get("quality"), "iterations": t.get("iterations"),
                                "w_issue": w, "w_gaps": [b - a for a, b in zip(w, w[1:])],
                                "rows": rows}
    for c in cases:
        res["cases"][c.name]["provenance"] = {"schema": provenance.SCHEMA, "run_id": manifest["run_id"],
            "case_signature": manifest["cases"][c.name]["signature"],
            "environment_hash": manifest["environment_hash"]}
    if archive:
        provenance.archive(manifest, res)
    paths.atomic_json(os.path.join(out_dir, "result.json"), res)
    return res
