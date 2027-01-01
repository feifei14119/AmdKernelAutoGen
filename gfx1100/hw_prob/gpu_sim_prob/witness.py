"""Falsification panel for one live VA counter under a full U->V dependency.

Generation and code-object verification run on the CPU. No policy changes.
"""

import re
import struct
import subprocess
from itertools import product
from pathlib import Path

import yaml

from .common import CORE, LLVM, require, sha
from .drain import KINDS
from .exposure import DRAIN, WAVES, bits, reg

ROOT = Path(__file__).parent
CLOCK = "hwreg(HW_REG_SHADER_CYCLES, 0, 20)"
MODE = "hwreg(26, 0, 2)"
STRIDE = 32
LAYOUTS = ((16, 24, 32, 40, 48), (41, 25, 8, 17, 33))


def panel():
    yield from product(
        ("vector", "matrix"), ("ds", "global"), (0, 1), (0, 1), (0, 1, 4, 12)
    )


def packed(k):
    return int.from_bytes(struct.pack("<ee", k, k + 1), "little")


def operands(pipe):
    if pipe == "vector":
        return ([0x1A2B3C4D], [], [0x355779AB], [0x67543210])
    return tuple([packed(i) for i in range(n, n + 16, 2)] for n in (1, 17, 33)) + (
        [bits(i) for i in range(49, 57)],
    )


def result(pipe):
    a, _b, x, c = operands(pipe)
    if pipe == "vector":
        u = (a[0] + c[0]) & 0xFFFFFFFF
        return [u], [(u + x[0]) & 0xFFFFFFFF]

    def dot(t):
        return sum(i * j for i, j in zip(range(t, t + 16), range(17, 33)))

    return tuple(
        [bits(i + v) for i in range(49, 57)] for v in (dot(1), dot(1) + dot(33))
    )


def body(row, wait):
    pipe, space, layout, same, gap = row
    require(row in panel() and wait in (0, 1), "invalid experiment")
    a, b, x, c, v = LAYOUTS[layout]
    require(
        len({r for i in (a, b, x, c, v) for r in range(i, i + 8) if 8 <= r < 56}) == 40,
        "operand overlap",
    )
    if same:
        v = c
    width = 8 if pipe == "matrix" else 1

    def compute(dst, src):
        if width == 1:
            return f"v_add_nc_u32 v{dst}, v{src}, v{c}"
        return f"{KINDS[pipe]} {reg(dst, 8)}, {reg(src, 8)}, {reg(b, 8)}, {reg(c, 8)}"

    def chunks(base):
        for i in range(0, width, 4):
            n = min(4, width)
            yield 32 * n, reg(base + i, n), i * 4

    def read(base, kind):
        addr = "v1, s[6:7]" if kind == "global" else "v1"
        return [
            f"{kind}_load_b{n} {r}, {addr} offset:{off}" for n, r, off in chunks(base)
        ]

    code = [
        f"s_setreg_imm32_b32 {MODE}, 2",
        "s_nop 3",
        "s_load_b128 s[4:7], s[0:1], null",
        "s_waitcnt 0",
        "v_lshlrev_b32 v1, 5, v0",
        "v_lshlrev_b32 v2, 7, v0",
        DRAIN,
    ]
    if space == "ds":
        code += read(56, "global") + ["s_waitcnt vmcnt(0)"]
        code += [f"ds_store_b{n} v1, {r} offset:{off}" for n, r, off in chunks(56)]
        code += ["s_waitcnt lgkmcnt(0)"]
    for base, data in zip((a, b, x, c), operands(pipe)):
        if data:
            code += [f"v_mov_b32 v{base + i}, 0x{val:x}" for i, val in enumerate(data)]
            code += [DRAIN]
    code += [
        "s_mov_b32 s10, exec_lo",
        f"s_getreg_b32 s12, {MODE}",
        "s_barrier",
        f"s_getreg_b32 s14, {CLOCK}",
        compute(c, a),
        compute(v, x),
    ]
    if gap:
        code += [f"s_nop {gap - 1}"]
    code += [
        f"s_waitcnt_depctr depctr_va_vdst({wait})",
        *read(a, space),
        "s_waitcnt 0",
        DRAIN,
        f"s_getreg_b32 s15, {CLOCK}",
        "s_mov_b32 s11, exec_lo",
        f"s_getreg_b32 s13, {MODE}",
    ]
    code += [f"v_mov_b32 v{i + 56}, s{i + 10}" for i in range(6)] + [DRAIN]
    for base, offset in ((a, 0), (c, 32), (v, 64)):
        code += [
            f"global_store_b{n} v2, {r}, s[4:5] offset:{offset + off}"
            for n, r, off in chunks(base)
        ]
    code += [
        "global_store_b128 v2, v[56:59], s[4:5] offset:96",
        "global_store_b64 v2, v[60:61], s[4:5] offset:112",
        "s_waitcnt_vscnt null, 0",
        "s_endpgm",
    ]
    return code


