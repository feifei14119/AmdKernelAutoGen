"""Turn individual GEMM IR operations into issue, completion and service costs."""

from dataclasses import dataclass
from math import isfinite

from gemm_costs import panel_bytes
from gemm_memory import global_paths
from gemm_types import divup


@dataclass(frozen=True)
class StepTiming:
    count: int = 0
    issue_gap: float = 0.0  # GFX cycles per instruction on the TG issue timeline
    latency: float = 0.0  # single request completion / same-accumulator reuse
    services: tuple = ()  # (shared channel, cycles per instruction)


class OperationContext:
    def __init__(self, ir, problem, profile):
        self.ir, self.problem, self.profile = ir, problem, profile
        self.slots = divup(ir["waves_per_tg"], profile["simds_per_wgp"])
        self.path = global_paths(ir, problem, profile)
        self.levels = {
            key: dict(bytes=0.0, cycles=0.0, ns=0.0)
            for key in ("ds_read", "ds_write", "L1 读", "L2 读", "Infinity Cache 读", "显存读")
        }
        self.recording = False
        key = str(ir["waves_per_tg"])
        self.wmma_tg = profile.get("wmma_tg_cycles", {}).get(key, {})
        calibration = profile.get("lds_issue", {})
        self.lds_issue = calibration.get("other_waves", {}).get(key, {})
        if ir["waves_per_tg"] == calibration.get("waves_per_tg"):
            self.lds_issue = calibration["instructions"]

    def timing(self, step):
        handler = OP_MODELS.get(step["op"])
        if handler is None:
            raise ValueError(f"未注册的 IR 操作 {step['op']}")
        return handler(self, step)

    def transfer(self, level, amount, bandwidth, factor=1):
        # Decimal GB/s equals bytes/ns. Conflicts cost time, not extra payload.
        ns = amount * factor / bandwidth if amount else 0.0
        cycles = ns * self.profile["clock_MHz"] / 1000
        if self.recording:
            row = self.levels[level]
            row["bytes"] += amount
            row["ns"] += ns
            row["cycles"] += cycles
        return cycles

    def move_count(self, step, *, store=False):
        access = step["access"]
        if access["scope"] not in ("wave", "tg"):
            raise ValueError(f"无效的访存范围 {access['scope']}")
        width = access["width_B"]
        widths = (4, 8, 12, 16) if step["op"] in ("ds_read", "ds_write") else (1, 2, 4, 16)
        if store and step["op"] == "global_store":
            widths = (*widths, 8)
        if type(width) is not int or width not in widths:
            raise ValueError(f"{step['op']} 不支持 width_B={width}")
        regs = step["usage"]["vgpr_read_max" if store else "vgpr_write_max"]
        if regs <= 0:
            raise ValueError(f"{step['op']} 缺少搬运寄存器")
        return divup(regs * 4, width) * self.slots


def pointer_issue(ir, step, timing, slots):
    """Additional TG issue cycles for translated global bases, without traffic."""
    from operand_profile import stride_steps

    layout = ir.get("resources", {}).get("operand_layout", {})
    periods = layout.get("global_periods", {})
    side = step.get("operand")
    if side not in periods:
        return 0
    packs, tail = divmod(timing.count, slots)
    if tail or not packs or timing.issue_gap != 1 or "fragment" in step:
        raise ValueError("invalid translated panel issue")
    return 2 * slots * stride_steps(periods[side], 0, packs)


def global_load(ctx, step):
    access = step["access"]
    count = ctx.move_count(step)
    path = ctx.path(access["operand"], access["scope"], access["width_B"])
    scale = access["k_elements"] / ctx.ir["block_mnk"][2]
    if "fragment" in step:
        scale /= len(ctx.ir["fragment_depths"][access["operand"]])
    services = tuple((level, ctx.transfer(level, amount * scale, bw) / count) for level, amount, bw in path)
    cache = ctx.profile.get("cache_scenario", "dram")
    return StepTiming(count, 1, ctx.profile["chase_cycles"][cache.upper()], services)


def global_store(ctx, step):
    p, profile = ctx.problem, ctx.profile
    count = ctx.move_count(step, store=True)
    bm, bn, _ = ctx.ir["block_mnk"]
    amount = panel_bytes(min(bm, p.m), min(bn, p.n), p.layout[2] == "r", p.ld[2], 4, profile)
    cycles = amount * profile["wgp"] * profile["clock_MHz"] / (1000 * profile["dram_write_GBs"])
    return StepTiming(count, 1, services=(("显存写", cycles / count),))


