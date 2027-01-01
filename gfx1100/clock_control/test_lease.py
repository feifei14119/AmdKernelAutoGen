import io
import json
import socket
import pytest
from . import lock_server as server, lease


def test_dynamic_dpm(tmp_path):
    f = tmp_path / "pp_dpm_sclk"
    for rows, observed in [("S: 70Mhz *\n1: 500Mhz\n2: 2482Mhz",70),
                           ("0: 500Mhz\n1: 1904Mhz *\n2: 2482Mhz",1904)]:
        f.write_text(rows)
        levels, now = server.table(tmp_path, "sclk")
        assert now == observed and levels == {"0":500, "1":2482}
        with pytest.raises(RuntimeError):
            server.select_levels({"sclk": levels}, {"sclk": 1904})
    with pytest.raises(RuntimeError):
        server.levels("0: 500Mhz *\n1: 2482Mhz *")


@pytest.mark.parametrize("failure", ["partial","interrupt","thermal","normal","manual"])
def test_restore(tmp_path, monkeypatch, failure):
    mode = tmp_path/server.POLICY
    mode.write_text("manual" if failure == "manual" else "auto")
    sensor = tmp_path/"hwmon/hwmon1"
    sensor.mkdir(parents=True)
    (sensor/"temp1_input").write_text("40000")
    (sensor/"temp1_crit").write_text("95000")
    if failure == "partial":
        (tmp_path/"pp_dpm_fclk").mkdir()
    def exercise():
        with server.manual(tmp_path, dict.fromkeys(server.DOMAINS, "1")):
            assert mode.read_text().strip() == "manual"
            if failure == "interrupt":
                raise KeyboardInterrupt
            if failure == "thermal":
                (sensor/"temp1_input").write_text("86000")
                server.temperature(tmp_path)
    if failure == "normal":
        exercise()
    else:
        with pytest.raises((KeyboardInterrupt, RuntimeError, OSError)):
            exercise()
    assert mode.read_text().strip() == ("manual" if failure == "manual" else "auto")


def test_drift(monkeypatch):
    i = iter([True]*5+[False])
    monkeypatch.setattr(server, "sample", lambda *_: dict(busy=75, matched=next(i)))
    monkeypatch.setattr(server.select, "select", lambda *_: ([], [], []))
    a,b = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with a,b,pytest.raises(RuntimeError,match="drift"):
        server.monitor(a, None, {}, 30)


def test_monitor_loss_reaps_workload():
    a,b = socket.socketpair(type=socket.SOCK_SEQPACKET)
    a.close()
    with b, pytest.raises(RuntimeError,match="manager lost"):
        lease.supervise(b, io.StringIO(), lambda: __import__("time").sleep(30))


def test_no_service(tmp_path, monkeypatch):
    monkeypatch.setattr(lease, "SOCKET", str(tmp_path/"missing"))
    monkeypatch.setattr(lease.os, "geteuid", lambda: 1000)
    with pytest.raises(RuntimeError,match="lock required"):
        lease.guarded(0, tmp_path/"test", lambda _: pytest.fail())
    assert not list(tmp_path.iterdir())


