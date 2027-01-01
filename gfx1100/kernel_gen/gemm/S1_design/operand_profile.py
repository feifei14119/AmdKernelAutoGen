"""Reduce independent register-placement probes to translation-invariant classes."""

from hashlib import sha256
from itertools import product
import json
from statistics import median
from math import isfinite

ISA = "v_wmma_f32_16x16x16_f16"


def extract(paths):
    runs = []
    for path in paths:
        raw = path.read_bytes()
        x = json.loads(raw)
        if (x["isa"], x["mode"], x["unit"], x["waves"], x["tg"]) != (
            ISA,
            2,
            "GFX SCLK/instruction",
            4,
            48,
        ):
            raise ValueError("operand layout ABI mismatch")
        rows = {}
        for row in x["rows"]:
            if row["chains"] not in (4, 6):
                continue
            key = (row["chains"], *[i % 4 for i in row["bases"]])
            expected = (16, [1, 1]) if key[0] == 4 else (18, [3, 4])
            if key in rows or (row["length"], row["sources"]) != expected:
                raise ValueError("operand layout panel drift")
            rows[key] = row["cycles"]
        runs.append(
            dict(
                sha256=sha256(raw).hexdigest(),
                ticks=x["ticks_sha256"],
                cycles=[
                    rows[key] for key in product((4, 6), range(4), range(4), range(4))
                ],
            )
        )
    return dict(
        source="gpu_sim_prob/operand_layout",
        isa=ISA,
        mode=2,
        waves=4,
        unit="GFX SCLK/instruction",
        modulus=4,
        runs=runs,
    )


def reduce_layout(capture, floor):
    if (
        capture["isa"],
        capture["mode"],
        capture["waves"],
        capture["unit"],
        capture["modulus"],
    ) != (ISA, 2, 4, "GFX SCLK/instruction", 4):
        raise ValueError("invalid operand layout calibration")
    runs = capture["runs"]
    if len(runs) < 3 or len({r["ticks"] for r in runs}) != len(runs):
        raise ValueError("need independent operand layout captures")
    for r in runs:
        if len(r["cycles"]) != 128 or any(
            not isfinite(x) or x <= 0 for x in r["cycles"]
        ):
            raise ValueError("invalid operand throughput")
    observations = [median(xs) for xs in zip(*(r["cycles"] for r in runs), strict=True)]
    classes = {}
    for (chains, a, b, c), value in zip(
        product((4, 6), range(4), range(4), range(4)), observations, strict=True
    ):
        key = ((b - a) % 4, (c - a) % 4)
        if chains == 4:
            classes.setdefault(key, round(value))
        if classes[key] < floor or abs(classes[key] - value) >= 0.5:
            raise ValueError(
                "operand layout not invariant across translations or validation sources"
            )
    return dict(
        isa=ISA,
        mode=2,
        waves=4,
        modulus=4,
        classes=[[b, c, v] for (b, c), v in sorted(classes.items())],
    )


if __name__ == "__main__":
    from pathlib import Path
    import sys

    print(json.dumps(extract(map(Path, sys.argv[1:])), indent=2))


def product_class(hw, waves, isa, order, pad):
    """Best measured relative class applicable to a packed product."""
    layout = hw.get("operand_layout")
    if (
        not layout
        or waves != layout["waves"]
        or isa != layout["isa"]
        or order != "rcr"
        or pad
    ):
        return None
    modulus = layout["modulus"]
    # Each eight-register fragment and each four-register transfer leaves
    # the next group's phase unchanged. Constrain destination pair alignment.
    return min(
        (
            (cost, b + (c - b) % modulus, b, c)
            for b, c, cost in layout["classes"]
            if c % 2 == 0
        ),
        default=None,
    )


STORE_POLICY = "xor8-row-translation-v1"


def store_period(chunks, threads):
    """P packs advance by an integral multiple of eight rows.

    Translation then commutes with the XOR on the low three row bits.
    """
    from math import gcd

    return chunks * 8 // gcd(chunks * 8, threads)


GLOBAL_POLICY = "whole-row-scalar-stride-v1"


