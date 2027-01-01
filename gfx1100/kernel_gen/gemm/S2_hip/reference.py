"""Shared source sections for the two generated HIP reference paths."""

from pathlib import Path


def template(name):
    return (Path(__file__).parent / "templates" / f"{name}.hip.inc").read_text().rstrip()


def entry(name, *, m_fast=False, pair_axis=None, replay_rows=False, writeback=None):
    if replay_rows and writeback:
        raise ValueError("archived store policy conflicts with vector output")
    if writeback:
        write = template("write_lds" if "layout" in writeback else "write_lds_legacy")
        if writeback.get("n_permutation"):
            gather = "    __device__ __forceinline__ void store_c_vectors("
            write = template("publish_n16") + "\n\n" + write[write.index(gather):]
            if ring := writeback.get("pipeline"):
                calls = []
                for event in ring["events"]:
                    if event["wait"]:
                        calls.append("__builtin_amdgcn_wave_barrier();")
                    for j in range(event["count"]):
                        cell = event["first"] + j
                        slot = event["offset"] + j
                        ij = f"{cell} / kRepeatN, {cell} % kRepeatN"
                        calls.append({"W": f"publish_c({slot}, {ij});",
                                      "R": f"reload_c({slot}, packs[{cell}]);",
                                      "S": f"commit_c(C, ldc, {ij}, packs[{cell}]);"}[event["stage"]])
                write = template("publish_n16") + "\n" + template("ring_n16").replace(
                    "@events@", "\n        ".join(calls))
    else:
        write = template("write")
    if replay_rows:
        # Reproduce a previously verified HIP source byte for byte.
        width = 2 if pair_axis == "A" else 1
        write = template("write_rows").replace("@fragment_group@", str(width))
    if pair_axis:
        index, width = ("i", "M") if pair_axis == "A" else ("j", "N")
        term = f"{index} * kWmma{width}"
        if write.count(term) != 1:
            raise ValueError("missing wave pair output coordinate")
        write = write.replace(term, f"({index} ^ (wave_id & 1u)) * kWmma{width}")
    launch = template("launch")
    if writeback:
        if launch.count("    const unsigned grid_m") != 1:
            raise ValueError("missing HIP launch alignment guard insertion point")
        launch = launch.replace("    const unsigned grid_m", """    // The output pack must be aligned at the beginning of every output row.
    if ((reinterpret_cast<uintptr_t>(C) % alignof(OutputPack)) != 0 || ldc % kVectorC != 0)
        return;
    const unsigned grid_m""")
    if m_fast:
        launch = launch.replace("tg_id / grid_n", "tg_id % grid_m").replace(
            "tg_id % grid_n", "tg_id / grid_m"
        )
    return f"\n{write}\nvoid {name}(\n{launch}"


def method(signature, lines):
    """Indent a single lane operation under its device function."""
    body = "\n".join("        " + line if not line.startswith("#") else line for line in lines)
    return f"\n    __device__ __forceinline__ {signature} {{\n{body}\n    }}"


def compute(name, cells, fragment, *, transpose=False):
    lines = []
    for i, j in cells:
        acc = f"acc[{i}][{j}]"
        lhs, rhs = fragment("A", i), fragment("B", j)
        if transpose:
            lhs, rhs = rhs, lhs
        lines.extend([
            f"{acc} = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(",
            f"    {lhs}, {rhs}, {acc});",
        ])
    return method(f"void {name}(unsigned step)", lines)