def test_full_handshake_without_gpu(monkeypatch, tmp_path):
    import multiprocessing
    import sys
    import subprocess
    import time
    path = str(tmp_path/"service")
    monkeypatch.setattr(lease, "SOCKET", path)
    monkeypatch.setattr(lease.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(lease.struct, "unpack", lambda *args: (1,0,0))
    start = subprocess.Popen
    monkeypatch.setattr(lease.subprocess, "Popen",
                        lambda *args: start([sys.executable,"-c","import time; time.sleep(5)"]))
    def server_loop():
        conn,_ = listener.accept()
        with conn:
            server.send(conn, event="offer", pci="a", mhz={"sclk":500})
            assert conn.recv(32) == b"begin"
            server.send(conn, event="manual")
            server.send(conn, event="checking")
            while True:
                server.send(conn, event="locked", ns=time.monotonic_ns())
                if server.select.select([conn], [], [], .05)[0]:
                    assert conn.recv(32) == b"finish"
                    server.send(conn, event="restored")
                    return
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(path)
        listener.listen()
        worker = multiprocessing.get_context("fork").Process(target=server_loop, daemon=True)
        worker.start()
        result = tmp_path/"key"
        def task(target):
            assert target == lease.current()
            result.write_text(target["pci"])
        log = lease.guarded(0, tmp_path/"run", task)
        assert result.read_text()=="a"
        assert json.loads(log.read_text().splitlines()[-1])["event"] == "restored"
        worker.join(2)
        assert worker.exitcode == 0


def test_replay(tmp_path):
    key = dict(pci="a", mhz=dict(sclk=500, mclk=1249, fclk=2301))
    log = tmp_path/"clock.jsonl"
    rows = [dict(event="offer", tolerance=.02, **key),
            dict(event="manual", indices=dict.fromkeys(key["mhz"],"0"),
                 tables={k:{"0":v} for k,v in key["mhz"].items()})]
    rows += [dict(event="checking" if i<4 else "locked", ns=i, busy=75, mhz=key["mhz"])
             for i in range(6)]
    def write():
        log.write_text("".join(json.dumps(v)+"\n" for v in rows))
    write()
    with pytest.raises(RuntimeError,match="restoration"):
        lease.replay(log,key)
    rows.append(dict(event="restored"))
    write()
    assert lease.replay(log,key)==6
    rows[-2]["mhz"]=dict(key["mhz"],fclk=1200)
    write()
    with pytest.raises(RuntimeError,match="drift"):
        lease.replay(log,key)


@pytest.mark.parametrize("phase", [None, "waiting", "checking", "locked"])
def test_restore_only_own_manual(tmp_path, monkeypatch, phase):
    for name in ("STATE", "STOP", "LOCK", "SOCKET"):
        monkeypatch.setattr(server, name, tmp_path/name)
    mode = tmp_path/server.POLICY
    mode.write_text("manual")
    if phase:
        server.state(tmp_path, 1000, {}, phase)
        with pytest.raises(RuntimeError, match="different device"):
            server.restore(tmp_path, 1001)
    if phase in (None, "waiting"):
        with pytest.raises(RuntimeError, match="unrelated"):
            server.restore(tmp_path, 1000)
        assert mode.read_text() == "manual"
        mode.write_text("auto")
    server.restore(tmp_path, 1000)
    assert mode.read_text().strip() == "auto"
    assert not server.STATE.exists()


def test_restore_signals_live_manager(tmp_path, monkeypatch):
    import threading
    import time
    for name in ("STATE", "STOP", "LOCK", "SOCKET"):
        monkeypatch.setattr(server, name, tmp_path/name)
    mode = tmp_path/server.POLICY
    mode.write_text("manual")
    server.state(tmp_path, 1000, {}, "locked")
    with server.LOCK.open("a") as lock:
        server.fcntl.flock(lock, server.fcntl.LOCK_EX)
        def manager():
            deadline = time.monotonic()+3
            while not server.STOP.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            with pytest.raises(InterruptedError):
                server.cancel_requested()
            mode.write_text("auto")
            server.STATE.unlink()
            server.fcntl.flock(lock, server.fcntl.LOCK_UN)
        worker = threading.Thread(target=manager)
        worker.start()
        server.restore(tmp_path, 1000)
        worker.join()
    assert mode.read_text() == "auto" and not server.STOP.exists()


def test_dead_listener_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "STATE", tmp_path/"state")
    policy = tmp_path/server.POLICY
    policy.write_text("auto")
    server.state(tmp_path, 1000, {}, "waiting")
    with pytest.raises(RuntimeError):
        server.prepare(tmp_path, 1001)
    policy.write_text("manual")
    with pytest.raises(RuntimeError):
        server.prepare(tmp_path, 1000)
    policy.write_text("auto")
    server.prepare(tmp_path, 1000)
    assert not server.STATE.exists()
    server.state(tmp_path, 1000, {}, "locked")
    with pytest.raises(RuntimeError):
        server.prepare(tmp_path, 1000)


def test_post_ds_activity_and_clock_snapshot():
    import struct
    data = bytearray(120)
    struct.pack_into("<HBB", data, 0, 120, 1, 3)
    struct.pack_into("<H", data, 16, 15)
    struct.pack_into("<HHH", data, 54, 110, 800, 900)
    assert server.gfx_metrics(data) == (15,110,900)
    with pytest.raises(RuntimeError):
        server.gfx_metrics(data[:-1])
    target = dict(sclk=1000, mclk=900, fclk=2000)
    gated = dict(target, sclk=110)
    assert server.matches(15,gated,target)
    assert not server.matches(16,gated,target)
    assert not server.matches(0,dict(gated,mclk=850),target)
    assert not server.matches(8,dict(gated,fclk=1800),target)
