import select
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from harness.resources import lease, waiting
from harness.sandbox import prepare


def wait_for_ticket(kind):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if any(f"-{kind}-" in ticket for ticket in waiting()):
            return
        time.sleep(.01)
    pytest.fail(f"{kind} did not enqueue")


def test_no_writer_starvation():
    def take():
        with lease("gpu", 5):
            return True
    with ThreadPoolExecutor() as pool:
        with lease("compile", 1):
            job = pool.submit(take)
            wait_for_ticket("gpu")
            with pytest.raises(TimeoutError):
                with lease("cpu", .1):
                    pass
        assert job.result()


def test_namespace(tmp_path):
    source = tmp_path / "src"
    out = tmp_path / "result"
    source.mkdir()
    out.mkdir()
    (source / "data").write_text("x")
    secret = tmp_path / "secret"
    secret.touch()
    command = ["bash", "-ec", 'test ! -e "$1"; ! touch data; touch gen/ok; cp data "$2"',
               "_", str(secret), str(out)]
    subprocess.run(prepare(source, out, command, ["gen"]), check=True)
    assert (source/"gen/ok").exists() and (out/"data").read_text() == "x"


def test_dead_waiter(isolated_queue):
    abandoned = isolated_queue / "000-gpu.ticket"
    abandoned.touch()
    with lease("cpu", 1):
        assert not abandoned.exists()
        with lease("compile", 1):
            with pytest.raises(TimeoutError):
                with lease("trace", .05):
                    pytest.fail("exclusive measurement overlapped compilation")
    assert not waiting()


def test_exclusive_queue_across_processes(isolated_queue):
    # Independent interpreters have separate descriptors and no inherited
    # parent leases. Only the queue path is shared.
    worker = """
from pathlib import Path
import sys
from harness import resources
queue = Path(sys.argv[1])
resources.queue_root = lambda: queue
sys.stdin.readline()
with resources.lease("gpu", 10):
    print("reserved", flush=True)
    sys.stdin.readline()
"""
    with subprocess.Popen([sys.executable, "-B", "-c", worker, str(isolated_queue)],
                          stdout=subprocess.PIPE, stdin=subprocess.PIPE, text=True) as proc:
        try:
            with proc.stdin:
                with lease("compile", 1):
                    proc.stdin.write("begin\n")
                    proc.stdin.flush()
                    wait_for_ticket("gpu")
                    with pytest.raises(TimeoutError):
                        with lease("cpu", .1):
                            pytest.fail("reader jumped ahead of queued exclusive worker")
                assert select.select([proc.stdout], [], [], 5)[0]
                assert proc.stdout.readline() == "reserved\n"
                for kind in ("cpu", "compile", "gpu"):
                    with pytest.raises(TimeoutError):
                        with lease(kind, .1):
                            pytest.fail(f"{kind} overlapped exclusive reservation")
                proc.stdin.write("release\n")
            assert proc.wait(timeout=5) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
    with lease("compile", 1):
        assert not waiting()