def lds_move(ctx, step):
    op, access, profile = step["op"], step["access"], ctx.profile
    width, factor = access["width_B"], access["bank_factor"]
    if width not in (4, 8, 12, 16) or type(factor) not in (int, float) or not isfinite(factor) or factor < 1:
        raise ValueError(f"{op} 不支持 width_B={width}, bank_factor={factor}")
    count = ctx.move_count(step, store=op == "ds_write")
    key = op[3:] + str(width)
    bw = profile.get("lds_read_GBs") if key == "read4" else profile.get("lds_stream_GBs", {}).get(key)
    groups = profile["wgp"] * (ctx.ir["waves_per_tg"] if access["scope"] == "wave" else 1)
    curve = ctx.lds_issue.get(key)
    if (not curve and not bw) or key not in profile["lds_completion_cycles"]:
        raise ValueError(f"{op} 缺少 width_B={width} 的标定")
    if curve:
        # One request per wave. For b64/b96 only the burst slope is available.
        period = curve["period"]
        full_bytes = profile["wave"] * width * ctx.ir["waves_per_tg"]
        measured = full_bytes * profile["wgp"] * profile["clock_MHz"] / (1000 * period)
        bw = min(bw, measured) if bw else measured
    cycles = ctx.transfer(op, access["payload_B"], bw / groups, factor)
    return StepTiming(count, 1, profile["lds_completion_cycles"][key], (("LDS", cycles / count),))


def math_op(ctx, step):
    isa = ctx.ir["instruction"].split()[0]
    gap = ctx.wmma_tg.get(isa) or ctx.profile["math_wave_cycles"][isa] * ctx.slots
    layout = ctx.ir.get("resources", {}).get("operand_layout")
    if layout:
        gap = layout["cycles"]
    return StepTiming(step["count"], gap, ctx.profile["acc_reuse_cycles"][isa])


def barrier(ctx, step):
    return StepTiming(1, ctx.profile["barrier_cycles"][str(ctx.ir["waves_per_tg"])])


def wait(ctx, step):
    # Dependency and counter waits are resolved by the graph, including across rounds.
    return StepTiming()


def clear(ctx, step):
    return StepTiming(step["usage"]["vgpr_write_max"] * ctx.slots, 1)


OP_MODELS = {
    "global_load": global_load,
    "global_store": global_store,
    "ds_read": lds_move,
    "ds_write": lds_move,
    "wmma": math_op,
    "fma": math_op,
    "barrier": barrier,
    "wait_lds": wait,
    "wait_vmem": wait,
    "clear": clear,
}


def round_work(ir, ctx):
    core = ir["phases"]["coreloop"]
    ctx.recording = True
    try:
        timings = [ctx.timing(step) for step in core]
    finally:
        ctx.recording = False
    instructions = math_issue = movement = barriers = sync = weighted_write = 0
    loaded_k, widths = [0, 0], [None, None]
    for step, timing in zip(core, timings):
        op = step["op"]
        issue = timing.count * timing.issue_gap
        if op in ("wmma", "fma"):
            instructions += timing.count
            math_issue += issue
        elif op == "barrier":
            barriers += 1
            sync += issue
        else:
            movement += issue
        if op == "global_load":
            movement += pointer_issue(ir, step, timing, ctx.slots)
            access = step["access"]
            axis = "AB".index(access["operand"])
            if not step.get("fragment"):
                loaded_k[axis] += access["k_elements"]
            widths[axis] = min(widths[axis] or access["width_B"], access["width_B"])
        elif op == "ds_write":
            access = step["access"]
            weighted_write += access["payload_B"] * access["bank_factor"]
    return dict(
        instructions=instructions,
        math_cycles=math_issue / ctx.slots,
        movement_issue=movement / ctx.slots,
        barriers=barriers,
        sync_cycles=sync,
        lds_read_B=ctx.levels["ds_read"]["bytes"],
        lds_write_B=ctx.levels["ds_write"]["bytes"],
        lds_write_bank_weighted_B=weighted_write,
        loaded_k=loaded_k,
        load_widths=widths,
    )
