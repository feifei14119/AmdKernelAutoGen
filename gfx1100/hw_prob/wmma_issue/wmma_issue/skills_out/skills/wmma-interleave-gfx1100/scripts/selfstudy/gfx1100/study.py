"""Run experiment families on the GPU and store the timelines.

  python3 -m selfstudy.gfx1100.study wmma single ... [--batch 24] [--dry] [--force]
  python3 -m selfstudy.gfx1100.study --cases NAME[,NAME...] [--no-save]

Without family names every family runs.  Only cases without a result (or with
an error) run unless --force.  --cases runs just the named cases (always, in
one kernel per --batch; families are found automatically) and prints their
issue cycles - the tool for debugging a single probe; --no-save keeps raw/
unchanged.  --dry only assembles, and assembles every case (measured or not).
Measurements are append-only: --force / --cases on cases already recorded in the
bundled results stop with a hint (use a copy via SELFSTUDY_RESULTS, --no-save, or
SELFSTUDY_OVERWRITE=1 when the case definition changed on purpose).

Results: $SELFSTUDY_RESULTS/raw/<family>.json.gz  ({case: result}); default ./results
Work dirs (kernels, traces): $SELFSTUDY_WORK (default <tmp>/selfstudy_<target>)
"""
from __future__ import annotations

import os
import sys
import time

from . import capture, experiments, kernel, paths, provenance

RAW = paths.RAW
WORK = paths.WORK


def run_family(fam: str, batch: int = 24, dry: bool = False, only=None, force: bool = False,
               save: bool = True) -> dict:
    cases = experiments.FAMILIES[fam]()
    done = paths.load_raw(fam)
    legacy = []
    if not dry:
        for c in cases:
            if c.name not in done or force or only is not None:
                continue
            previous = done[c.name].get("provenance")
            if not previous:
                legacy.append(c.name)
            elif (previous.get("case_signature") != provenance.case_signature(c) or
                  previous.get("environment_hash") != provenance.digest(provenance.environment())):
                raise RuntimeError("{}: recorded inputs changed; use a new case name or rerun a copy with --force".format(c.name))
    if legacy:
        print("[{}] {} legacy records lack provenance; retained for analysis, cannot validate a release".format(fam, len(legacy)), flush=True)
    if only is not None:
        todo = [c for c in cases if c.name in only]
    else:
        todo = [c for c in cases if dry or force or c.name not in done or done[c.name].get("error")]
    if not dry and save:
        paths.guard_overwrite("study " + fam, [c.name for c in todo if c.name in done and not done[c.name].get("error")])
    print("[{}] {} cases, {} to run".format(fam, len(cases), len(todo)), flush=True)
    chunks = [[c for c in todo if c.threads == t][b:b + batch]
              for t in sorted({c.threads for c in todo})
              for b in range(0, sum(c.threads == t for c in todo), batch)]
    for b, chunk in zip(range(0, batch * len(chunks), batch), chunks):
        name = "{}_{:03d}".format(fam, b // batch)
        t0 = time.time()
        if dry:
            capture.assemble(kernel.build(name, chunk), os.path.join(WORK, name))
            print("  {} assembled ({} cases)".format(name, len(chunk)), flush=True)
            continue
        res = capture.run(name, chunk, WORK, archive=save)
        bad = [n for n, r in res["cases"].items() if r.get("error")]
        done.update(res["cases"])
        if save:
            paths.save_raw(fam, done)
        print("  {} {} cases {:.1f}s errors={}".format(name, len(chunk), time.time() - t0, bad[:5]), flush=True)
        if only is not None:
            for n, r in res["cases"].items():
                print("    {}: {}".format(n, r["error"] or "W issue {} gaps {} iter {}".format(
                    r["w_issue"], r["w_gaps"], r["iter_cycles"])))
                for row in r["rows"] if not r["error"] else []:
                    if row["issue"] is not None and row["role"] not in ("ctrl", "branch", "fence"):
                        c = row["c"] if row["c"] is not None or row["role"] in ("W", "warm", "sentinel") \
                            else "@{}".format(row["issue"])
                        print("      c={:<5} {}".format(_fmt_c(c), row["text"]))
    failures = [c.name for c in todo if done.get(c.name, {}).get("error")]
    if failures and not dry:
        raise RuntimeError("capture failed for {} cases: {}".format(len(failures), failures[:5]))
    return done


def _fmt_c(c):
    if isinstance(c, str):
        return c
    return "W" if c is None else (int(c) if float(c).is_integer() else round(c, 2))


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return
    args = list(argv)

    def opt(flag):
        if flag not in args:
            return None
        i = args.index(flag)
        if i + 1 >= len(args):
            sys.exit("{} needs a value".format(flag))
        v = args[i + 1]
        del args[i:i + 2]
        return v
    batch = int(opt("--batch") or 24)
    only = opt("--cases")
    flags = {f for f in ("--dry", "--force", "--no-save") if f in args}
    args = [a for a in args if a not in flags]
    unknown = [a for a in args if a not in experiments.FAMILIES]
    if unknown:
        sys.exit("unknown families / options: {} (see --help)".format(" ".join(unknown)))
    if only is not None:
        names = set(only.split(","))
        owner = {}
        for fam in args or list(experiments.FAMILIES):
            for c in experiments.FAMILIES[fam]():
                if c.name in names:
                    owner.setdefault(fam, set()).add(c.name)
        missing = names - set().union(*owner.values()) if owner else names
        if missing:
            sys.exit("unknown cases: {}".format(" ".join(sorted(missing))))
        for fam, ns in owner.items():
            run_family(fam, batch, "--dry" in flags, only=ns, save="--no-save" not in flags)
        return
    for fam in args or list(experiments.FAMILIES):
        run_family(fam, batch, "--dry" in flags, force="--force" in flags)


if __name__ == "__main__":
    main(sys.argv[1:])
