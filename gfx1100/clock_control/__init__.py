"""Temporary, context-owned gfx1100 profiling clocks. Linux libdrm UAPI."""
from contextlib import contextmanager
import ctypes as ct
import os
from pathlib import Path
import re
import signal


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def device_path(bdf):
    require(re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]", bdf),
            "supply the full PCI address")
    path = Path("/sys/bus/pci/devices") / bdf
    require((path/"vendor").read_text().strip() == "0x1002" and
            (path/"device").read_text().strip() == "0x744c", "expected Navi 31")
    return path


def check_temperature(path):
    sensors = list(path.glob("hwmon/hwmon*/temp*_crit"))
    require(sensors, "no temperature limits")
    for crit in sensors:
        current = int(crit.with_name(crit.name.replace("_crit", "_input")).read_text())
        require(0 < current < int(crit.read_text()) - 10000, "temperature guard: " + crit.name)


class Context:
    def __init__(self, fd):
        self.lib = ct.CDLL("libdrm_amdgpu.so.1")
        self.dev, self.ctx = ct.c_void_p(), ct.c_void_p()
        a, b = ct.c_uint32(), ct.c_uint32()
        self.call("device_initialize", fd, ct.byref(a), ct.byref(b), ct.byref(self.dev))
        try:
            self.call("cs_ctx_create", self.dev, ct.byref(self.ctx))
        except BaseException:
            self.lib.amdgpu_device_deinitialize(self.dev)
            raise

    def call(self, fn, *args):
        rc = getattr(self.lib, "amdgpu_" + fn)(*args)
        if rc:
            raise OSError(abs(rc), fn + ": " + os.strerror(abs(rc)))

    def sensor(self, number):
        value = ct.c_uint32()
        self.call("query_sensor_info", self.dev, number, 4, ct.byref(value))
        return value.value

    def state(self, setting=None):
        # amdgpu_drm.h GET/SET_STABLE_PSTATE, NONE=0, STANDARD=1.
        result = ct.c_uint32()
        self.call("cs_ctx_stable_pstate", self.ctx, 5 if setting is None else 6,
                  setting or 0, ct.byref(result))
        return result.value

    def healthy(self):
        flags = ct.c_uint64()
        self.call("cs_query_reset_state2", self.ctx, ct.byref(flags))
        require(not flags.value, f"DRM context flags {flags.value:#x}")

    def close(self):
        try:
            self.call("cs_ctx_free", self.ctx)
        finally:
            self.call("device_deinitialize", self.dev)


@contextmanager
def standard(ctx, target):
    require(ctx.state() == 0, "another profiling state active")
    require(target > 0 and ctx.sensor(8) == target,
            f"unsupported target {target} MHz; STANDARD={ctx.sensor(8)} MHz")
    ctx.healthy()
    acquired = False
    try:
        ctx.state(1)
        acquired = True
        require(ctx.state() == 1, "STANDARD not acknowledged")
        yield
        ctx.healthy()
    finally:
        if acquired:
            ctx.state(0)
            require(ctx.state() == 0, "profile release failed")


@contextmanager
def interruptible():
    """Allow both front ends to unwind a lease and reap the probe on TERM/HUP."""
    def end(*_):
        raise KeyboardInterrupt
    previous = {}
    try:
        for sig in (signal.SIGTERM, signal.SIGHUP):
            previous[sig] = signal.signal(sig, end)
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


@contextmanager
def device(bdf):
    path = device_path(bdf)
    node = Path("/dev/dri/by-path") / ("pci-" + bdf + "-render")
    require((Path("/sys/class/drm")/node.resolve().name/"device").resolve() == path.resolve(),
            "render device mismatch")
    fd = os.open(node, os.O_RDWR | os.O_CLOEXEC)
    try:
        ctx = Context(fd)
        try:
            yield ctx, path
        finally:
            ctx.close()
    finally:
        os.close(fd)


def supervise(ctx, path, command, timeout, *, state=1, stdout=None):
    import time
    import subprocess
    stop = time.monotonic() + timeout
    child = subprocess.Popen(command, stdout=stdout, start_new_session=True, close_fds=True)
    try:
        while child.poll() is None:
            require(time.monotonic() < stop, "clock lease expired")
            ctx.healthy()
            check_temperature(path)
            require(ctx.state() == state, "lost profiling state")
            time.sleep(.2)
        return child.returncode
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
