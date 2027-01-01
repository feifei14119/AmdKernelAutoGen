"""CPU-only lowering for the four dynamic full-tile GEMM structures."""

import re
from dataclasses import dataclass
from pathlib import Path

from asm_opt.core import digest, read, require, sha
from contract import load_candidate
from gemm_pipeline import build_pipeline

TEMPLATES = {
    ext: Path(__file__).resolve().parents[1] / stage / "templates"
    for ext, stage in (("hip", "S2_hip"), ("s", "S3_asm"))
}
# Indexed by LDS slots, values are BK, copy slots, prefetch tiles and stagger.
FAMILIES = {1: (32, 2, 2, 2), 2: (32, 2, 2, 2), 3: (16, 3, 4, 4), 4: (32, 2, 3, 2)}


@dataclass
class StaticInput:
    cand: dict
    pipe: dict
    bk: int
    slots: int


class Unsupported(ValueError):
    """Valid design outside the generation domain."""


def admit(plan, data, symbol):
    c = load_candidate(plan, symbol)
    p = build_pipeline(data, sha(plan), symbol)
    suffix = "" if symbol == data["validation_order"][0] else "." + symbol
    require(
        digest(p) == digest(read(plan.with_suffix(suffix + ".pipeline.json"))), "pipeline drift"
    )
    require(re.fullmatch(r"gemm_[A-Za-z0-9_]+", c["kernel_symbol"]), "invalid entry")
    if "rings" in p or p.get("schedule",{}).get("structure",{}).get("cells"):
        from S3_asm import product
        return product.admit(StaticInput(c, p, p["block_mnk"][2], p["lds_slots"]))
    slots = p["lds_slots"]
    if p["staged"] in ("", "A", "B"):
        from S3_asm import fragment
        return fragment.admit(StaticInput(c, p, p["block_mnk"][2], slots))
    if slots not in FAMILIES:
        raise Unsupported(f"unsupported lds_slots={slots}")
    bk, copy, prefetch, stagger = FAMILIES[slots]
    expected = dict(
        block_mnk=[96, 96, bk],
        wave_grid_mn=[2, 2],
        wave_mn=[48, 48],
        wave_repeat_mn=[3, 3],
        waves_per_tg=4,
        sub_k=16,
        staged="AB",
        allocation_policy="dedicated",
        lds_layout="xor16",
        lds_pad=0,
        copy_pack_bytes=16,
        fragment_sets=2,
        m_fast=False,
        tiles_per_round=1,
        instruction="v_wmma_f32_16x16x16_f16",
        copy_slots=copy,
        prefetch_tiles=prefetch,
        stagger=stagger,
        launch_contract=dict(
            tile=[96, 96, bk], shape="full_tiles", offset_bits=32, ld_multiple=[8, 8, 1]
        ),
    )
    wrong = {k: p[k] for k, v in expected.items() if p[k] != v}
    if wrong or (c["problem"]["dtype"], c["problem"]["layout"]) != ("fp16", "rcr"):
        raise Unsupported(f"requires fp16 rcr full tiles, incompatible fields {wrong}")
    require(
        c["threads"] == 128 and c["lds"] == slots * 2 * 96 * bk * 2 and c["grid"] == p["grid"],
        "resource drift",
    )
    return StaticInput(c, p, bk, slots)


def render(b, ext):
    if "rings" in b.pipe:
        from S3_asm import product
        return product.render(b, ext)
    text = _template(b, ext)
    if ext == "s" and b.pipe["staged"] == "AB":
        from asm_opt.depctr import protect
        return protect(text)
    return text


def _template(b, ext):
    if b.pipe["staged"] != "AB":
        from S3_asm import fragment
        return fragment.render(b, ext)
    text = (TEMPLATES[ext] / f"slots{b.slots}.{ext}.in").read_text()
    text = re.sub(
        r"^@include ([\w.]+)@\n", lambda m: (TEMPLATES[ext] / m[1]).read_text(), text, flags=re.M
    )
    for key, value in dict(
        kernel=b.cand["kernel_symbol"],
        symbol=b.cand["symbol"],
        bk=b.bk,
        slots=b.slots,
        stagger=b.pipe["stagger"],
    ).items():
        text = text.replace("@" + key + "@", str(value))
    require(not re.search(r"@include|@\w+@", text), "unexpanded template")
    return text


def layout(b, hip, asm):
    """Enumerate one tile. launch() separately bounds strides and byte offsets."""
    if "rings" in b.pipe:
        from S3_asm import product
        return product.layout(b, hip, asm)
    if b.pipe["staged"] != "AB":
        from S3_asm import fragment
        return fragment.layout(b, hip, asm)
    name = b.cand["kernel_symbol"]
    params = hip.split("void " + name + "(", 1)[-1].split(")", 1)[0]
    require(
        [" ".join(x.split()) for x in params.split(",")]
        == [
            "const _Float16* __restrict__ A",
            "const _Float16* __restrict__ B",
            "float* __restrict__ C",
            *("unsigned " + x for x in ("M", "N", "K", "lda", "ldb", "ldc")),
        ],
        "HIP ABI",
    )
    require(
        f".name: {name}\n" in asm
        and re.findall(r"\.offset: (\d+), +\.size: (\d+)", asm)
        == [(str(i), str(8 if i < 24 else 4)) for i in (0, 8, 16, 24, 28, 32, 36, 40, 44)],
        "ASM ABI",
    )
    for expr in (
        "return a + size_t(row) * lda + k_col;",
        "return b + size_t(col) * ldb + k_row;",
        "return c + size_t(row) * ldc + col;",
        f"#define TileK {b.bk}\n",
        f"#define BuffCnt {b.slots}\n",
        "const unsigned start_tile = (tg_id * kStagger) % tiles;",
        "i * kWmmaM + 2 * e + lane_half;",
        "j * kWmmaN + lane_row16;",
    ):
        require(expr in hip, "HIP address or layout drift: " + expr)
    packs = b.bk // 8
    cells = set()
    outputs = set()
    for tid in range(128):
        wave, lane = divmod(tid, 32)
        pack = tid % packs
        for row in range(tid // packs, 96, 128 // packs):
            swizzled = row ^ ((8 // packs) * pack)
            cells.add((pack, swizzled))
        for i in range(3):
            for j in range(3):
                for e in range(8):
                    outputs.add(
                        (
                            wave // 2 * 48 + i * 16 + 2 * e + lane // 16,
                            wave % 2 * 48 + j * 16 + lane % 16,
                        )
                    )
    require(cells == {(q, r) for q in range(packs) for r in range(96)}, "copy coverage")
    require(outputs == {(r, c) for r in range(96) for c in range(96)}, "output coverage")
    return dict(
        packs_per_operand=len(cells), outputs=len(outputs), abi_args=9, lds_bytes=b.cand["lds"]
    )
