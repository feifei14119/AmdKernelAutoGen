"""Read-only Navi 31 telemetry. Never open a render node or set a clock."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import threading
import time

SYS = Path("/sys")
PROC = Path("/proc")
MANAGER = Path("/run/gfx1100-clock.json")
INTERVAL = 0.5
# Existing gfx1100/clock_control/lock_server.py classifies <=15% as idle.
IDLE = 15


def model_paths() -> list[Path]:
    return [Path.home() / "models/Qwen2.5-0.5B", Path.home() / "repo/ff-model-play/venv/llm"]


def binds(root: Path, gate: str) -> list[Path]:
    """Relative output allowlist. Peek atomically moves these inside a single filesystem."""
    gemm = Path("gfx1100/kernel_gen/gemm")
    paths = []
    if gate == "mlop":
        paths = ["S6_bench/out", "S3_asm/.build", "S2_hip/.build"]
    elif gate == "peek":
        stages = ("S0_algorithm", "S1_design", "S2_hip", "S3_asm", "S4_preSchedule",
                  "S5_isaOpt", "S6_bench", "S7_report")
        paths = [f"{stage}/out" for stage in stages]
        paths += ["out", ".workflow", "S2_hip/.build", "S3_asm/.build",
                  "S7_report/.build", "peekperf_regression/out", "peekperf_regression/records/*"]
    result = [gemm / name for name in paths]
    for path in result:
        if (root / path).resolve() != root.resolve() / path:
            raise ValueError(f"linked output path {path}")
    return result


def tools() -> dict:
    """Identify binaries without invoking compilers or device enumeration."""
    # Match the cleared sandbox environment and the project command preamble.
    rocm = Path("/opt/rocm")
    search = "/opt/rocm/llvm/bin:/opt/rocm/bin:/usr/local/bin:/usr/bin:/bin"
    versions = rocm / ".info/version"
    result = dict(kernel=platform.release(), rocm=versions.read_text().strip() if versions.is_file() else None)
    for name in ("hipcc", "clang++", "ld.lld", "cmake", "git", "python3", "bwrap"):
        found = shutil.which(name, path=search)
        if found:
            path = Path(found).resolve()
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            result[name] = dict(path=str(path), sha256=digest)
        else:
            result[name] = None
    return result


def _read(path):
    return path.read_text().strip()


def _device():
    pci = os.environ.get("GPU_PCI", "0000:03:00.0")
    if not re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]", pci):
        raise ValueError("invalid GPU_PCI")
    path = SYS / "bus/pci/devices" / pci
    render, = (path / "drm").glob("renderD*")
    for node in (SYS / "class/kfd/kfd/topology/nodes").iterdir():
        props = dict(line.split(maxsplit=1) for line in _read(node / "properties").splitlines())
        if "renderD" + props["drm_render_minor"] == render.name:
            if (props["gfx_target_version"] != "110000" or _read(path / "vendor") != "0x1002"
                    or _read(path / "device") != "0x744c"):
                raise ValueError("expected gfx1100 Navi 31")
            return path, dict(pci=pci, render=render.name, gpu_id=_read(node / "gpu_id"),
                              target="gfx1100", kernel=platform.release(),
                              driver=_read(SYS / "module/amdgpu/srcversion"),
                              vbios=_read(path / "vbios_version"))
    raise ValueError("missing KFD mapping")


def _owned(pid):
    seen = set()
    while pid > 1 and pid not in seen:
        if pid == os.getpid():
            return True
        seen.add(pid)
        pid = int(_read(PROC / str(pid) / "stat").rsplit(")", 1)[1].split()[1])
    return False


def _external(gpu):
    queues = {}
    for task in (SYS / "class/kfd/kfd/proc").iterdir():
        try:
            if _owned(int(task.name)):
                continue
            ids = sorted(q.name for q in (task / "queues").iterdir() if _read(q / "gpuid") == gpu)
            if ids:
                queues[task.name] = ids
        except (FileNotFoundError, ProcessLookupError):
            # A task may exit while sysfs entries are being enumerated.
            if any((task / "queues").glob("*/gpuid")) and not (PROC / task.name).exists():
                raise ValueError("unobservable GPU process")
    return queues


def _activity(pci, queues):
    """Only compare counters for foreign clients on this PCI function, if exposed."""
    counters = {}
    for pid in queues:
        for fd in (PROC / pid / "fdinfo").glob("*"):
            try:
                fields = dict(line.split(":", 1) for line in _read(fd).splitlines() if ":" in line)
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
            if fields.get("drm-pdev", "").strip() != pci:
                continue
            for key, value in fields.items():
                if key.startswith(("drm-engine-", "drm-cycles-")):
                    client = fields.get("drm-client-id", fd.name).strip()
                    counters[f"{pid}/{client}/{key}"] = int(value.split()[0])
    return counters


def _sample(path, gpu):
    if ("GFX1100_STANDARD_MHZ" in os.environ or os.getenv("GFX1100_CLOCK_POLICY", "auto") != "auto"
            or MANAGER.exists()):
        raise ValueError("conflicting clock environment or active manager")
    sensors, = (path / "hwmon").glob("hwmon*")
    external = _external(gpu)
    return dict(policy=_read(path / "power_dpm_force_performance_level"),
                busy=int(_read(path / "gpu_busy_percent")), external=external,
                activity=_activity(path.name, external),
                sensors={p.name: int(_read(p)) for pattern in ("freq*_input", "temp*_input")
                         for p in sensors.glob(pattern)})


@contextmanager
def observe(dest: Path):
    """Record periodic evidence. A violation invalidates the run even after exit zero."""
    stop = threading.Event()
    errors = []
    if dest.is_dir():
        dest = dest / "device.jsonl"
    with dest.open("x") as log:
        def emit(phase, **data):
            print(json.dumps(dict(phase=phase, ns=time.monotonic_ns(), **data)), file=log, flush=True)

        def check(phase):
            try:
                if phase == "after" and _device() != (path, identity):
                    raise ValueError("device identity changed")
                row = _sample(path, identity["gpu_id"])
                emit(phase, **row)
                if row["policy"] != "auto" or not 0 <= row["busy"] <= 100 or not row["sensors"]:
                    raise ValueError("invalid AUTO policy or telemetry")
                if phase == "before" and row["busy"] > IDLE:
                    raise ValueError("GPU busy before measurement")
                if phase != "before" and any(
                    set(ids) - set(initial["external"].get(pid, [])) for pid, ids in row["external"].items()
                ):
                    raise ValueError("external GPU queue appeared")
                if phase != "before" and any(
                    value > initial["activity"].get(key, 0) for key, value in row["activity"].items()
                ):
                    raise ValueError("external GPU engine activity")
                return row
            except (OSError, ValueError, KeyError, IndexError) as error:
                emit("error", where=phase, reason=str(error))
                raise ValueError(str(error)) from error

        def poll():
            while not stop.wait(INTERVAL):
                try:
                    check("during")
                except Exception as error:
                    errors.append(ValueError(f"device poll failed: {error}"))
                    break

        try:
            path, identity = _device()
        except (OSError, KeyError, ValueError) as error:
            emit("error", where="identity", reason=str(error))
            raise ValueError("device identification failed") from error
        emit("identity", **identity)
        initial = check("before")
        thread = threading.Thread(target=poll, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()
            check("after")
            if errors:
                raise errors[0]


def inputs(gate: str) -> list[Path]:
    if gate == "research":
        return [Path(__file__).resolve().with_name("research.py")]
    if gate == "metamorphic":
        return [Path(__file__).resolve().with_name("metamorphic.py")]
    if gate == "model_cpu":
        return model_paths()
    if gate == "mlop":
        return [Path(__file__).resolve().with_name("mlop.py")]
    return []
