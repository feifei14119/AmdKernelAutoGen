import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from harness import jobs


def spec(**budget):
    return dict(id="probe", objective="recover", budget=budget, steps=[
        dict(id="second", role="review", depends=["first"]),
        dict(id="first", role="author")])


def ok(job, step, folder, timeout):
    (folder / "output").write_text(step["id"])
    return dict(status="pass", tokens=2)


@pytest.mark.parametrize("deps", [["second"], ["missing"], ["first", "first"]])
def test_bad_graph(tmp_path, deps):
    plan = spec()
    plan["steps"][0]["depends"] = deps
    with pytest.raises(ValueError):
        jobs.submit(tmp_path, plan)


def test_dependency_recovery(tmp_path):
    jobs.submit(tmp_path, spec())
    with pytest.raises(ValueError):
        jobs.submit(tmp_path, spec())
    assert jobs.tick(tmp_path, ok)["step"] == "first"
    assert jobs.tick(tmp_path, ok)["job_status"] == "pass"
    assert jobs.tick(tmp_path, ok)["status"] == "idle"
    state = jobs.status(tmp_path, "probe")
    assert state["used"]["tokens"] == 4
    first = Path(state["steps"][1]["attempts"][0]["folder"])
    (first / "output").write_text("forged")
    assert jobs.status(tmp_path, "probe")["status"] == "unresolved"


def test_changed_checkpoint_blocks_dispatch(tmp_path):
    jobs.submit(tmp_path, spec())
    jobs.tick(tmp_path, ok)
    next((tmp_path / "jobs/probe/first").glob("*/output")).unlink()
    assert jobs.tick(tmp_path, ok)["status"] == "idle"
    assert jobs.status(tmp_path, "probe")["status"] == "unresolved"
    assert not (tmp_path / "jobs/probe/second").exists()


@pytest.mark.parametrize("budget", [dict(max_tokens=1), dict(max_experiments=1), dict(max_tokens=2)])
def test_limits(tmp_path, budget):
    jobs.submit(tmp_path, spec(**budget))
    jobs.tick(tmp_path, ok)
    jobs.tick(tmp_path, ok)
    assert jobs.status(tmp_path, "probe")["status"] == "unresolved"


def test_explicit_failure_never_retried(tmp_path):
    jobs.submit(tmp_path, spec())
    jobs.tick(tmp_path, lambda *args: dict(status="fail", reason="rejected"))
    assert jobs.tick(tmp_path, ok)["status"] == "idle"
    assert jobs.status(tmp_path, "probe")["status"] == "fail"


def test_retry_cap(tmp_path):
    jobs.submit(tmp_path, spec(max_attempts=2))
    for _ in range(2):
        jobs.tick(tmp_path, lambda *args: dict(status="retry"))
    state = jobs.status(tmp_path, "probe")
    assert len(state["steps"][1]["attempts"]) == 2
    assert state["status"] == "unresolved"


def test_timeout(tmp_path):
    plan = spec(gpu_seconds=.1)
    plan["steps"][1]["gpu"] = True
    jobs.submit(tmp_path, plan)
    jobs.tick(tmp_path, lambda *args: time.sleep(30))
    state = jobs.status(tmp_path, "probe")
    assert state["status"] == "unresolved" and state["used"]["gpu_seconds"] >= .1


def wait_until(check):
    until = time.monotonic() + 5
    while time.monotonic() < until:
        if check():
            return
        time.sleep(.03)
    pytest.fail("state change timed out")


@pytest.mark.parametrize("lost", ["owner", "runner", "cancel"])
def test_cleanup_and_restart(tmp_path, lost):
    jobs.submit(tmp_path, spec())
    # Exercise independent processes, including a new-session grandchild.
    code = """
import os, subprocess, sys, time
from pathlib import Path
from harness import jobs
home = Path(sys.argv[1])
def run(job, step, folder, timeout):
    p = subprocess.Popen(["sleep", "30"], start_new_session=True)
    (folder / "pids").write_text(f"{os.getpid()} {p.pid}")
    time.sleep(30)
jobs.tick(home, run)
"""
    with subprocess.Popen([sys.executable, "-B", "-c", code, str(tmp_path)]) as owner:
        try:
            wait_until(lambda: any((tmp_path / "jobs").rglob("pids")))
            path = next((tmp_path / "jobs").rglob("pids"))
            runner, child = map(int, path.read_text().split())
            state = jobs.status(tmp_path, "probe")
            heartbeat = state["active"]["heartbeat"]
            wait_until(lambda: jobs.status(tmp_path, "probe")["active"]["heartbeat"] > heartbeat)
            assert jobs.tick(tmp_path, ok)["status"] == "idle"
            if lost == "owner":
                owner.kill()
            elif lost == "runner":
                os.kill(runner, signal.SIGKILL)
            else:
                jobs.cancel(tmp_path, "probe")
            owner.wait(timeout=5)
            wait_until(lambda: not Path(f"/proc/{child}").exists())
        finally:
            if owner.poll() is None:
                owner.kill()
    if lost == "cancel":
        assert jobs.status(tmp_path, "probe")["status"] == "cancelled"
        assert jobs.tick(tmp_path, ok)["status"] == "idle"
    else:
        wait_until(lambda: jobs.tick(tmp_path, ok)["status"] == "pass")
        assert len(jobs.status(tmp_path, "probe")["steps"][1]["attempts"]) == 2
        assert jobs.tick(tmp_path, ok)["job_status"] == "pass"


def test_partial_clone_is_retained_not_reused(tmp_path):
    jobs.submit(tmp_path, spec())

    def interrupted(job, step, folder, timeout):
        (folder / "source").mkdir()
        (folder / "source/partial").write_text("unfinished")
        os._exit(1)

    assert jobs.tick(tmp_path, interrupted)["status"] == "retry"
    assert jobs.tick(tmp_path, ok)["status"] == "pass"
    attempts = jobs.status(tmp_path, "probe")["steps"][1]["attempts"]
    assert attempts[0]["folder"] != attempts[1]["folder"]
    assert (Path(attempts[0]["folder"]) / "source/partial").read_text() == "unfinished"


def test_missing_token_usage_blocks_completion(tmp_path):
    jobs.submit(tmp_path, spec(max_tokens=10))
    assert jobs.tick(tmp_path, lambda *args: dict(status="pass"))["job_status"] == "unresolved"
    assert jobs.tick(tmp_path, ok)["status"] == "idle"


def test_failure_budget(tmp_path):
    jobs.submit(tmp_path, spec(max_failures=1, max_attempts=3))
    assert jobs.tick(tmp_path, lambda *args: dict(status="retry"))["status"] == "retry"
    assert jobs.tick(tmp_path, ok)["status"] == "idle"
    assert jobs.status(tmp_path, "probe")["status"] == "unresolved"
