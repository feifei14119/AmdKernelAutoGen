"""Replay the uninstrumented delivered assembly and S0 PyTorch in one HIP process."""
import ctypes as ct
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

from S6_bench.pytorch.comparison import GEMM, ORDER, digest, identity, receipt, rotation, summarize


def current():
    delivery = GEMM / "S5_isaOpt/out/hardware"
    manifest = json.loads((delivery / "manifest.json").read_text())
    for name in ("summary.json", "recommended.s"):
        if digest(delivery / name) != manifest["files"][name]:
            raise ValueError("hardware package digest mismatch")
    root = delivery.parent / "online" / manifest["batch"]
    summary = json.loads((delivery / "summary.json").read_text())
    plan = json.loads((root / "baseline/design/plan.json").read_text())
    candidate = next(c for c in plan["candidates"] if c["symbol"] == summary["symbol"])
    if candidate["kernel_symbol"] != summary["kernel"]:
        raise ValueError("wrong delivery")
    model = candidate.get("model_reference", plan["model_reference"])
    return identity(root, delivery, candidate, model, plan["output_type"]), delivery / "recommended.s"


def check(code):
    if code:
        raise RuntimeError(f"HIP error {code}")


def load(hip, source, spec, stream):
    """Use the same ABI as the exported host, with pointers into PyTorch's pool."""
    tools = Path(os.getenv("ROCM_PATH", "/opt/rocm")) / "llvm/bin"
    module, fn = ct.c_void_p(), ct.c_void_p()
    with TemporaryDirectory() as tmp:
        subprocess.run([tools / "clang", "-target", "amdgcn-amd-amdhsa", "-mcpu=gfx1100",
                        "-c", source, "-o", "winner.o"], cwd=tmp, check=True)
        subprocess.run([tools / "ld.lld", "-shared", "winner.o", "-o", "winner.co"], cwd=tmp, check=True)
        check(hip.hipModuleLoad(ct.byref(module), os.fsencode(Path(tmp) / "winner.co")))
    check(hip.hipModuleGetFunction(ct.byref(fn), module, spec["symbol"].encode()))
    p, grid = spec["problem"], spec["launch"]
    sizes = [ct.c_uint32(x) for x in (p["m"], p["n"], p["k"], *p["ld"])]

    def launch(*tensors):
        args = [ct.c_void_p(x.data_ptr()) for x in tensors] + sizes
        pointers = (ct.c_void_p * len(args))(*(ct.addressof(x) for x in args))
        check(hip.hipModuleLaunchKernel(fn, grid["grid"], 1, 1, grid["threads"], 1, 1, 0,
                                        ct.c_void_p(stream.cuda_stream), pointers, None))
    return module, launch


def packed(inputs, spec):
    a, b, c = inputs
    tile = spec["tile_k"]

    def panels(matrix):
        rows, k = matrix.shape
        return matrix.reshape(rows, k // tile, tile).transpose(0, 1).contiguous()

    return (panels(a) if "A" in spec["packed"] else a,
            panels(b.T) if "B" in spec["packed"] else b, c)


def measure(spec, source):
    import torch
    from S0_algorithm.report.pytorch import prepare, mm, verify

    count, warm = rotation(spec)
    p = spec["problem"]
    props = torch.cuda.get_device_properties(0)
    if props.gcnArchName.split(":")[0] != "gfx1100":
        raise RuntimeError("需要 gfx1100")
    hip = ct.CDLL("libamdhip64.so")
    bus = ct.create_string_buffer(64)
    check(hip.hipDeviceGetPCIBusId(bus, len(bus), 0))
    policy = Path("/sys/bus/pci/devices") / bus.value.decode().lower() / "power_dpm_force_performance_level"
    if policy.read_text().strip() != "auto":
        raise RuntimeError("设备未使用 AUTO")
    torch.manual_seed(0)
    stream = torch.cuda.Stream()
    module, launch = load(hip, source, spec, stream)
    with torch.inference_mode(), torch.cuda.stream(stream):
        seed = prepare(p["m"], p["n"], p["k"], p["layout"], p["dtype"], *p["ld"], device="cuda")
        ring = [tuple(torch.empty_strided(t.shape, t.stride(), device=t.device, dtype=t.dtype)
                      for t in seed) for _ in range(count)]
        for slot in ring:
            for buffer, original in zip(slot[:2], seed):
                buffer.copy_(original)
        native = [packed(slot, spec) for slot in ring]
        inputs = {"asm": (native, packed(seed, spec)), "torch": (ring, seed)}
        graphs = {}
        for name, op, buffers in (("asm", launch, native), ("torch", mm, ring)):
            # Initialize library handles outside capture, then test the actual graph.
            op(*buffers[0])
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph, stream=stream):
                for slot in buffers:
                    op(*slot)
            for _, _, out in ring:
                out.fill_(float("nan"))
            graph.replay()
            verify(*ring[0])
            torch.testing.assert_close(ring[-1][-1], ring[0][-1])
            graphs[name] = graph

        samples = []
        start, end = [torch.cuda.Event(enable_timing=True) for _ in range(2)]
        start.record()
        end.record()
        stream.synchronize()
        for name in ORDER:
            time.sleep(0.005)
            slots, initial = inputs[name]
            for slot in slots:
                for buffer, original in zip(slot[:2], initial):
                    buffer.copy_(original)
            graph = graphs[name]
            for _ in range(warm // count):
                graph.replay()
            start.record()
            graph.replay()
            end.record()
            end.synchronize()
            samples.append(dict(arm=name, ns=start.elapsed_time(end) * 1e6 / count))
        graphs.clear()
    check(hip.hipModuleUnload(module))
    if policy.read_text().strip() != "auto":
        raise RuntimeError("AUTO 状态变化")
    return dict(identity=spec, device=props.name, hip_version=torch.version.hip,
                torch_version=torch.__version__, ring=count, warm=warm,
                clock="auto", verified=True, samples=samples)


def main():
    spec, source = current()
    path = receipt(spec["batch"])
    path.parent.mkdir(parents=True, exist_ok=True)
    print("gfx1100 AUTO，自动调频可能影响测量结果。", flush=True)
    try:
        record = measure(spec, source)
        print(summarize(record, spec))
    except Exception as exc:
        record = dict(identity=spec, error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if "record" in locals():
            with TemporaryDirectory(dir=path.parent) as tmp:
                temp = Path(tmp) / path.name
                temp.write_text(json.dumps(record, allow_nan=False, ensure_ascii=False))
                temp.replace(path)


if __name__ == "__main__":
    main()
