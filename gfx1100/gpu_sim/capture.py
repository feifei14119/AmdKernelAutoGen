"""Freeze predictions for an operator-independent hardware suite."""

import subprocess
import sys
import tempfile
from pathlib import Path

from .bounds import pure
from .engine import simulate
from .isa import parse
from .profile import GFX, WMMA, check, digest, save


def forecast(p):
    from hw_prob.gpu_sim_prob.mixed import body, cases

    forecasts = {}
    for key, _ in cases("transfer"):
        src = ".Lwindow:\n" + "\n".join(body(key))
        result = simulate(p, parse(src, branches={".Lwindow": True}), waves=4, cache="GL0")
        forecasts[key] = dict(
            source=digest(src), period=result["period"], converged=result["converged"]
        )
    return dict(
        profile=digest(p),
        transfer=forecasts,
        trace={k: pure(p, k, 12) for k in [WMMA, *p["lds_service"]]},
    )


def measure(p, *, gpu=False):
    check(gpu is True, "requires --gpu")
    d = Path(tempfile.mkdtemp(prefix="gfx1100-sim-"))
    print(d, file=sys.stderr, flush=True)
    save(d / "prediction.json", forecast(p))
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "hw_prob.gpu_sim_prob",
            "suite",
            "--gpu",
            "--out",
            d / "samples",
        ],
        cwd=GFX,
        check=True,
    )
    return d
