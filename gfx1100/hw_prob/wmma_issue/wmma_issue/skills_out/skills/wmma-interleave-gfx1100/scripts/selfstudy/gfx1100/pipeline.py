"""One command from an empty results/ to the generated skill.

    python3 -m selfstudy.gfx1100.pipeline [--from STEP] [--to STEP] [--only STEP] [--force] [--dry] [--list]
                                          [--skill-out DIR] [--probes-out DIR]

Steps (G = needs the target GPU; every step is a separate process, so classes
dropped by an earlier step are gone for the later ones):

  target    detect assembler features of the target            results/target.json
  isa       discover WMMA opcodes and operand forms            results/wmma_forms.json
  avail     assemble every class, drop the unavailable ones    results/avail.json
  theory    validate theory/<target>/claims.json, assembler claims (no-op without a theory stage)
  hwcheck G run every WMMA class once, drop illegal opcodes    results/wmma_hw.json
  study   G every timing family (skips cases already measured) results/raw/
  hazard  G correctness probes (dependency distances)          results/wmma_hazard.json
  claimtest G hardware tests of theory claims ("test")         results/claim_tests.json
  fit       learn the model parameters                         results/knowledge.json
  evaluate  model accuracy over all cases (report only)
  patterns  WMMA pattern catalogue + prior-knowledge check     results/wmma_patterns.{md,json}
  verify    every theory claim against the measurements        results/verification.json
  rules     per-class rules of every other instruction         results/other_instructions.{md,json}
  probes    archive the source of every probe kernel           <project>/probes/<target>/
  skill     generate the self-contained skill                  <project>/skills_out/skills/wmma-interleave-<target>/

Resumable: finished steps are recorded in results/pipeline.json and skipped on
the next run; --force reruns them, --from / --to / --only select a range.
study / hazard / claimtest / hwcheck are resumable inside the step as well.
The bundled results record every step as done, so on them (or on a copy) a bare
`pipeline` does nothing: regenerate the documents with `--from patterns`, add new
cases with `--from study` (only unmeasured cases run).

Outputs: results/ follows $SELFSTUDY_RESULTS; the probes and skill steps write to
--probes-out / --skill-out (or $SELFSTUDY_PROBES / $SELFSTUDY_SKILL_OUT), else
into the project tree.  Point all three elsewhere to try the pipeline without
touching the bundled files.

--dry  no GPU: target, isa, avail, theory, then assemble every probe kernel, measured
       or not (study --dry, claimtest run --dry, probes --assemble into the scratch dir).
       Nothing is measured; target.json / wmma_forms.json / avail.json are rewritten
       (same content unless the toolchain changed).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

from . import paths, provenance

PKG = __package__ or "selfstudy." + os.path.basename(paths.HERE)
STATE = os.path.join(paths.RESULTS, "pipeline.json")
AVAIL = "import sys; from {} import catalog; d = catalog.write_available(); " \
        "print(sum(d.values()), 'of', len(d), 'classes assemble; missing:', " \
        "' '.join(k for k, v in d.items() if not v) or '-'); " \
        "sys.exit(0 if any(v and catalog.ALL[k].family == 'wmma' for k, v in d.items()) " \
        "else 'no WMMA class assembles for the target (LLVM too old?)')"

STEPS = [
    ("target", False, ["target", "--force"]),
    ("isa", False, ["isa"]),
    ("avail", False, None),
    ("theory", False, ["theory", "check"]),
    ("hwcheck", True, ["hwcheck"]),
    ("smoke", True, ["smoke"]),
    ("study", True, ["study"]),
    ("hazard", True, ["hazard"]),
    ("claimtest", True, ["claimtest", "run"]),
    ("calibrate", False, ["calibration"]),
    ("fit", False, ["fit"]),
    ("steady", False, ["throughput", "--report"]),
    ("evaluate", False, ["evaluate", "--worst", "0", "--check"]),
    ("report", False, ["report"]),
    ("patterns", False, ["patterns"]),
    ("verify", False, ["theory", "verify"]),
    ("rules", False, ["rules"]),
    ("validate", False, ["acceptance", "--run-tests"]),
    ("probes", False, ["probes"]),
    ("skill", False, ["skill"]),
]
NAMES = [s[0] for s in STEPS]


def command(step: str, args) -> list:
    if step == "avail":
        return [sys.executable, "-B", "-c", AVAIL.format(PKG)]
    args = list(args)
    if step == "fit" and os.path.exists(paths.KNOWLEDGE):
        args.append("--update")
    return [sys.executable, "-B", "-m", "{}.{}".format(PKG, args[0])] + args[1:]


def load_state() -> dict:
    if os.path.exists(STATE):
        with open(STATE) as f:
            return json.load(f)
    return {}


def save_state(st: dict) -> None:
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    paths.atomic_json(STATE, st)


def run(cmd: list) -> int:
    root = os.path.dirname(os.path.dirname(paths.HERE))
    env = dict(os.environ)
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    print("$ " + " ".join(cmd[2:] if cmd[1] == "-B" else cmd), flush=True)
    return subprocess.call(cmd, env=env)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="start", choices=NAMES)
    ap.add_argument("--to", choices=NAMES)
    ap.add_argument("--only", choices=NAMES)
    ap.add_argument("--force", action="store_true", help="rerun steps already recorded as done")
    ap.add_argument("--dry", action="store_true", help="assemble everything, no GPU")
    ap.add_argument("--experimental", action="store_true", help="allow output when validation fails; mark it experimental")
    ap.add_argument("--list", action="store_true", help="show the steps and their state")
    ap.add_argument("--skill-out", help="skill directory (sets SELFSTUDY_SKILL_OUT)")
    ap.add_argument("--probes-out", help="probe archive directory (sets SELFSTUDY_PROBES)")
    a = ap.parse_args(argv)
    if a.skill_out:
        os.environ["SELFSTUDY_SKILL_OUT"] = os.path.abspath(a.skill_out)
    if a.probes_out:
        os.environ["SELFSTUDY_PROBES"] = os.path.abspath(a.probes_out)
    st = load_state()
    if a.list:
        for n, gpu, _ in STEPS:
            record = st.get(n, {})
            status = record.get("status", "legacy/unversioned" if record.get("done") else "pending")
            print("{:9s} {:3s} {:20s} {}".format(n, "GPU" if gpu else "", status, record.get("done", "-")))
        return 0
    print("target {}  results {}".format(paths.TARGET, paths.RESULTS))
    if paths.RESULTS == paths.BUNDLED and not a.dry and not os.environ.get("SELFSTUDY_SKILL_OUT"):
        print("note: writing into the bundled results and the project skill; "
              "use SELFSTUDY_RESULTS / --skill-out / --probes-out for a trial run")
    if a.dry:
        plan = [command(n, args) for n, _, args in STEPS if n in ("target", "isa", "avail", "theory")]
        plan += [command("smoke", ["smoke", "--dry"]),
                 command("study", ["study", "--dry"]),
                 command("claimtest", ["claimtest", "run", "--dry"]),
                 command("probes", ["probes", "--assemble", "--out", os.path.join(paths.WORK, "probes_dry")])]
        for cmd in plan:
            rc = run(cmd)
            if rc:
                print("dry run failed (exit {})".format(rc))
                return rc
        print("dry run ok: every probe kernel assembles for {}".format(paths.TARGET))
        return 0
    i0 = NAMES.index(a.only or a.start or NAMES[0])
    i1 = NAMES.index(a.only or a.to or NAMES[-1])
    explicit = bool(a.only or a.start)
    for n, gpu, args in STEPS[i0:i1 + 1]:
        args = list(args) if args is not None else args
        if a.experimental:
            if n == "evaluate":
                args.remove("--check")
            if n in ("validate", "skill"):
                args.append("--experimental")
        signature = provenance.step_signature(n, args)
        if (st.get(n, {}).get("done") and st[n].get("signature") == signature
                and not (a.force or explicit)):
            print("[{}] done {} (skip; --force to rerun)".format(n, st[n]["done"]))
            continue
        # Invalidate all descendants before executing a changed upstream step.
        for later in NAMES[NAMES.index(n) + 1:]:
            st.pop(later, None)
        st[n] = {"status": "running", "signature": signature}
        save_state(st)
        t = time.time()
        rc = run(command(n, args))
        if rc != 0:
            st[n].update(status="failed", returncode=rc)
            save_state(st)
            print("[{}] failed (exit {}); fix it and rerun: python3 -m {}.pipeline --from {}".format(n, rc, PKG, n))
            return rc
        status = "executed"
        if n in ("validate", "skill"):
            from .acceptance import load
            status = load("acceptance.json").get("status", "experimental")
        st[n] = {"done": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.time() - t),
                 "status": status, "signature": provenance.step_signature(n, args)}
        save_state(st)
    return 0


if __name__ == "__main__":
    with paths.file_lock(STATE + ".lock"):
        sys.exit(main())
