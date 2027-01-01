"""Scope of the performance hypotheses, kept separate from validation scores."""


def catalog():
    rows = {}

    def add(keys, status, source, unit, scope, limit):
        for k in keys.split():
            rows[k] = dict(status=status, source=source, unit=unit, scope=scope, limit=limit)

    add(
        "assumptions.va_retire", "derived", "scheduling.isolated_drain_interval",
        "sclk", "wave32 VALU to explicit VA_VDST drain", "one representative per pipe",
    )
    add(
        "placement", "derived", "gpu_sim_prob/regression/operand_layout",
        "sclk/op", "Mode 2 four-wave independent matrix accumulations",
        "sustained service only, mixed transitions and single-chain latency not identified",
    )
    add(
        "matrix",
        "measured",
        "controls.matrix",
        "sclk/op",
        "wave32 matrix streams",
        "not mixed throughput",
    )
    add(
        "completion barrier",
        "measured",
        "lds",
        "sclk",
        "isolated LDS and barrier",
        "not cross-wave arrival skew",
    )
    add(
        "lds_service pair_service",
        "identified",
        "streams",
        "sclk/op",
        "isolated widths and wave counts",
        "not arbitrary mixed widths",
    )
    add(
        "vgpr_latency vector_service trans_latency trans_service",
        "identified",
        "execution",
        "sclk",
        "FP32 add/mul and exp/rcp length slopes",
        "other operations extrapolated",
    )
    add(
        "publish_delay transitions",
        "hypothesis",
        "controls.transitions and publication",
        "sclk",
        "matrix/VALU to memory",
        "independent and RAW not fully separated",
    )
    add(
        "mixed_lds",
        "hypothesis",
        "mixed train",
        "requests",
        "single group, b128, 1/2/4 waves",
        "not physical queue capacity",
    )
    add(
        "lds_tail.drain lds_tail.sync",
        "hypothesis",
        "pressure and sync train",
        "sclk",
        "drained b128",
        "unsynchronized stores vary",
    )
    add(
        "lds_tail.hot_reads",
        "hypothesis",
        "pressure train",
        "requests",
        "GL0 b128",
        "not a GL2 rule",
    )
    add(
        "queue memory_queue",
        "hypothesis",
        "queue model",
        "entries",
        "per SIMD and wave",
        "physical capacity unknown",
    )
    add(
        "frontend_bytes fetch_line",
        "hypothesis",
        "frontend model",
        "bytes",
        "expanded assembly",
        "encoding and fetch are approximate",
    )
    add(
        "scalar_latency scalar_service backedge",
        "hypothesis",
        "frontend model",
        "sclk",
        "fixed path",
        "branch state unknown",
    )
    add(
        "global_interval",
        "hypothesis",
        "controls.loads",
        "sclk/line",
        "global read streams",
        "address locality changes service",
    )
    add(
        "cache_routing multi_group_contention",
        "unknown",
        "new probe needed",
        "sclk",
        "unverified",
        "not calibrated",
    )
    add(
        "hot_read.base",
        "identified",
        "vmem long drains",
        "sclk",
        "GL0 contiguous b32/b64/b128 reads, 1/2/4 waves",
        "effective intercept depends on loop overhead",
    )
    add(
        "hot_read.spacing",
        "identified",
        "vmem long drains",
        "sclk/128B",
        "GL0 contiguous read bursts",
        "per-SIMD return serialization is a hypothesis",
    )
    add(
        "hot_read.minimum",
        "hypothesis",
        "vmem b32 length sweeps",
        "sclk/request",
        "narrow coalesced hot reads",
        "wave count sensitivity and outlier slopes remain",
    )
    add(
        "hot_read.vector_to_read hot_read.read_to_vector",
        "identified",
        "overlap single ADD controls",
        "sclk between service starts",
        "contiguous hot reads and FP32 ADD",
        "directional deadlines are hypotheses; other VALU extrapolated",
    )
    add(
        "traffic.read",
        "identified",
        "depth stable slopes",
        "sclk and sclk/128B",
        "aligned coalesced sliding windows",
        "nominal hit scenario only; GL0 retains paired hot controls",
    )
    add(
        "traffic.chip",
        "hypothesis",
        "chip bandwidth",
        "sclk/128B",
        "uniform active WGP share",
        "no per-channel mapping or fairness guarantee",
    )
    add(
        "memory_queue.vmcnt",
        "hypothesis",
        "depth independent b32",
        "requests",
        "tested depth envelope",
        "not a physical FIFO measurement",
    )
    add(
        "traffic.share",
        "identified",
        "multi-wave share",
        "sclk/128B",
        "WGP-local hot reads and distributed saturated GL2/MALL/DRAM",
        "simultaneous residency is assumed",
    )
    add(
        "traffic.write",
        "identified",
        "stores independent drain",
        "sclk and sclk/128B",
        "aligned b32 and b128 writes",
        "vscnt release, not physical DRAM completion",
    )
    add(
        "traffic.write.mixed",
        "hypothesis",
        "duplex training",
        "sclk/128B",
        "balanced b128 traffic",
        "few stable saturation points, unknown read-write policy",
    )
    return rows
