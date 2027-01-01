"""Unprivileged client. No workload or executable path is sent to the root manager."""
from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import time
import traceback
if __package__:
    from .lock_server import SOCKET, check, matches
else:
    def check(ok, reason):
        if not ok:
            raise RuntimeError(reason)


def load(device, pci):
    hip = ctypes.CDLL("/opt/rocm/lib/libamdhip64.so")
    def call(name, *args):
        rc = getattr(hip, name)(*args)
        check(rc == 0, f"{name}: {rc}")
    call("hipSetDevice", device)
    bus = ctypes.create_string_buffer(64)
    call("hipDeviceGetPCIBusId", bus, len(bus), device)
    check(bus.value.decode().lower() == pci, "HIP device differs from clock device")
    addr = ctypes.c_void_p()
    size = 64 << 20
    call("hipMalloc", ctypes.byref(addr), size)
    end = time.monotonic() + 15
    while time.monotonic() < end:
        for i in range(32):
            call("hipMemsetAsync", addr, i, size, None)
        call("hipDeviceSynchronize")


def receive(sock, log):
    packet = sock.recv(8192)
    check(packet, "clock manager lost; check manager terminal and AUTO restoration")
    row = json.loads(packet)
    if "ns" in row:
        check(0 <= time.monotonic_ns() - row["ns"] < 2_000_000_000, "stale clock sample")
    log.write(packet.decode() + "\n")
    return row


@contextmanager
def interrupts():
    def stop(*_):
        raise KeyboardInterrupt
    old = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


def supervise(sock, log, task):
    # Fork before loading HIP in this process. The workload owns its process group.
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if not pid:
        try:
            os.setsid()
            sock.close()
            log.close()
            task()
            sys.stdout.flush()
            sys.stderr.flush()
        except BaseException:
            traceback.print_exc()
            os._exit(1)
        os._exit(0)
    try:
        while True:
            check(receive(sock, log)["event"] == "locked", "lock lost")
            child, status = os.waitpid(pid, os.WNOHANG)
            if child:
                pid = None
                return status == 0
    finally:
        if pid:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)


_target = None


def current():
    return _target


def _execute(task, key):
    global _target
    _target = key
    task(key)


def standard_server(sock, pci, targets):
    from . import device, standard, interruptible
    from .lock_server import POLICY, STATE, send, monitor, temperature, table
    with interruptible(), device(pci) as (ctx, path):
        mode = path / POLICY
        check(not STATE.exists() and mode.read_text().strip() == "auto",
              "another clock manager or policy is active")
        temperature(path)
        actual = dict(sclk=ctx.sensor(8), mclk=ctx.sensor(9), fclk=min(table(path,"fclk")[0].values()))
        check(actual == targets, f"STANDARD profile differs: {actual}")
        send(sock, event="offer", pci=pci, mhz=targets, seconds=14400,
             driver=os.uname().release, vbios=(path/"vbios_version").read_text().strip(),
             start_unix_ns=time.time_ns(), tolerance=.02)
        check(sock.recv(32) == b"begin", "client refused")
        try:
            with standard(ctx, targets["sclk"]):
                check(mode.read_text().strip()=="profile_standard", "driver refused STANDARD")
                send(sock, event="standard", state=ctx.state(), profile=actual)
                monitor(sock, path, targets, 14400, ctx=ctx)
        finally:
            check(ctx.state()==0 and mode.read_text().strip()=="auto", "AUTO restoration failed")
            print("restored auto", flush=True)
        send(sock, event="restored")


@contextmanager
def connection():
    target = os.environ.get("GFX1100_STANDARD_MHZ")
    if target is not None:
        values = [int(v) for v in target.split(",")]
        check(len(values)==3 and min(values)>0, "expected GCLK,MCLK,FCLK MHz")
        targets = dict(zip(("sclk","mclk","fclk"),values))
        pci = os.environ.get("GPU_PCI","0000:03:00.0")
        client, server = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with client, server:
            client.settimeout(5)
            server.settimeout(5)
            pid = os.fork()
            if pid == 0:
                client.close()
                try:
                    standard_server(server, pci, targets)
                except BaseException:
                    traceback.print_exc()
                    os._exit(1)
                os._exit(0)
            server.close()
            try:
                yield client, "standard"
            finally:
                client.close()
                os.waitpid(pid, 0)
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as sock:
        sock.settimeout(5)
        try:
            sock.connect(SOCKET)
        except OSError as exc:
            script = Path(__file__).resolve().with_name("clock.sh")
            raise RuntimeError(
                f"three-domain lock required，未连接三域锁频管理端，已停止。"
                f"请在宿主机终端运行以下命令并保持终端开启。\n{script} lock\n"
                f"看到 waiting for client 后重新运行 Online。查询状态用 {script} status"
            ) from exc
        _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        check(uid == 0, "untrusted clock manager")
        yield sock, "manual"


