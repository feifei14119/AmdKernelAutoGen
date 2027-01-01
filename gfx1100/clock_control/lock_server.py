"""One-shot Navi 31 DPM manager. Run as a standalone isolated Python script."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import struct
import sys
import time

LOCK = Path("/run/gfx1100-clock.lock")
STATE = Path("/run/gfx1100-clock.json")
STOP = Path("/run/gfx1100-clock.stop")
SOCKET = "/run/gfx1100-clock.sock"
DOMAINS = ("sclk", "mclk", "fclk")
POLICY = "power_dpm_force_performance_level"


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def levels(text):
    available, current = {}, []
    for line in text.splitlines():
        match = re.fullmatch(r"\s*(\d+|S):\s*(\d+)\s*MHz\s*(\*)?\s*", line, re.I)
        check(match, f"unexpected clock entry {line!r}")
        key, value, active = match.groups()
        if key.isdecimal():
            check(key not in available, "duplicate DPM index")
            available[key] = int(value)
        if active:
            current.append(int(value))
    check(available and len(current) <= 1, "ambiguous DPM table")
    return available, current[0] if current else None


def table(path, name):
    available, current = levels((path / ("pp_dpm_" + name)).read_text())
    if name == "sclk":
        # SMU 13 fine-grained GFX DPM masks address min/max only. The
        # printed middle row and even the display indices can change.
        values = sorted(set(available.values()))
        check(len(values) in (2, 3), "unknown GFX DPM format")
        available = {"0": values[0], "1": values[-1]}
    return available, current


def temperature(path):
    temps = {}
    for crit in path.glob("hwmon/hwmon*/temp*_crit"):
        value = int(crit.with_name(crit.name.replace("_crit", "_input")).read_text())
        check(0 < value < int(crit.read_text()) - 10000, f"temperature guard {crit.name}: {value}")
        temps[crit.name] = value
    check(temps, "missing thermal limits")
    return temps


def select_levels(tables, request):
    result = {}
    for key in DOMAINS:
        matches = [i for i, mhz in tables[key].items() if mhz == request[key] > 0]
        check(len(matches) == 1, f"{key} needs one supported MHz value from {tables[key]}")
        result[key] = matches[0]
    return result


def write(file, value):
    data = (value + "\n").encode()
    with file.open("wb", buffering=0) as out:
        check(out.write(data) == len(data), f"short write {file}")


@contextmanager
def manual(path, indices):
    mode = path / POLICY
    check(mode.read_text().strip() == "auto", "initial policy must be auto")
    temperature(path)
    try:
        write(mode, "manual")
        check(mode.read_text().strip() == "manual", "manual refused")
        for name in DOMAINS:
            write(path / ("pp_dpm_" + name), indices[name])
        yield
    finally:
        with blocked():
            write(mode, "auto")
            check(mode.read_text().strip() == "auto", "AUTO RESTORATION FAILED")
            print("restored auto", flush=True)


@contextmanager
def blocked():
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGHUP, signal.SIGTERM})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def gfx_metrics(data):
    # Linux gpu_metrics_v1_3. Read activity and clocks from one SMU snapshot.
    check(len(data) == 120 and struct.unpack_from("<HBB", data) == (120, 1, 3),
          "unsupported gpu_metrics ABI")
    busy, = struct.unpack_from("<H", data, 16)
    gfx, _, mem = struct.unpack_from("<HHH", data, 54)
    check(busy <= 100 and gfx != 65535 and 0 < mem < 65535, "invalid GPU telemetry")
    return busy, gfx, mem


def matches(busy, values, request):
    # smu_v13_0_0_get_gpu_metrics reports PostDs at <=15% activity.
    # That GFX reading includes sleep. UCLK and FCLK remain current clocks.
    return all((k == "sclk" and busy <= 15) or abs(values[k]-v) <= .02*v
               for k, v in request.items())


def sample(path, request, policy="manual"):
    check((path / POLICY).read_text().strip() == policy, f"{policy} mode lost")
    busy, gfx, mem = gfx_metrics((path / "gpu_metrics").read_bytes())
    values = dict(sclk=gfx, mclk=mem, fclk=table(path, "fclk")[1])
    check(values["fclk"] is not None, "invalid FCLK telemetry")
    return dict(ns=time.monotonic_ns(), busy=busy, mhz=values, gfx_post_ds=busy <= 15,
                matched=matches(busy, values, request), temperatures=temperature(path))


def send(conn, **data):
    conn.sendall(json.dumps(data).encode())


def state(path, uid, request, phase):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(pci=path.name, uid=uid, mhz=request, phase=phase)))
    tmp.chmod(0o644)
    tmp.replace(STATE)


def restore(path, uid):
    """Request cooperative shutdown. Only recover manual mode owned by this lease."""
    with LOCK.open("a") as lock:
        owner = json.loads(STATE.read_text()) if STATE.exists() else None
        if owner:
            check((owner["pci"], owner["uid"]) == (path.name, uid), "different device or user")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            check(owner, "manager starting, retry")
            STOP.touch()
            deadline = time.monotonic() + 12
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    check(time.monotonic() < deadline, "manager did not stop, inspect terminal")
                    time.sleep(.1)
        owner = json.loads(STATE.read_text()) if STATE.exists() else None
        if owner:
            check((owner["pci"], owner["uid"]) == (path.name, uid), "different device or user")
        mode = path / POLICY
        if mode.read_text().strip() != "auto":
            check(owner and owner["phase"] in ("checking", "locked") and
                  mode.read_text().strip() == "manual", "refusing to override unrelated policy")
            write(mode, "auto")
        check(mode.read_text().strip() == "auto", "AUTO RESTORATION FAILED")
        STOP.unlink(missing_ok=True)
        STATE.unlink(missing_ok=True)
        Path(SOCKET).unlink(missing_ok=True)
        print("已确认 AUTO", path.name)


def cancel_requested():
    if STOP.exists():
        raise InterruptedError("用户请求恢复 AUTO")


def monitor(conn, path, request, seconds, uid=None, ctx=None):
    start = last = time.monotonic()
    hits = 0
    ready = False
    while True:
        if uid is not None:
            cancel_requested()
        if ctx is not None:
            ctx.healthy()
            check(ctx.state() == 1, "STANDARD context lost")
        obs = sample(path, request, "profile_standard" if ctx is not None else "manual")
        now = time.monotonic()
        check(now - start < seconds and now - last < 2, "expired or stalled monitor")
        last = now
        if not ready:
            check(now - start < 12, "no sustained three-domain lock under load")
            hits = hits + 1 if obs["busy"] >= 50 and obs["matched"] else 0
            ready = hits >= 5
            if ready and uid is not None:
                state(path, uid, request, "locked")
                print("三域带载验收通过", request, flush=True)
        if ready and not obs["matched"]:
            send(conn, event="lost", **obs)
            raise RuntimeError(f"clock drift {obs}")
        send(conn, event="locked" if ready else "checking", **obs)
        if select.select([conn], [], [], .2)[0]:
            check(conn.recv(16) == b"finish" and ready, "client disconnected")
            return


def wake(path):
    # An existing render fd does not prevent runtime suspend during accept().
    # Reopening it resumes the device before amdgpu checks DPM attributes.
    return open("/dev/dri/by-path/pci-" + path.name + "-render", "rb", buffering=0)


def prepare(path, uid):
    # Caller holds the exclusive manager lock. A dead listener can leave
    # a waiting record even though it never wrote a DPM attribute.
    check((path / POLICY).read_text().strip() == "auto", "initial policy must be auto")
    if STATE.exists():
        old = json.loads(STATE.read_text())
        check((old["pci"], old["uid"], old["phase"]) == (path.name, uid, "waiting"),
              "previous session not cleared, run clock.sh restore")
        STATE.unlink()


def serve(path, request, seconds, uid):
    with LOCK.open("a") as lock, socket.socket(
            socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        prepare(path, uid)
        STOP.unlink(missing_ok=True)
        Path(SOCKET).unlink(missing_ok=True)
        server.bind(SOCKET)
        try:
            os.chown(SOCKET, uid, -1)
            os.chmod(SOCKET, 0o600)
            server.listen(1)
            state(path, uid, request, "waiting")
            deadline = time.monotonic() + 900
            print("waiting for client", uid, path.name, request, flush=True)
            while not select.select([server], [], [], .2)[0]:
                cancel_requested()
                check(time.monotonic() < deadline, "connection timed out")
            cancel_requested()
            conn, _ = server.accept()
            with conn, wake(path):
                conn.settimeout(5)
                _, peer, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                check(peer == uid, "wrong user")
                send(conn, event="offer", pci=path.name, mhz=request, seconds=seconds,
                     driver=os.uname().release, vbios=(path / "vbios_version").read_text().strip(),
                     start_unix_ns=time.time_ns(), tolerance=.02)
                check(conn.recv(32) == b"begin", "client refused")
                tables = {k: table(path, k)[0] for k in DOMAINS}
                indices = select_levels(tables, request)
                cancel_requested()
                state(path, uid, request, "checking")
                with manual(path, indices):
                    send(conn, event="manual", indices=indices, tables=tables)
                    monitor(conn, path, request, seconds, uid)
                send(conn, event="restored")
        finally:
            Path(SOCKET).unlink(missing_ok=True)
            with wake(path):
                if (path / POLICY).read_text().strip() == "auto":
                    STATE.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pci", required=True)
    parser.add_argument("--seconds", type=int, default=14400)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--probe", action="store_true")
    action.add_argument("--restore", action="store_true")
    for key in DOMAINS:
        parser.add_argument("--" + key, type=int)
    args = parser.parse_args()
    check(re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]", args.pci), "invalid PCI")
    path = Path("/sys/bus/pci/devices") / args.pci
    check((path / "vendor").read_text().strip() == "0x1002" and
          (path / "device").read_text().strip() == "0x744c", "expected Navi 31")
    with wake(path):
        if args.probe:
            info = json.loads(STATE.read_text()) if STATE.exists() else None
            print(json.dumps(dict(pci=args.pci, manager=info, mode=(path / POLICY).read_text().strip(),
                                  temperatures=temperature(path),
                                  domains={k: table(path,k) for k in DOMAINS})))
            return
        uid = int(os.environ.get("SUDO_UID", "0"))
        check(sys.flags.isolated and sys.flags.no_site and os.geteuid() == 0 and uid > 0,
              "use sudo /usr/bin/python3 -I -S lock_server.py")
        os.umask(0o077)
        if args.restore:
            restore(path, uid)
            return
        check(15 <= args.seconds <= 21600, "timeout outside 15..21600 seconds")
        request = {k: getattr(args,k) for k in DOMAINS}
        select_levels({k: table(path,k)[0] for k in DOMAINS}, request)
        def stop(*_):
            raise KeyboardInterrupt
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, stop)
        serve(path, request, args.seconds, uid)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as exc:
        sys.exit(str(exc))
