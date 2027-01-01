"""Map proven paths to gpu_sim. No issue, latency or queue model lives here."""

from dataclasses import replace

from gpu_sim.engine import simulate as execute
from gpu_sim.isa import decode, encoded_size
from gpu_sim import create_state

from ..core import require
from ..group.proof import DS
from ..isa import FP16_WMMA


def simulate(
    code, profile, period=1, warmup=2, limit=9, loop=True, positions=None, pcs=None, addresses=None
):
    require(code and period > 0 and 0 <= warmup <= limit - 3, "invalid simulation bounds")
    positions = positions if positions is not None else list(range(len(code)))
    require(len(positions) == len(code), "bad dynamic path")
    result = dict(
        coverage="unsupported",
        advisory_rank=False,
        promotion=False,
        unit="sclk/step" if loop else "sclk",
        converged=False,
        period=period,
        interval=None,
        spans=[],
        cycle=None,
        stalls={},
        unknown=[],
        priority=0,
    )
    if profile.device is None:
        return result | dict(unknown=["gpu_sim disabled"])
    try:
        decoded = []
        pc = 0
        addr = {}
        for i, x in enumerate(code):
            if pcs is not None:
                pc = pcs[positions[i]]
            taken = x.op == "s_branch" or (
                x.op.startswith("s_cbranch")
                and (loop or i + 1 < len(code))
                and positions[(i + 1) % len(code)] != positions[i] + 1
            )
            inst = decode(x.text, pc, taken=taken, dep_mode=x.dep_mode)
            decoded.append(inst)
            pc += inst.size
            if addresses and str(x.id) in addresses:
                addr[str(i)] = addresses[str(x.id)]
        if loop:
            r = execute(
                profile.device,
                decoded,
                **profile.launch,
                iterations=max(4, limit),
                steps=period,
                addresses=addr,
            )
        else:
            state = create_state(profile.device, detail=False, **profile.launch)
            for j, inst in enumerate(decoded):
                state.step(inst, addresses=addr.get(str(j)))
            r = state.finish()
    except (KeyError, ValueError) as error:
        return result | dict(unknown=[str(error)])
    score = r["period" if loop else "elapsed_sclk"]
    return result | dict(
        coverage="partial" if r["coverage"] != "modeled" else "supported",
        advisory_rank=r["advisory_rank"] if loop else r["status"] == "experimental",
        diagnostics=r["diagnostics"],
        status=r["status"],
        converged=r["converged"] if loop else True,
        interval=score if loop else None,
        priority=score,
        stalls=r["stalls"],
        first_sclk=r["first_sclk"],
        spans=r["periods"],
        unknown=r["warnings"],
        launch=profile.launch,
        model=profile.info["gpu_sim"],
        profile=profile.info["profile"],
    )


def evaluate(p, domain, order, fixes, profile, cfg):
    paths = domain.get("loops", [])
    summaries = []
    pcs = []
    pc = domain.get("pc", 0)
    for j in order:
        pcs.append(pc)
        pc += encoded_size(fixes.get(j, p.code[j].text))
    for path in paths:
        code = [p.code[order[j]] for j in path["positions"]]
        if fixes:
            code = [replace(x, text=fixes[x.id]) if x.id in fixes else x for x in code]
        summaries.append(
            dict(
                name=path["name"],
                **simulate(
                    code,
                    profile,
                    path["period"],
                    cfg["warmup"],
                    cfg["max_periods"],
                    positions=path["positions"],
                    pcs=pcs,
                    addresses=domain.get("addresses"),
                ),
            )
        )
    # Diagnostic archive only. Matching opcode order cannot certify actual operands.
    refs = []
    for w in domain.get("references", []):
        seq = [order[i] for i in w["positions"]]
        pattern = "".join(
            "D" if p.code[i].op == DS else "M" if p.code[i].op == FP16_WMMA else "?" for i in seq
        )
        compatible = all(
            [i for i in seq if p.code[i].op == op]
            == [i for i in w["positions"] if p.code[i].op == op]
            for op in (FP16_WMMA, DS)
        )
        row = profile.lookup(pattern, w["threads"]) if compatible and "?" not in pattern else None
        refs.append(
            dict(
                pattern=pattern,
                threads=w["threads"],
                preserves_relative_order=compatible,
                same_operands=compatible,  # Legacy spelling, relative order only.
                usage="diagnostic_only",
                reference=row["iteration_interval"] if row else None,
            )
        )
    return dict(
        paths=summaries, windows=refs, priority=max((s["priority"] for s in summaries), default=0)
    )
