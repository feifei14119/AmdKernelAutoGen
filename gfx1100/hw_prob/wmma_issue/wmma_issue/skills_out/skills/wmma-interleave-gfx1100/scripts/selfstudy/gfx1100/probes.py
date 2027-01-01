"""Archive the source of every probe kernel this package runs on the GPU.

    python3 -m selfstudy.gfx1100.probes [--out DIR] [--check] [--assemble] [FAMILY ...]

The kernels are regenerated from the code (CPU only), grouped exactly as the
GPU drivers group them: study.py (24 cases per kernel, <family>_NNN.s),
hazard.py (hz_mode2_NNN.s / hz_launch_NNN.s) and hwcheck.py (hw_<class>.s).
The per-case code is identical to what was measured; study.py only runs the
cases that have no result yet, so the original kernels may have grouped the
same cases differently.

Output in DIR (default: $SELFSTUDY_PROBES, else <project>/probes/<target>):
  <family>.tar.gz   one .s per kernel (deterministic: re-running gives the same bytes)
  index.json        {family: {kernel file: [case or class names]}}

--check     regenerate and report families whose archive differs (nothing is written)
--assemble  also assemble every kernel with clang (needs the ROCm LLVM, no GPU)

Extract with `tar xzf DIR/<family>.tar.gz`; assemble one kernel the way the
runner does with capture.assemble or:
  clang -x assembler -target amdgcn-amd-amdhsa -mcpu=<target> -mcode-object-version=6 -c K.s -o K.o
  ld.lld -shared K.o -o K.co
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import subprocess
import tarfile
import tempfile
from typing import Dict, Iterator, List, Tuple

from . import capture, catalog, experiments, hazard, hwcheck, kernel, paths

DEFAULT_OUT = paths.PROBES_OUT or os.path.join(os.path.dirname(os.path.dirname(paths.HERE)), "probes", paths.TARGET)
BATCH = 24


def kernels(group: str) -> Iterator[Tuple[str, str, List[str]]]:
    """(file name, assembly text, cases) of every kernel of one archive group."""
    if group == "hazard":
        for mode in hazard.default_modes():
            tag = "mode{}".format(mode) if mode >= 0 else "launch"
            for i, b in enumerate(hazard.batches(catalog.names("wmma"))):
                k, _ = hazard.build("hz_probe", b, mode if mode >= 0 else None)
                yield "hz_{}_{:03d}.s".format(tag, i), k.text(), [w for w, _ in b]
    elif group == "hwcheck":
        for n in hwcheck.classes():
            yield "hw_{}.s".format(n), hwcheck.build(n).text(), [n]
    else:
        cases = experiments.FAMILIES[group]()
        for b in range(0, len(cases), BATCH):
            chunk = cases[b:b + BATCH]
            name = "{}_{:03d}".format(group, b // BATCH)
            if any(c.align is not None for c in chunk):
                with tempfile.TemporaryDirectory() as d:
                    capture._align_cases(name, chunk, d)     # the s_nop padding capture.run adds
            yield name + ".s", kernel.build(name, chunk).text(), [c.name for c in chunk]


def groups() -> List[str]:
    return list(experiments.FAMILIES) + ["hazard", "hwcheck"]


def pack(items: List[Tuple[str, str]]) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name, text in sorted(items):
                data = text.encode()
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), 0o644
                tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def unpack(path: str) -> Dict[str, str]:
    with tarfile.open(path, "r:gz") as tar:
        return {m.name: tar.extractfile(m).read().decode() for m in tar.getmembers()}


def assemble_all(items: List[Tuple[str, str]]) -> List[str]:
    bad = []
    with tempfile.TemporaryDirectory() as d:
        for name, text in items:
            s, o = os.path.join(d, name), os.path.join(d, name[:-2] + ".o")
            with open(s, "w") as f:
                f.write(text)
            r = subprocess.run([os.path.join(capture.LLVM, "clang"), "-x", "assembler", "-target",
                                "amdgcn-amd-amdhsa", "-mcpu=" + paths.TARGET, "-mcode-object-version=6",
                                "-c", s, "-o", o], capture_output=True, text=True)
            if r.returncode:
                bad.append("{}: {}".format(name, r.stderr.strip().splitlines()[0] if r.stderr.strip() else "?"))
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("families", nargs="*", help="default: every family plus hazard and hwcheck")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--assemble", action="store_true")
    a = ap.parse_args(argv)
    todo = a.families or groups()
    unknown = [g for g in todo if g not in groups()]
    if unknown:
        ap.error("unknown families: {}".format(", ".join(unknown)))
    idx_path = os.path.join(a.out, "index.json")
    index = json.load(open(idx_path)) if os.path.exists(idx_path) else {}
    differ, failed = [], []
    for g in todo:
        ks = list(kernels(g))
        items = [(n, t) for n, t, _ in ks]
        path = os.path.join(a.out, g + ".tar.gz")
        if a.check:
            if not os.path.exists(path) or unpack(path) != dict(items):
                differ.append(g)
        else:
            os.makedirs(a.out, exist_ok=True)
            with open(path, "wb") as f:
                f.write(pack(items))
            index[g] = {n: c for n, _, c in ks}
        if a.assemble:
            failed += ["{}/{}".format(g, b) for b in assemble_all(items)]
        print("  {:10s} {:4d} kernels {:6d} cases{}".format(g, len(ks), sum(len(c) for _, _, c in ks),
                                                         " DIFFERS" if g in differ else ""), flush=True)
    if not a.check:
        with open(idx_path, "w") as f:
            json.dump(index, f, indent=1, sort_keys=True)
    for b in failed:
        print("  assemble failed:", b)
    if a.check and differ:
        print("archive out of date: {}".format(", ".join(differ)))
    return 1 if (differ or failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
