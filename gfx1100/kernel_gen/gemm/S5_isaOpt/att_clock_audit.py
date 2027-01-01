"""Offline comparison with archived, same-dispatch shader clock ranges."""
import json
import sqlite3
from pathlib import Path

from hw_prob.gpu_sim_prob.att_raw import clock_windows
from asm_opt.core import require


def replay(folder):
    lines = (folder/"out").read_text().splitlines()
    require(lines[-1] == "DONE 0", "incomplete dispatch")
    samples = list(map(int,lines[-4].split()))
    require(len(samples) == 384 and min(samples[::2]) > 0, "bad shader samples")
    low, high = min(samples[::2]), max(samples[::2])
    ui, = folder.glob("ui_output*")
    stamps = [line.split() for line in (folder/"log").read_text().splitlines()
              if line.startswith("STAMP ")]
    require(len(stamps) == 192, "missing shader stamps")
    for index, (_, rep, tg, wave, _, start, stop, external) in enumerate(stamps):
        cycles = (int(stop)-int(start)) % (1 << 20)
        require(int(rep) == 0 and 4*int(tg)+int(wave) == index and 0 < cycles < (1 << 19)
                and samples[2*index:2*index+2] == [cycles, int(external)], "clock mismatch")
    db, = folder.glob("*/*.db")
    with sqlite3.connect(db.resolve().as_uri()+"?mode=ro&immutable=1", uri=True) as conn:
        last, = conn.execute("select max(dispatch_id) from rocpd_kernel_dispatch").fetchone()
    require(last == int(ui.name.split("_")[-1]), "dispatch mismatch")
    rows = [clock_windows(p) for p in sorted(ui.glob("se*_wv*.json"))]
    require(len(rows) == 6, "need six complete waves")
    for row in rows:
        row.update(run=folder.name, min_sclk=low, max_sclk=high,
                   within_range=low <= row["estimated_sclk"] <= high)
    return rows


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    print(json.dumps([row for d in parser.parse_args().folders for row in replay(d)], indent=2))
