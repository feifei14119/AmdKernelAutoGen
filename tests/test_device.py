import json
import os
from pathlib import Path
import time

import pytest

from harness.adapters import device


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(value))


@pytest.fixture
def fake(tmp_path, monkeypatch):
    for key in ("GPU_PCI", "GFX1100_STANDARD_MHZ", "GFX1100_CLOCK_POLICY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(device, "SYS", tmp_path / "sys")
    monkeypatch.setattr(device, "PROC", tmp_path / "proc")
    monkeypatch.setattr(device, "MANAGER", tmp_path / "manager")
    monkeypatch.setattr(device, "INTERVAL", .01)
    d = device.SYS / "bus/pci/devices/0000:03:00.0"
    (d / "drm/renderD128").mkdir(parents=True)
    for name, value in {"vendor":"0x1002", "device":"0x744c", "gpu_busy_percent":0,
                        "power_dpm_force_performance_level":"auto", "vbios_version":"test",
                        "hwmon/hwmon2/temp1_input":42000}.items():
        put(d / name, value)
    put(device.SYS / "module/amdgpu/srcversion", "driver")
    kfd = device.SYS / "class/kfd/kfd"
    (kfd / "proc").mkdir(parents=True)
    node = kfd / "topology/nodes/1"
    put(node / "gpu_id", 17)
    put(node / "properties", "drm_render_minor 128\ngfx_target_version 110000\n")
    return d


def queue(pid, parent, gpu=17):
    put(device.PROC / str(pid) / "stat", f"{pid} (host ) command) R {parent} 0")
    put(device.SYS / f"class/kfd/kfd/proc/{pid}/queues/0/gpuid", gpu)


def test_self_and_idle_clients(fake, tmp_path):
    queue(200, 1)
    dest = tmp_path / "ok"
    with device.observe(dest):
        queue(201, os.getpid())
        queue(202, 201)
        queue(203, 1, 99)
        put(fake / "gpu_busy_percent", 100)
        time.sleep(.05)
    rows = [json.loads(line) for line in dest.read_text().splitlines()]
    assert rows[0]["phase"] == "identity"
    assert rows[1]["phase"] == "before" and rows[-1]["phase"] == "after"
    assert any(r["phase"] == "during" and r["external"] == {"200":["0"]} for r in rows)


@pytest.mark.parametrize("change", ["manual", "standard", "manager", "busy", "missing", "wrong"])
def test_refuse_before_launch(fake, tmp_path, monkeypatch, change):
    if change == "manual":
        monkeypatch.setenv("GFX1100_CLOCK_POLICY", "manual")
    elif change == "standard":
        monkeypatch.setenv("GFX1100_STANDARD_MHZ", "1,2,3")
    elif change == "manager":
        device.MANAGER.touch()
    elif change == "busy":
        put(fake / "gpu_busy_percent", 100)
    elif change == "missing":
        (fake / "gpu_busy_percent").unlink()
    else:
        put(fake / "device", "0xffff")
    with pytest.raises(ValueError), device.observe(tmp_path):
        pytest.fail("launched under invalid conditions")
    assert '"error"' in (tmp_path / "device.jsonl").read_text()


def test_external_queues(fake, tmp_path):
    with pytest.raises(ValueError, match="external GPU"), device.observe(tmp_path):
        queue(200, 1)


def test_midrun_drift_retained(fake, tmp_path):
    policy = fake / "power_dpm_force_performance_level"
    with pytest.raises(ValueError, match="AUTO"), device.observe(tmp_path):
        put(policy, "manual")
        time.sleep(.05)
        put(policy, "auto")
    log = (tmp_path / "device.jsonl").read_text()
    assert '"during"' in log and '"after"' in log and '"error"' in log


def test_linked_output_denied(tmp_path):
    gemm = Path("gfx1100/kernel_gen/gemm")
    assert gemm / "S6_bench/out" in device.binds(tmp_path, "mlop")
    assert gemm / "S7_report/out" in device.binds(tmp_path, "peek")
    (tmp_path / gemm).mkdir(parents=True)
    (tmp_path / gemm / "out").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        device.binds(tmp_path, "peek")


def test_foreign_activity_on_existing_queue(fake, tmp_path):
    queue(202, 1)
    fd = device.PROC / "202/fdinfo/4"
    prefix = "drm-pdev: 0000:03:00.0\ndrm-engine-compute: "
    put(fd, prefix + "123 ns")
    with pytest.raises(ValueError, match="external GPU engine"), device.observe(tmp_path):
        put(fd, prefix + "456 ns")


def test_inconsistent_identity(fake, tmp_path):
    with pytest.raises(ValueError, match="identity changed"), device.observe(tmp_path):
        put(fake / "vbios_version", "changed")
