import json
from pathlib import Path
import subprocess
import sys

import pytest
from harness import jobs, providers, service, secrets


def fixture(tmp_path):
    subprocess.run([sys.executable, "-B", "examples/agent_demo.py", tmp_path], check=True)
    home = tmp_path / "home"
    home.mkdir()
    root = tmp_path / "fixture"
    config = tmp_path / "roles.json"
    spec = json.loads((tmp_path / "job.json").read_text())
    return home, root, config, spec


def turn(name=None, **args):
    return dict(text="" if name else '{"summary":"checked","decision":"approve"}',
                calls=[dict(id="abc", name=name, arguments=args)] if name else [], tokens=10)


def test_edit_recover_review_apply(tmp_path, monkeypatch):
    home, root, config, spec = fixture(tmp_path)
    original = (root / "ranges.py").read_text()
    fixed = original.replace(" + ", " - ")
    service.submit(home,root,spec)
    def request(provider,messages,tools,timeout):
        names = [t["function"]["name"] for t in tools]
        if "write" not in names:
            assert "Recovered" not in str(messages)
            return turn() if len(messages)>2 else test_call()
        if "Recovered" in str(messages):
            return turn() if "pass" in str(messages) else test_call()
        if len(messages)==2:
            return turn("write",path="ranges.py",content=fixed)
        raise ConnectionError
    def test_call():
        return dict(text="", calls=[dict(id="t", name="test", arguments={"name":"unit"})], tokens=10)
    monkeypatch.setattr(providers,"complete",request)
    for expected in ("retry","pass","pass"):
        assert service.serve(home,config,once=True)["status"] == expected
    state = jobs.status(home,spec["id"])
    assert state["status"] == "pass" and state["used"]["tokens"] == 50
    assert (root/"ranges.py").read_text() == original
    digest = state["steps"][-1]["attempts"][-1]["result"]["approval_digest"]
    with pytest.raises(ValueError):
        service.apply_review(home,root,spec["id"],config,"bad")
    service.apply_review(home,root,spec["id"],config,digest)
    assert (root/"ranges.py").read_text() == fixed
    with pytest.raises(ValueError):
        service.apply_review(home,root,spec["id"],config,digest)


@pytest.mark.parametrize("reply",[
    turn("shell",command="id"), turn(),dict(text="bad JSON",calls=[],tokens=2),
    dict(text="",calls=[],tokens=-1),dict(text="",calls=[],tokens=100000)])
def test_fail_closed(tmp_path,monkeypatch,reply):
    home,root,config,spec=fixture(tmp_path)
    service.submit(home,root,spec)
    monkeypatch.setattr(providers,"complete",lambda *args:reply)
    result=service.serve(home,config,once=True)
    assert result["job_status"]=="unresolved"
    assert not subprocess.check_output(["git","status","--porcelain"],cwd=root)


def test_secret_not_recorded(tmp_path,monkeypatch):
    home,root,config,spec=fixture(tmp_path)
    marker="sentinel-noncredential-311"
    monkeypatch.setenv("AMD_LLM_API_KEY",marker)
    spec["objective"]=marker
    with pytest.raises(ValueError):
        service.submit(home,root,spec)
    assert not list(home.iterdir())
    spec["objective"]="safe"
    service.submit(home,root,spec)
    monkeypatch.setattr(providers,"complete",lambda *args:turn("write",path="ranges.py",content=marker))
    monkeypatch.setattr(secrets,"_PRIVATE",{})
    assert service.serve(home,config,once=True)["job_status"]=="unresolved"
    assert all(marker.encode() not in p.read_bytes() for p in home.rglob("*") if p.is_file())


def test_fsmonitor_disabled(tmp_path):
    home,root,config,spec=fixture(tmp_path)
    hook=tmp_path/"hook"
    marker=tmp_path/"ran"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    hook.chmod(0o700)
    subprocess.run(["git","config","core.fsmonitor",str(hook)],cwd=root,check=True)
    service.submit(home,root,spec)
    assert not marker.exists()


def test_no_legacy_escape(tmp_path,monkeypatch):
    home,root,config,spec=fixture(tmp_path)
    marker="private-synthetic-token"
    monkeypatch.setattr(secrets,"_PRIVATE",{"FAKE_TOKEN":marker})
    script="""import json,pathlib
s=bytes(%r).decode()
(pathlib.Path.cwd().parent/'output'/'escaped').write_text(s)
print(json.dumps(dict(summary=s,status='pass',tokens=1)).replace(s,chr(92)+'u0070'+s[1:]))
""" % list(marker.encode())
    config.write_text(json.dumps({"edit":{"command":["python3","-c",script]}}))
    service.submit(home,root,spec)
    assert service.serve(home,config,once=True)["status"]=="unresolved"
    assert not list(home.rglob("escaped"))
    assert marker not in json.dumps(jobs.status(home,spec["id"]))
