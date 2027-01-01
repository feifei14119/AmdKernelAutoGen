"""Run manifests and signatures. Legacy records remain explicitly unversioned."""
from dataclasses import asdict
from functools import lru_cache
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import time
import uuid
from . import paths

SCHEMA = "wmma-run/2"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if os.path.isfile(path) else None


@lru_cache(maxsize=1)
def environment():
    versions = {}
    for name, exe in (("llvm", os.path.join(paths.LLVM, "llvm-mc")),
                      ("hipcc", os.path.join(paths.CORE, "bin", "hipcc")),
                      ("rocprof", os.path.join(paths.CORE, "bin", "rocprofv3"))):
        try:
            p = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15)
            versions[name] = {"path": os.path.realpath(exe), "output": (p.stdout + p.stderr).strip(),
                              "returncode": p.returncode}
        except (OSError, subprocess.TimeoutExpired) as e:
            versions[name] = {"error": str(e)}
    devices = {}
    for p in Path('/sys/class/drm').glob('card[0-9]*/device'):
        if not re.fullmatch(r'card\d+', p.parent.name):
            continue
        devices[str(p.resolve())] = {n: (p/n).read_text().strip() for n in ('vendor','device','revision') if (p/n).is_file()}
    decoder = {str(p.resolve()): [p.stat().st_size, p.stat().st_mtime_ns]
               for p in Path(paths.DEVEL, 'lib').glob('*att*') if p.is_file()}
    return {"target": paths.TARGET, "versions": versions, "devices": devices, "decoder": decoder,
            "kernel": os.uname().release,
            "visibility": {n: os.environ.get(n) for n in ('HIP_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','SELFSTUDY_CU_MASK')
                           if n != 'SELFSTUDY_CU_MASK' or os.environ.get(n)}}


def source_hash():
    return digest({p.name: file_hash(p) for p in sorted(Path(paths.HERE).glob('*.py'))} |
                  {"runner.cpp": file_hash(paths.RUNNER_SRC)})


def case_signature(case):
    from . import kernel
    definition = asdict(case)
    definition['pad'] = 0
    # Include the emitted ISA, ABI and setup, not just the case name.
    import copy
    normalized = copy.deepcopy(case)
    normalized.pad = 0
    return digest({"target": paths.TARGET, "definition": definition,
                   "assembly": kernel.build('signature', [normalized]).text()})


def start(kernel, co, cases):
    run_id = time.strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:12]
    env = environment()
    return {"schema": SCHEMA, "run_id": run_id, "target": paths.TARGET,
            "environment": env, "environment_hash": digest(env), "source_hash": source_hash(),
            "assembly_hash": hashlib.sha256(kernel.text().encode()).hexdigest(),
            "code_object_hash": file_hash(co),
            "cases": {c.name: {"signature": case_signature(c), "definition": asdict(c)} for c in cases}}


def archive(manifest, result):
    directory = os.path.join(paths.RESULTS, 'runs', manifest['run_id'])
    os.makedirs(directory, exist_ok=False)
    paths.atomic_json(os.path.join(directory, 'manifest.json'), manifest)
    paths.atomic_json(os.path.join(directory, 'records.json.gz'), result)


def step_signature(step, args):
    from . import priors, theory
    # Hash inputs, not generated reports/timestamps; raw changes invalidate downstream steps.
    files = [p for p in Path(paths.RESULTS, 'raw').glob('*.json*') if p.is_file()]
    names = ['target.json','wmma_forms.json','avail.json','wmma_hw.json']
    if step not in ('target','isa','avail','theory','hwcheck','smoke','study','hazard','claimtest'):
        names += ['wmma_hazard.json','claim_tests.json','smoke.json']
    if step not in ('target','isa','avail','theory','hwcheck','smoke','study','hazard','claimtest','fit'):
        names += ['knowledge.json']
    files += [Path(paths.RESULTS, n) for n in names]
    root = Path(paths.PROJECT)
    if step in ('validate','skill'):
        files += list((root/'tests').glob('*.py'))
    if step == 'skill':
        files += [Path(paths.RESULTS, n) for n in ('test_receipt.json','acceptance.json','wmma_patterns.json','other_instructions.json','port_status.json')]
    if step in ('rules','verify'):
        files += [Path(paths.RESULTS,'wmma_patterns.json')]
    files += list(Path(theory.DIR).glob('*.json'))
    files += list(Path(priors.DIR).glob('*.json'))
    files += [Path(priors.FILE), Path(priors.DIR, 'SOURCES.md')]
    files += [Path(priors.source_path(s['path'])) for c in theory.claims()
              for s in c.get('sources', []) if s.get('path')]
    return digest({"step": step, "args": args, "source": source_hash(), "environment": environment(),
                   "inputs": {str(p): file_hash(p) for p in sorted(set(files))}})


def require(ok, reason):
    if not ok:
        raise ValueError(reason)