def metadata(name, waves):
    return {
        ".name": name,
        ".symbol": name + ".kd",
        ".args": [
            {
                ".value_kind": "global_buffer",
                ".offset": offset,
                ".size": 8,
                ".address_space": "global",
            }
            for offset in (0, 8)
        ],
        ".kernarg_segment_align": 8,
        ".kernarg_segment_size": 16,
        ".group_segment_fixed_size": 8192,
        ".private_segment_fixed_size": 0,
        ".sgpr_count": 16,
        ".vgpr_count": 64,
        ".sgpr_spill_count": 0,
        ".vgpr_spill_count": 0,
        ".wavefront_size": 32,
        ".reqd_workgroup_size": [32 * waves, 1, 1],
        ".max_flat_workgroup_size": 32 * waves,
        ".workgroup_processor_mode": 1,
    }


def source(rows, waves):
    return render((body(row, d) for row in rows for d in (0, 1)), waves, 64)


def render(programs, waves, vgprs):
    require(waves in WAVES, "incomplete wave")
    out = [".amdhsa_code_object_version 6"]
    meta = []
    for j, lines in enumerate(programs):
        name = f"probe{j}"
        out.extend(
            [
                f".text\n.globl {name}\n.p2align 8\n.type {name},@function\n{name}:",
                *lines,
                f""".size {name}, .-{name}
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel {name}
.amdhsa_group_segment_fixed_size 8192
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 16
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr {vgprs}
.amdhsa_next_free_sgpr 16
.amdhsa_reserve_vcc 0
.amdhsa_float_denorm_mode_16_64 3
.amdhsa_float_denorm_mode_32 3
.end_amdhsa_kernel""",
            ]
        )
        meta.append({**metadata(name, waves), ".vgpr_count": vgprs})
    doc = {
        "amdhsa.version": [1, 2],
        "amdhsa.target": "amdgcn-amd-amdhsa--gfx1100",
        "amdhsa.kernels": meta,
    }
    out.extend(
        [
            ".amdgpu_metadata",
            "---",
            yaml.safe_dump(doc, sort_keys=False),
            "...",
            ".end_amdgpu_metadata",
            "",
        ]
    )
    return "\n".join(out)


def decoded(line):
    return {
        "s_waitcnt 0": "s_waitcnt vmcnt(0) expcnt(0) lgkmcnt(0)",
        "s_waitcnt_vscnt null, 0": "s_waitcnt_vscnt null, 0x0",
    }.get(line, line.removesuffix(" offset:0"))


def verify(rows, waves, isa, notes, symbols, rodata):
    programs = [body(row, d) for row in rows for d in (0, 1)]
    words = verify_programs(programs, waves, 64, isa, notes, symbols, rodata)
    for x, y in zip(words[::2], words[1::2], strict=True):
        delta = [(a, b) for a, b in zip(x, y, strict=True) if a != b]
        require(delta == [(0xBF880F9F, 0xBF881F9F)], "not a one-bit DEPCTR pair")