def guarded(device, root, task, resume=False):
    check(os.geteuid() != 0, "run workloads unprivileged")
    with interrupts(), connection() as (sock, policy):
        evidence = root.parent / (root.name + ".clocks")
        evidence.mkdir(parents=True, exist_ok=True)
        with (evidence / f"{time.time_ns()}.jsonl").open("x", buffering=1) as log:
            offer = receive(sock, log)
            check(offer["event"] == "offer", "missing clock offer")
            key = dict(protocol="dpm-three-domain-v2", pci=offer["pci"], mhz=offer["mhz"])
            if policy == "standard":
                key["profile"] = "standard"
            if resume:
                job = json.loads((root/"job.json").read_text())
                check(job.get("clock_lock") == key, "different or absent frozen clock targets")
            incomplete = evidence / "incomplete"
            check(not incomplete.exists(), "interrupted clock session; start fresh")
            sock.sendall(b"begin")
            check(receive(sock, log)["event"] == policy, "clock policy refused")
            with subprocess.Popen([sys.executable, "-I", "-S", str(Path(__file__).resolve()),
                                   str(device), key["pci"]]) as stress:
                try:
                    while True:
                        row = receive(sock, log)
                        check(stress.poll() is None, "load verification failed")
                        if row["event"] == "locked":
                            break
                        check(row["event"] == "checking", "invalid load response")
                finally:
                    stress.kill()
            print("verified three-domain load", key, evidence, flush=True)
            incomplete.touch(exist_ok=False)
            passed = supervise(sock, log, lambda: _execute(task, key))
            sock.sendall(b"finish")
            while True:
                row = receive(sock, log)
                if row["event"] == "restored":
                    break
                check(row["event"] == "locked", "no restore confirmation")
            incomplete.unlink()
            check(passed, "guarded workload failed")
            return Path(log.name)


def replay(path, key):
    """Replay one completed observation stream independently of the manager."""
    with path.open() as f:
        offer = json.loads(next(f, "null"))
        check(offer and offer["event"] == "offer" and offer["tolerance"] == .02
              and all(offer[k] == key[k] for k in ("pci", "mhz")), "wrong clock target")
        policy = json.loads(next(f, "null"))
        if key.get("profile") == "standard":
            check(policy and policy["event"] == "standard" and policy["state"] == 1 and
                  policy["profile"] == key["mhz"], "wrong STANDARD profile")
        else:
            check(policy and policy["event"] == "manual", "no manual clock request")
            for k, mhz in key["mhz"].items():
                check(policy["tables"][k][policy["indices"][k]] == mhz, "wrong clock mask")
        hits = count = 0
        locked = False
        last = None
        for line in f:
            row = json.loads(line)
            event = row["event"]
            if event == "restored":
                check(locked and not f.readline(), "unexpected restoration")
                return count
            check(event in ("checking", "locked"), "interrupted clock log")
            stamp = row["ns"]
            check(last is None or 0 < stamp-last < 2_000_000_000, "clock sample gap")
            last = stamp
            if key.get("protocol") == "dpm-three-domain-v2":
                check(0 <= row["busy"] <= 100 and row["gfx_post_ds"] == (row["busy"] <= 15),
                      "invalid GFX sampling mode")
                matched = matches(row["busy"], row["mhz"], key["mhz"])
            else:
                matched = not row["busy"] or all(abs(row["mhz"][k]-v) <= .02*v
                                                for k,v in key["mhz"].items())
            hits = hits+1 if matched and row["busy"] >= 50 else 0
            locked = locked or hits >= 5
            check((event == "locked") == locked, "missing clock qualification")
            check(not locked or matched, "active clock drift")
            count += 1
    raise RuntimeError("no clock restoration record")

if __name__ == "__main__":
    load(int(sys.argv[1]), sys.argv[2])
