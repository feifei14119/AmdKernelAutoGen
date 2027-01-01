"""Local queue client and worker. SSH clients run the same client on the host."""
import fcntl
import json
from pathlib import Path
import subprocess
import time

from . import core, resources, sandbox, snapshot


def submit(home, root, spec):
    from . import jobs
    if core.git(root, "status", "--porcelain"):
        raise ValueError("commit source before dispatch")
    spec = dict(spec, root=str(root), revision=core.git(root, "rev-parse", "HEAD"),
                trusted=core.identity())
    for step in spec["steps"]:
        if step.get("gpu", False) and step["role"] != "gate":
            raise ValueError("GPU requires managed gate")
        if step["role"] == "gate":
            plan = core.load(home, step["task"])
            if (step["gate"] in core.PROJECTS[plan["project"]].GPU_GATES) != step.get("gpu", False):
                raise ValueError("declare correct resource")
            step["plan"] = core.digest(plan)
    return jobs.submit(home, spec)


def dispatch(home, roles, gpu, job, step, folder, timeout):
    from . import jobs
    root = Path(job["root"])
    def verify():
        if (core.identity() != job["trusted"] or core.git(root,"rev-parse","HEAD") != job["revision"]
                or core.git(root, "status", "--porcelain")):
            raise ValueError("dispatch source changed")
    verify()
    role = step["role"]
    if role == "gate":
        plan = core.load(home, step["task"])
        if core.digest(plan) != step["plan"] or (step.get("gpu") and not gpu):
            raise ValueError("unapproved gate")
        resume = step.get("resume_id") or core.interrupted(home, step["task"], core.scope(root, plan), step["gate"])
        result = core.execute(home, root, step["task"], step["gate"], gpu, resume_id=resume)
        result["tokens"] = 0
        verify()
        return result
    config = roles[role]
    previous = {}
    for row in jobs.status(home, job["id"])["steps"]:
        if row["id"] in step.get("depends", []):
            prior = Path(row["attempts"][-1]["folder"]) / "answer.json"
            if prior.exists():
                previous[row["id"]] = json.loads(prior.read_text())
    request = dict(role=role, objective=job["objective"], prompt=step["prompt"],
                   revision=job["revision"], dependencies=previous)
    folder = Path(folder)
    source, output = folder / "source", folder / "output"
    output.mkdir()
    with resources.lease("cpu", timeout):
        manifest = snapshot.freeze(root, source, job["revision"], False)
        (folder / "source.json").write_text(json.dumps(manifest))
        # Workers read the checkout and return proposed patches. No implicit application.
        argv = config["command"]
        if config.get("gateway"):
            # Trusted stdin-only network gateway, isolated from development context by operator.
            cwd = output
        else:
            argv = sandbox.prepare(source, output, argv)
            cwd = source
        (folder / "request.json").write_text(json.dumps(request))
        with (folder / "answer.json").open("xb") as out, (folder / "stderr").open("xb") as err:
            code = subprocess.run(argv, cwd=cwd, input=json.dumps(request).encode(),
                                  stdout=out, stderr=err, timeout=timeout).returncode
        snapshot.verify(source, manifest)
    verify()
    if code:
        return dict(status="retry", code=code)
    answer = json.loads((folder / "answer.json").read_text())
    if not isinstance(answer.get("summary"), str) or not answer["summary"].strip():
        raise ValueError("empty worker result")
    return dict(status=answer["status"], tokens=answer["tokens"], summary=answer["summary"])


def serve(home, config, gpu=False, once=False):
    from . import jobs
    roles = json.loads(config.read_text())
    def run(*args):
        return dispatch(home, roles, gpu, *args)
    with (home / "service.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            result = jobs.tick(home, run)
            if once:
                return result
            if result["status"] == "idle":
                time.sleep(1)
            else:
                print(json.dumps(result), flush=True)


def arguments(sub):
    sub.add_parser("submit").add_argument("file", type=Path)
    for name in ("job", "cancel"):
        sub.add_parser(name).add_argument("key")
    q = sub.add_parser("serve")
    q.add_argument("config", type=Path)
    q.add_argument("--once", action="store_true")
    q.add_argument("--gpu", action="store_true")


def cli(a, home, root):
    from . import jobs
    if a.action == "serve":
        return serve(home, a.config.resolve(), a.gpu, a.once)
    if a.action == "submit":
        return submit(home, root, json.loads(a.file.read_text()))
    return (jobs.status if a.action == "job" else jobs.cancel)(home, a.key)