def verify_programs(programs, waves, vgprs, isa, notes, symbols, rodata):
    doc = yaml.safe_load(notes.split("---", 1)[1].split("...", 1)[0])
    total = len(programs)
    require(
        doc
        == {
            "amdhsa.kernels": [
                {**metadata(f"probe{i}", waves), ".vgpr_count": vgprs}
                for i in range(total)
            ],
            "amdhsa.target": "amdgcn-amd-amdhsa--gfx1100",
            "amdhsa.version": [1, 2],
        },
        "incorrect AMDGPU metadata",
    )
    sections = re.split(r"(?m)^([0-9a-f]+) <probe(\d+)>:\s*$", isa)
    require(len(sections) == 1 + total * 3, "missing code object")
    names = {
        k: (int(v, 16), int(n))
        for v, n, k in re.findall(
            r"(?m)^\s+\d+: ([0-9a-f]+)\s+(\d+)\s+\w+\s+GLOBAL\s+\w+\s+\d+\s+(probe\d+(?:\.kd)?)$",
            symbols,
        )
    }
    data = {
        int(i, 16): bytes.fromhex(chunk)
        for i, chunk in re.findall(r"(?m)^0x([0-9a-f]+) ((?:[0-9a-f]{8} ){4})", rodata)
    }
    records = []
    for idx in range(total):
        start, key, text = sections[idx * 3 + 1 : idx * 3 + 4]
        addr = int(start, 16)
        require(key == str(idx), "unexpected probe ID")
        name = "probe" + key
        kd, n = names[name + ".kd"]
        descriptor = b"".join(data[kd + i] for i in range(0, 64, 16))
        group, private, args = struct.unpack_from("<III", descriptor)
        regs, user, props = struct.unpack_from("<IIH", descriptor, 48)
        require(
            n == 64
            and (group, private, args) == (8192, 0, 16)
            and kd + struct.unpack_from("<q", descriptor, 16)[0] == addr
            and regs & 63 == (vgprs - 1) // 8
            and regs & (1 << 29)
            and user == 0x84
            and props == 0x408,
            "kernel descriptor",
        )
        expected = [decoded(line) for line in programs[idx]]
        words = []
        code = []
        for line in text.strip().splitlines():
            prefix, _, tail = line.partition("//")
            insn = prefix.strip().replace("_e32 ", " ")
            if not insn:
                continue
            loc, raw = tail.split(":")
            require(int(loc, 16) == addr + 4 * len(words), "code discontinuity")
            words.extend(int(t, 16) for t in raw.split())
            code.append(insn)
            if insn == "s_endpgm":
                break
        require(
            code == expected and names[name] == (addr, 4 * len(words)),
            f"ISA mismatch {idx}",
        )
        records.append(words)
    return records


def compile_panel(folder, rows, waves):
    return compile_source(
        folder, source(rows, waves), lambda *args: verify(rows, waves, *args)
    )


def compile_source(folder, assembly, audit):
    folder.mkdir()
    src = folder / "probe.s"
    co = folder / "probe.co"
    src.write_text(assembly)
    subprocess.run(
        [
            LLVM / "clang",
            "-target",
            "amdgcn-amd-amdhsa",
            "-mcpu=gfx1100",
            "-x",
            "assembler",
            src,
            "-o",
            co,
        ],
        check=True,
    )
    files = []
    for name, tool, flags in (
        ("isa", "objdump", ["-d"]),
        ("notes", "readelf", ["-n"]),
        ("symbols", "readelf", ["-s"]),
        ("rodata", "readelf", ["-x", ".rodata"]),
    ):
        path = folder / name
        path.write_bytes(subprocess.check_output([LLVM / ("llvm-" + tool), *flags, co]))
        files.append(path)
    audit(*(x.read_text() for x in files))
    return {path.name: sha(path) for path in [src, co, *files]}


def inputs(waves, rep):
    return [
        [packed(64 + 16 * (lane % 16) + 2 * i + 256 * (rep % 4)) for i in range(8)]
        for lane in range(waves * 32)
    ]


def output(row, source):
    u, v = result(row[0])
    record = [0xA5A5A5A5] * STRIDE
    record[: len(u)] = source[: len(u)]
    record[8 : 8 + len(u)] = v if row[3] else u
    record[16 : 16 + len(v)] = v
    record[24:28] = [0xFFFFFFFF] * 2 + [2, 2]
    return record


