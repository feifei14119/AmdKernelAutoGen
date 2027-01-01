#!/usr/bin/env python3
"""GEMM entry point. Keep each command independent of unrelated stages."""

import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT / "S1_design")]


def main():
    if sys.argv[1:2] == ["preschedule"]:
        from S4_preSchedule import main as preschedule_main
        return preschedule_main(sys.argv[2:])
    if sys.argv[1:2] == ["algorithm"]:
        from S0_algorithm.__main__ import main as explain
        return explain(sys.argv[2:])
    if sys.argv[1:2] == ["online"]:
        from contextlib import nullcontext
        from S5_isaOpt.source_guard import observe
        live = "--gpu" in sys.argv or "--dry-run" in sys.argv
        with observe(ROOT) if live else nullcontext():
            from workflow.online import main as online_main
            return online_main(sys.argv[2:])
    if sys.argv[1:2] == ["offline"]:
        from workflow.offline import main as offline_main

        return offline_main(sys.argv[2:])
    from workflow.manual import main as manual_main
    return manual_main()


if __name__ == "__main__":
    if sys.argv[1:2] != ["offline"]:
        os.chdir(ROOT)
    try:
        sys.exit(main())
    except (KeyError, ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit("GEMM workflow: " + str(exc))
