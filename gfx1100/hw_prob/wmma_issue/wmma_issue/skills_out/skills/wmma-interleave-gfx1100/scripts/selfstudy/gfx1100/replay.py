"""Measure a real assembly block on the GPU (one wave, ATT) and compare it with
the self-learned model.

    python3 -m selfstudy.gfx1100.replay block.s [variant.s ...] [--no-fence] [--save out.json]

The block (LLVM syntax, e.g. llvm-objdump output or hand-written code with
s_set_vgpr_msb) becomes the body of a probe loop, so the reported timeline is
the steady state of the block repeated back to back. Before the loop the tool

  * renames SGPRs that collide with the probe kernel's reserved SGPRs;
  * points every memory descriptor / base (s_load base, s_buffer_load and
    buffer_* rsrc, global_* saddr, tensor_* groups) at the probe's valid ones;
  * sets every DS / VMEM address VGPR (physical register after MSB) to a valid
    lane address.

Data VGPRs keep whatever they hold: issue timing does not depend on values.
LDS addresses become conflict-free lane*16 patterns, so LDS bank conflicts of
the original kernel are not reproduced. Branches and labels are dropped.

Every variant file is measured in the same kernel (same CU, same session),
which makes A/B comparisons of reorderings exact to the cycle.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from typing import Dict, List, Optional, Tuple

from . import capture, paths
from . import model as M
from . import sim as S
from .kernel import Case

LLVM = paths.LLVM
RESERVED_SGPR = set(range(0, 2)) | set(range(8, 28)) | {32, 33, 96, 97}
SGPR_LIMIT = 106
_SREG = re.compile(r"(?<![\w\]])s(?:(\d+)|\[(\d+):(\d+)\])")
_VREG = re.compile(r"(v(\d+)|v\[(\d+):(\d+)\])(\s*/\*\s*(v(\d+)|v\[(\d+):(\d+)\])\s*\*/)?")
_OBJ = re.compile(r"^\s+(\S.*?)\s*//\s*[0-9A-Fa-f]+:")


_ENC = re.compile(r"//\s*[0-9A-Fa-f]{6,}:\s*((?:[0-9A-Fa-f]{8}\s*)+)$")


def clean(src: str) -> List[Tuple[str, Optional[List[str]]]]:
    """(instruction, objdump encoding words or None) of a block: comments,
    labels, directives and branches removed."""
    out = []
    for line in src.splitlines():
        m = _ENC.search(line)
        words = m.group(1).split() if m else None
        line = re.sub(r"//\s*[0-9A-Fa-f]{6,}:.*$", "", line)
        line = re.sub(r"(//|;).*$", "", line).strip()
        if not line or line.endswith(":") or line.startswith(".") or "<" in line.split()[0]:
            continue
        if line.split()[0].startswith(("s_cbranch", "s_branch", "s_endpgm", "s_setpc", "s_swappc")):
            continue
        out.append((re.sub(r"\s*/\*.*?\*/", "", line).strip(), words))
    return out


def _assemble(lines: List[str], d: str) -> Tuple[Optional[str], str]:
    s, o = os.path.join(d, "b.s"), os.path.join(d, "b.o")
    with open(s, "w") as f:
        f.write('.amdgcn_target "{}"\n.text\n'.format(paths.TRIPLE) + "\n".join(lines) + "\n")
    r = subprocess.run([os.path.join(LLVM, "clang"), "-x", "assembler", "-target", "amdgcn-amd-amdhsa",
                        "-mcpu=" + paths.TARGET, "-c", s, "-o", o], capture_output=True, text=True)
    return (None if r.returncode else o), r.stderr


def annotate(block: List[Tuple[str, Optional[List[str]]]]) -> Tuple[List[str], List[str]]:
    """(emitted lines, annotated disassembly). Lines the assembler rejects but
    whose objdump encoding is known are emitted as .long words (exact bits);
    the re-disassembly gives every VGPR its physical register (/*v<phys>*/)."""
    emit = [t for t, _w in block]
    with tempfile.TemporaryDirectory() as d:
        for _ in range(3):
            o, err = _assemble(emit, d)
            if o:
                break
            bad = {int(m.group(1)) - 3 for m in re.finditer(r"b\.s:(\d+):\d+: error", err)}
            fix = [i for i in bad if 0 <= i < len(emit) and block[i][1]]
            if not fix or len(fix) < len(bad):
                raise SystemExit("the block does not assemble for " + paths.TARGET + " (and no objdump encoding "
                                 "to fall back to):\n" + err[-1500:])
            for i in fix:
                emit[i] = ".long " + ", ".join("0x" + w for w in block[i][1])
        else:
            raise SystemExit("the block does not assemble for " + paths.TARGET + ":\n" + err[-1500:])
        txt = subprocess.run([os.path.join(LLVM, "llvm-objdump"), "-d", "--mcpu=" + paths.TARGET, o],
                             check=True, capture_output=True, text=True).stdout
    ann = [m.group(1) for m in map(_OBJ.match, txt.splitlines()) if m]
    if len(ann) != len(emit):
        raise SystemExit("re-disassembly gave {} instructions for {} lines".format(len(ann), len(emit)))
    return emit, ann


def operands(text: str) -> List[str]:
    parts = text.split(None, 1)
    if len(parts) < 2:
        return []
    ops, depth, cur = [], 0, ""
    for ch in parts[1]:
        if ch in "[(":
            depth += 1
        elif ch in "])":
            depth -= 1
        if ch == "," and depth == 0:
            ops.append(cur.strip())
            cur = ""
        else:
            cur += ch
    ops.append(cur.strip())
    return ops


def phys_vgpr(op: str) -> Optional[int]:
    m = _VREG.search(op)
    if not m:
        return None
    if m.group(5):
        return int(m.group(7) or m.group(8))
    return int(m.group(2) or m.group(3))


def _addr_slots(mn: str) -> List[int]:
    if mn.startswith("ds_"):
        if mn.startswith(("ds_store", "ds_write", "ds_add_u32", "ds_add_f32", "ds_max", "ds_min")) and "rtn" not in mn:
            return [0]
        return [1]
    if mn.startswith("global_load_async") or mn.startswith("global_load_lds") or mn.startswith("cluster_load_async"):
        return [0, 1]
    if mn.startswith(("global_store", "global_atomic")):
        return [0] if "atomic" not in mn or "rtn" not in mn else [1]
    if mn.startswith("global_load"):
        return [1]
    if mn.startswith(("buffer_",)):
        return [1]
    return []


def _desc(mn: str, ops: List[str]) -> List[Tuple[int, str]]:
    """(operand index, probe SGPR range) for memory descriptors / bases."""
    if mn.startswith("s_buffer_load") or mn.startswith("s_buffer_prefetch"):
        return [(1, "s[12:15]")]
    if mn.startswith("s_load") or mn.startswith("s_prefetch"):
        return [(1, "s[10:11]")]
    if mn.startswith("buffer_"):
        return [(2, "s[12:15]")]
    if mn.startswith(("global_", "cluster_")):
        idx = 2
        if len(ops) > idx and ops[idx] != "off" and _SREG.match(ops[idx]):
            return [(idx, "s[8:9]" if mn.startswith(("global_store", "global_atomic")) else "s[10:11]")]
        return []
    if mn.startswith("tensor_"):
        return [(0, "s[16:19]"), (1, "s[20:27]")]
    return []


def _sgpr_ranges(text: str):
    for m in _SREG.finditer(text):
        if m.group(1):
            yield int(m.group(1)), int(m.group(1))
        else:
            yield int(m.group(2)), int(m.group(3))


def prepare(block: List[Tuple[str, Optional[List[str]]]]) -> Tuple[List[str], List[str], List[str], List[str]]:
    """(setup lines, emitted body, body as seen by the model, notes)."""
    emit, ann = annotate(block)
    notes: List[str] = []
    body = [re.sub(r"\s*/\*.*?\*/", "", x).strip() for x in ann]
    raw = [e.startswith(".long") for e in emit]
    if any(raw):
        notes.append("{} line(s) emitted as .long (the assembler rejects their text form)".format(sum(raw)))
    # 1. descriptors -> probe descriptors
    for i, t in enumerate(body):
        mn = t.split()[0]
        ops = operands(t)
        if not _desc(mn, ops):
            continue
        if raw[i]:
            raise SystemExit("cannot redirect the descriptor of a .long line: " + t)
        for idx, rep in _desc(mn, ops):
            if idx < len(ops):
                ops[idx] = rep
        body[i] = mn + " " + ", ".join(ops)
        if mn.startswith("tensor_") and len(ops) > 2:
            notes.append("tensor op with gather groups: groups 2/3 keep their registers: " + t)
    # 2. SGPRs that collide with reserved ones -> free SGPRs (same width, aligned)
    desc_regs = {"s[12:15]", "s[10:11]", "s[8:9]", "s[16:19]", "s[20:27]"}
    used = set()
    for t in body:
        for a, b in _sgpr_ranges(t):
            used |= set(range(a, b + 1))
    free = [r for r in range(SGPR_LIMIT) if r not in used and r not in RESERVED_SGPR]
    remap: Dict[Tuple[int, int], Tuple[int, int]] = {}

    def alloc(w):
        al = 4 if w >= 4 else w
        for r in free:
            if r % al == 0 and all(x in free for x in range(r, r + w)):
                for x in range(r, r + w):
                    free.remove(x)
                return r
        raise SystemExit("no free SGPRs left to rename a reserved register")

    def sub(m):
        whole = m.group(0)
        if whole in desc_regs:
            return whole
        a, b = (int(m.group(1)),) * 2 if m.group(1) else (int(m.group(2)), int(m.group(3)))
        if not any(x in RESERVED_SGPR for x in range(a, b + 1)):
            return whole
        if (a, b) not in remap:
            n = alloc(b - a + 1)
            remap[(a, b)] = (n, n + b - a)
        n0, n1 = remap[(a, b)]
        return "s{}".format(n0) if a == b else "s[{}:{}]".format(n0, n1)

    for i, t in enumerate(body):
        mn, _, rest = t.partition(" ")
        new = (mn + " " + _SREG.sub(sub, rest)).strip()
        if raw[i] and new != t:
            raise SystemExit("cannot rename reserved SGPRs of a .long line: " + t)
        body[i] = new
    if remap:
        notes.append("renamed reserved SGPRs: " + ", ".join(
            "s[{}:{}]->s[{}:{}]".format(a, b, c, d) for (a, b), (c, d) in sorted(remap.items())))
    # 3. address VGPRs -> valid lane addresses
    setup = []
    done = set()
    for t in ann:
        mn = t.split()[0]
        ops = operands(t)
        for idx in _addr_slots(mn):
            if idx >= len(ops):
                continue
            p = phys_vgpr(ops[idx])
            if p is None or p in done:
                continue
            done.add(p)
            if p > 255:
                raise SystemExit("gfx1100 has no VGPR paging: v{}".format(p))
            setup.append("v_mov_b32 v{}, v2".format(p))
    writes_addr = [t for t in ann if t.split()[0].startswith("v_") and operands(t)
                   and phys_vgpr(operands(t)[0]) in done]
    if writes_addr:
        notes.append("the block writes address VGPRs (addresses drift from the initial lane pattern): "
                     + "; ".join(writes_addr[:3]))
    emitted = [e if r else b for e, r, b in zip(emit, raw, body)]
    return setup, emitted, body, notes


def measure(variants: Dict[str, list], fence: bool = True, iters: int = 12, tag: str = "replay") -> Dict:
    cases, meta = [], {}
    for name, block in variants.items():
        setup, emitted, body, notes = prepare(block)
        cname = re.sub(r"\W", "_", name)
        cases.append(Case(cname, stream=["!" + t for t in emitted], setup=setup, fence=fence, iters=iters,
                          vgprs=256, meta={"variant": name}))
        meta[cname] = {"body": body, "emitted": emitted, "notes": notes}
    res = capture.run(tag, cases, paths.WORK)
    out = {}
    for cname, r in res["cases"].items():
        rows = [x for x in r["rows"] if x["role"] == "item"]
        out[cname] = {"rows": [{"text": x["text"], "issue": x["issue"], "stall": x["stall"]} for x in rows],
                      "iter_cycles": r["iter_cycles"], "jitter": r["jitter"], "error": r.get("error"),
                      **meta[cname]}
    return out


def compare(r: Dict, loop: bool = True) -> str:
    """Measured vs model timeline of one replayed variant."""
    seq = S.parse_asm("\n".join(r["body"]))
    pred, why, per = S.timeline(seq, loop=loop)
    vis = [p for p in pred if p is not None]
    p0 = min(vis) if vis else 0
    meas = [x["issue"] for x in r["rows"]]
    m0 = next((m for m in meas if m is not None), 0)
    lines = ["   meas  model  diff  instruction    <- model reason"]
    wm, wp = [], []
    for x, p, m, w in zip(seq, pred, meas, why):
        pm = None if p is None else p - p0
        mm = None if m is None else m - m0
        d = "" if pm is None or mm is None else "%+d" % (pm - mm)
        if x["text"].startswith(("v_wmma", "v_swmmac")) and mm is not None:
            wm.append(mm)
            wp.append(pm)
        lines.append("  {:>5}  {:>5}  {:>4}  {}{}".format("-" if mm is None else "%g" % mm,
                                                         "-" if pm is None else pm, d, x["text"][:78],
                                                         ("    <- " + w) if w else ""))
    lines.append("")
    lines.append("measured WMMA gaps: {}".format([b - a for a, b in zip(wm, wm[1:])]))
    lines.append("model    WMMA gaps: {}".format([b - a for a, b in zip(wp, wp[1:])]))
    lines.append("iteration: measured {} cycles, model {:.1f}".format(r["iter_cycles"], per or 0))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="assembly blocks (LLVM syntax); each one is a variant")
    ap.add_argument("--no-fence", action="store_true", help="no s_wait_<cnt> 0 before the loop branch")
    ap.add_argument("--iters", type=int, default=12)
    ap.add_argument("--tag", default="replay", help="kernel name / work sub-directory")
    ap.add_argument("--save", help="write the measured timelines to this JSON file")
    ap.add_argument("--prepare-only", action="store_true", help="print the prepared loop body, do not run")
    ap.add_argument("--load", action="store_true",
                    help="files are JSON saved with --save: compare them with the current model, do not run")
    a = ap.parse_args(argv)
    if a.load:
        for f in a.files:
            for name, r in json.load(open(f)).items():
                print("== {}".format(name))
                print(compare(r) if not r.get("error") else "   error: " + r["error"])
                print()
        return
    variants = {}
    for f in a.files:
        variants[os.path.splitext(os.path.basename(f))[0]] = clean(open(f).read())
    if a.prepare_only:
        for name, block in variants.items():
            setup, emitted, body, notes = prepare(block)
            print("== {}\n-- setup\n{}\n-- body\n{}\n-- notes\n{}".format(
                name, "\n".join(setup), "\n".join(emitted), "\n".join(notes) or "(none)"))
        return
    res = measure(variants, fence=not a.no_fence, iters=a.iters, tag=a.tag)
    if a.save:
        with open(a.save, "w") as f:
            json.dump(res, f, indent=1)
    for name, r in res.items():
        print("== {}".format(name))
        if r.get("error"):
            print("   error:", r["error"])
            continue
        for n in r["notes"]:
            print("   note:", n)
        print(compare(r))
        print()


if __name__ == "__main__":
    main()