def inspect_file(path, rows, waves, orders):
    results = []
    with path.open("rb") as f:
        for rep, order in enumerate(orders):
            src = inputs(waves, rep)
            require(sorted(order) == list(range(2 * len(rows))), "bad launch order")
            for k in order:
                times = []
                for lane, a in enumerate(src):
                    expected = output(rows[k // 2], a)
                    record = list(struct.unpack("<32I", f.read(128)))
                    t0, t1 = record[28:30]
                    delta = (t1 - t0) & 0xFFFFF
                    if lane % 32 == 0:
                        times.append([t0, t1])
                    require(
                        t0 < 1 << 20
                        and t1 < 1 << 20
                        and delta
                        and times[-1] == [t0, t1],
                        "wave clock readback",
                    )
                    expected[28:30] = [t0, t1]
                    if record != expected:
                        j = next(i for i, x in enumerate(record) if x != expected[i])
                        raise ValueError(
                            f"rep={rep} waves={waves} case={k} lane={lane} word={j} got={record[j]:08x} expected={expected[j]:08x}"
                        )
                results.append(
                    {
                        "rep": rep,
                        "case": k,
                        "cycles": [(b - a) & 0xFFFFF for a, b in times],
                    }
                )
        require(not f.read(1), "unexpected trailing output")
    return results


def prepare(folder, rows, waves, samples, audit=None):
    import random

    files = compile_panel(folder, rows, waves)
    if audit is not None:
        audit_group(folder, rows, waves, audit)
    rng = random.Random(0x1100)
    orders = []
    with (folder / "input.bin").open("xb") as f:
        for rep in range(samples):
            for words in inputs(waves, rep):
                f.write(struct.pack("<8I", *words))
            ids = list(range(len(rows)))
            rng.shuffle(ids)
            orders.append([2 * i + ((rep + i + j) % 2) for i in ids for j in (0, 1)])
    header = folder / "witness.inc"
    table = ",".join("{" + ",".join(map(str, r)) + "}" for r in orders)
    header.write_text(
        f"constexpr bool audited={str(audit is not None).lower()};\n"
        f"constexpr unsigned count={2 * len(rows)}, threads={32 * waves}, samples={samples};\nconstexpr unsigned order[samples][count]={{{table}}};\n"
    )
    exe = folder / "bench"
    subprocess.run(
        [
            CORE / "bin/hipcc",
            "--offload-arch=gfx1100",
            "-O2",
            "-I",
            folder,
            ROOT / "witness.hip",
            "-o",
            exe,
        ],
        check=True,
    )
    files.update(
        {
            p.name: sha(p)
            for p in (
                header,
                exe,
                folder / "input.bin",
                ROOT / "witness.hip",
                Path(__file__),
            )
        }
    )
    return {"waves": waves, "files": files, "orders": orders}


def eligible(row):
    # Full matrix D->C with a distinct V.D remains CPU-only, as does
    # its matched zero-threshold control.
    return row[0] == "vector" or row[3] == 1


def audit_group(folder, rows, waves, audit):
    require(all(map(eligible, rows)), "CPU-only family")
    src = (folder / "probe.s").read_text()
    require(src == source(rows, waves), "assembly changed")
    code, meta = src.split(".amdgpu_metadata")
    head, *blocks = code.split(".text\n")
    require(len(blocks) == 2 * len(rows), "missing body")
    isa = (folder / "isa").read_text()
    raw = (folder / "notes").read_text().split("---", 1)[1].split("...", 1)[0]

    # The independent auditor accepts one symbol and one note. Preserve
    # the source and linked records separately, never infer one from the other.
    def single(doc, i):
        record = doc["amdhsa.kernels"][i]
        require(record[".name"] == f"probe{i}", "wrong metadata record")
        return yaml.safe_dump({**doc, "amdhsa.kernels": [record]}, sort_keys=False)

    original = yaml.safe_load(meta.split(".end_amdgpu_metadata")[0])
    linked = yaml.safe_load(raw)
    for i, block in enumerate(blocks):
        one = (
            head
            + ".text\n"
            + block
            + ".amdgpu_metadata\n---\n"
            + single(original, i)
            + "...\n.end_amdgpu_metadata\n"
        )
        require(
            audit(one, isa, f"probe{i}", single(linked, i)) is True,
            "independent WAR audit failed",
        )


def run(directory, *, gpu=False, samples=8, audit=None):
    import json

    require(
        type(samples) is int and samples >= 2 and samples % 2 == 0,
        "need paired samples",
    )
    require(
        type(gpu) is bool and (not gpu or callable(audit)),
        "GPU needs independent auditor",
    )
    directory = Path(directory).resolve()
    directory.mkdir()
    rows = [r for r in panel() if not gpu or eligible(r)]
    manifest = {
        "kind": "causal_war_falsification",
        "cases": rows,
        "groups": [],
        "status": "prepared",
    }
    for w in WAVES:
        manifest["groups"].append(
            prepare(directory / str(w), rows, w, samples, audit if gpu else None)
        )
    path = directory / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2))
    if gpu is True:
        for group in manifest["groups"]:
            folder = directory / str(group["waves"])
            for key in ("probe.s", "probe.co", "isa", "notes"):
                require(sha(folder / key) == group["files"][key], "changed audit input")
        manifest["status"] = "audited"
        path.write_text(json.dumps(manifest, indent=2))
        for group in manifest["groups"]:
            w = group["waves"]
            folder = directory / str(w)
            for name in ("probe.co", "bench", "input.bin"):
                require(
                    sha(folder / name) == group["files"][name], "prepared input changed"
                )
            subprocess.run(["./bench", "--gpu"], cwd=folder, check=True)
            raw = folder / "output.bin"
            data = inspect_file(raw, rows, w, group["orders"])
            ticks = folder / "ticks.json"
            ticks.write_text(json.dumps(data))
            group["files"].update({p.name: sha(p) for p in (raw, ticks)})
        manifest["status"] = "no_counterexample_observed"
        path.write_text(json.dumps(manifest, indent=2))
    return manifest