def global_period(chunks, threads):
    """Smallest number of TG packs advancing by a whole number of rows."""
    from math import gcd

    return chunks // gcd(chunks, threads)


def global_bases(rows, chunks, threads):
    count, partial = divmod(rows * chunks, threads)
    if partial:
        return count + 1
    return min(count, global_period(chunks, threads))


def stride_steps(period, start, stop):
    """Number of pointer advances in a half-open interval of full packs."""
    if type(period) is not int or period < 1 or not 0 <= start < stop:
        raise ValueError("invalid pack interval")
    return (stop - 1) // period - (max(1, start) - 1) // period


def compress(ir, hw, reserved, addresses, chunks, threads):
    """Minimize scalar work among layouts that clear the register deficit."""
    if hw.get("global_addressing") != GLOBAL_POLICY:
        return {}
    if reserved is None:
        reserved = ir["resources"]["vgpr_slot_allocation"]
    deficit = reserved + addresses - hw["vgpr_limit"]
    if deficit <= 0:
        return {}
    options = []
    for side, rows in zip("AB", ir["block_mnk"]):
        if side not in ir["rings"]:
            continue
        packs = rows * chunks // threads
        minimum = global_bases(rows, chunks, threads)
        # Multiples of the primitive period are also whole rows. Retaining
        # extra bases can amortize each rebase over several vector packs.
        choices = [(side, 0, 0, 0)]
        for owners in range(minimum, packs, minimum):
            if (side == "B" and ir.get("writeback", {}).get("b_permute_at") == "global_copy"
                    and (owners * threads // chunks) % 16):
                continue
            choices.append(
                (side, owners, packs - owners, stride_steps(owners, 0, packs))
            )
        options.append(choices)
    feasible = []
    for choice in product(*options):
        saved = sum(c[2] for c in choice)
        if saved >= deficit:
            periods = tuple((x, size) for x, size, _, _ in choice if size)
            feasible.append((sum(c[3] for c in choice), len(periods), -saved, periods))
    if not feasible:
        return {}
    steps, _, negative, periods = min(feasible)
    return dict(
        global_periods=dict(periods),
        global_saved=-negative,
        global_scalar_ops=2 * steps,
    )


def uncalibrated_addresses(bk, staged, repeats):
    """Staged copy/store vectors are already accounted for separately."""
    addresses = sum(bk // 8 if x in staged else n for x, n in zip("AB", repeats))
    return max(20, addresses + addresses % 2)


def placement(ir, hw, reserved=None):
    """Contract on *relative* residues only. The lowerer owns the register map."""
    if not hw.get("operand_layout") or "rings" not in ir:
        return None
    selected = product_class(
        hw,
        ir["waves_per_tg"],
        ir["instruction"].split()[0],
        ir["problem"]["layout"],
        ir["lds_pad"],
    )
    if not selected:
        return None
    layout = hw["operand_layout"]
    modulus = layout["modulus"]
    cost, holes, b, c = selected
    chunks = ir["block_mnk"][2] // 8
    threads = 32 * layout["waves"]
    period = (
        store_period(chunks, threads)
        if hw.get("store_addressing") == STORE_POLICY
        else None
    )

    def staged_addresses(rows):
        packs = (rows * chunks + threads - 1) // threads
        return chunks + packs + (min(period, packs) if period else packs)

    addresses = sum(
        staged_addresses(rows)
        if side in ir["rings"]
        else len(ir["fragment_depths"][side])
        for side, rows in zip("AB", ir["block_mnk"])
    )
    # Two lane-dependent bases per K pack on the paired side, one otherwise.
    if "lds_pair_axis" in ir:
        addresses += chunks
    stride = compress(ir, hw, reserved, addresses, chunks, threads)
    return dict(
        **stride,
        modulus=modulus,
        relative=[0, b, c],
        cycles=cost,
        holes=holes,
        addresses=addresses - stride.get("global_saved", 0),
        **({"store_period": period} if period and ir["rings"] else {}),
        mode=layout["mode"],
        isa=layout["isa"],
    )
