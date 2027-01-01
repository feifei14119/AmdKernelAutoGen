"""Single-process warmed, decoded CPU costs, excluding I/O and compilation."""

from timeit import repeat
from statistics import median
import json
from gpu_sim.profile import load, ROOT, read
from gpu_sim.engine import simulate
from gpu_sim.fast import Model, State, steady
from gpu_sim.isa import parse


def measure():
    profile = load()
    model = Model(profile)
    path = ROOT / "examples"
    spec = read(path / "core.json")
    loop = parse((path / spec["file"]).read_text(), spec["entry"], spec["branches"])
    packets = parse("\n".join(read(ROOT.parent / "asm_opt/examples/packets.json")["instructions"]))
    rows = []
    for code, steps in ((packets, 1), (loop, spec["steps"])):
        ops = list(map(model.compile, code))

        def once():
            s = State()
            for op in ops:
                s.step(op)
            return max(s.clock, s.tail) / steps

        def bench(f, n):
            f()
            return median(repeat(f, number=n, repeat=7)) * 1e6 / n

        rows.append(
            dict(
                length=len(code),
                steps=steps,
                fast_us=bench(once, 100),
                steady_us=bench(lambda: steady(ops, steps), 20),
                detailed_us=bench(
                    lambda: simulate(
                        profile, code, steps=steps, active_wgps=48 if steps > 1 else 1
                    ),
                    1,
                ),
                step_us=bench(lambda: State().step(ops[0]), 500),
            )
        )
    return rows


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
