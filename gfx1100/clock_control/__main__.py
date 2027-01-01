"""Use a non-inherited DRM context as a bounded profiling lease."""
import argparse
import json
import sys
from . import check_temperature, device, standard, require, supervise, interruptible


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pci", required=True)
    p.add_argument("--mhz", type=int)
    p.add_argument("--seconds", type=int, default=60)
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args()
    with interruptible(), device(a.pci) as (ctx, path):
        mode = path / "power_dpm_force_performance_level"
        before = mode.read_text().strip()
        print(json.dumps(dict(pci=a.pci, mode=before, state=ctx.state(),
                              standard_mhz=ctx.sensor(8), memory_mhz=ctx.sensor(9),
                              peak_mhz=ctx.sensor(10))), file=sys.stderr, flush=True)
        if a.mhz is None:
            require(not a.command, "missing target")
            return 0
        require(a.command[:1] == ["--"] and len(a.command)>1, "use -- COMMAND")
        require(0 < a.seconds <= 3600 and before == "auto", "require auto policy and bounded timeout")
        check_temperature(path)
        try:
            with standard(ctx, a.mhz):
                print("STANDARD active", ctx.sensor(1), ctx.sensor(2), file=sys.stderr, flush=True)
                rc = supervise(ctx, path, a.command[1:], a.seconds)
        finally:
            require(mode.read_text().strip() == before, "DPM policy not restored")
            print("restored", before, file=sys.stderr, flush=True)
        return rc


if __name__ == "__main__":
    try:
        sys.exit(run())
    except (RuntimeError, OSError) as exc:
        sys.exit(str(exc))
