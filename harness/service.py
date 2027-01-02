"""Local queue client and worker. SSH clients run the same client on the host."""
import fcntl
import json
import tempfile
from pathlib import Path
import time

from . import core, resources, sandbox, snapshot, secrets


def submit(home, root, spec):
    from . import jobs
    secrets.guard(spec)
    if core.git(root, "status", "--porcelain"):
        raise ValueError("commit source before dispatch")
    spec = secrets.guard(dict(spec, root=str(root), revision=core.git(root, "rev-parse", "HEAD"),
                              trusted=core.identity()))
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
    state = jobs.status(home, job["id"])
    if state["status"] != "running":
        raise ValueError("invalid job evidence")
    resume = None
    for row in state["steps"]:
        if row["id"] == step["id"] and len(row["attempts"]) > 1:
            saved = Path(row["attempts"][-2]["folder"]) / "checkpoint.json"
            if saved.exists():
                resume = json.loads(saved.read_text())
        if row["id"] in step.get("depends", []):
            prior = Path(row["attempts"][-1]["folder"]) / "answer.json"
            if prior.exists():
                if "provider" in config:
                    upstream = roles[row["role"]]
                    if ("provider" not in upstream or
                            not set(upstream["files"]) <= set(config["files"])):
                        raise ValueError("role context exceeds file scope")
                previous[row["id"]] = json.loads(prior.read_text())
    request = dict(role=role, objective=job["objective"], prompt=step["prompt"],
                   revision=job["revision"], dependencies=previous)
    folder = Path(folder)
    source, output = folder / "source", folder / "output"
    output.mkdir()
    with resources.lease("cpu", timeout):
        manifest = snapshot.freeze(root, source, job["revision"], False)
        (folder / "source.json").write_text(json.dumps(manifest))
        (folder / "request.json").write_text(json.dumps(secrets.guard(request)))
        if "provider" in config:
            from . import runtime
            if root != Path(config["_workspace"]).resolve():
                raise ValueError("workspace not authorized")
            available = state["budget"].get("max_tokens", 100000) - state["used"]["tokens"]
            answer = runtime.run(config,config["_provider"],request,source,output,folder,
                                 timeout,min(available,config.get("token_budget", 24000)),resume)
            (folder / "answer.json").write_text(json.dumps(secrets.guard(answer)))
            code = 0
        else:
            if config.get("gateway"):
                raise ValueError("use a broker provider for network access")
            argv = sandbox.prepare(source, output, config["command"], ephemeral=True)
            from .actions import _capture
            outcome, logs = _capture(argv, timeout, json.dumps(request).encode())
            code = outcome["code"]
            if outcome["status"] == "pass":
                decoded = secrets.guard(json.loads(logs["stdout"]))
                if decoded["status"] not in ("pass", "fail", "retry", "unresolved"):
                    raise ValueError("invalid worker outcome")
                (folder/"answer.json").write_text(json.dumps(decoded))
            (folder/"stderr").write_text(json.dumps({"bytes":len(logs["stderr"].encode())}))
            if code is None:
                return dict(status="unresolved", error="worker timeout")
        snapshot.verify(source, manifest)
    verify()
    if code:
        return dict(status="retry", code=code)
    answer = json.loads((folder / "answer.json").read_text())
    if not isinstance(answer.get("summary"), str) or not answer["summary"].strip():
        raise ValueError("empty worker result")
    result = dict(status=answer["status"], tokens=answer["tokens"], summary=answer["summary"])
    if answer.get("patch"):
        result["approval_digest"]=core.digest(answer["patch"])
    return result


def serve(home, config, gpu=False, once=False):
    from . import jobs
    secrets.isolate()
    roles = configuration(config)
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
    q = sub.add_parser("apply")
    q.add_argument("key")
    q.add_argument("config", type=Path)
    q.add_argument("--approve",required=True)
    sub.add_parser("submit").add_argument("file", type=Path)
    for name in ("job", "cancel"):
        sub.add_parser(name).add_argument("key")
    q = sub.add_parser("serve")
    q.add_argument("config", type=Path)
    q.add_argument("--once", action="store_true")
    q.add_argument("--gpu", action="store_true")


def cli(a, home, root):
    from . import jobs
    if a.action == "apply":
        return apply_review(home,root,a.key,a.config,a.approve)
    if a.action == "serve":
        return serve(home, a.config.resolve(), a.gpu, a.once)
    if a.action == "submit":
        return submit(home, root, json.loads(a.file.read_text()))
    return (jobs.status if a.action == "job" else jobs.cancel)(home, a.key)


def configuration(config):
    data = secrets.guard(json.loads(config.read_text()))
    if "providers" not in data:
        if any("provider" in r for r in data.values()):
            raise ValueError("missing provider registry")
        return data
    if not Path(data["workspace"]).is_absolute():
        raise ValueError("absolute workspace required")
    for role in data["roles"].values():
        if "provider" in role:
            role.update(_workspace=data["workspace"], _provider=data["providers"][role["provider"]])
    return data["roles"]


def apply_review(home, root, key, config, approval):
    from . import actions, jobs
    state = jobs.status(home, key)
    job = state["spec"]
    if (state["status"] != "pass" or job["trusted"] != core.identity()
            or job["root"] != str(root) or not approval):
        raise ValueError("need approved current job")
    roles = configuration(config)

    def receipt(step):
        role = roles[step["role"]]
        result = json.loads((Path(step["attempts"][-1]["folder"])/"answer.json").read_text())
        if (core.digest(role) != result["policy"] or result["status"] != "pass"
                or role["mode"] != result["mode"] or Path(role["_workspace"]).resolve() != root):
            raise ValueError("changed policy")
        return role, result

    review, = [r for r in state["steps"] if roles.get(r["role"], {}).get("mode") == "review"]
    policy, decision = receipt(review)
    spec, = [x for x in job["steps"] if x["id"] == review["id"]]
    editor, = [x for x in state["steps"] if x["id"] in spec["depends"]]
    rules, proposal = receipt(editor)
    patch = proposal["patch"]
    if (rules["mode"] != "edit" or patch != decision["patch"] or not patch
            or approval != core.digest(patch)):
        raise ValueError("patch approval mismatch")
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        source, output = Path(tmp)/"src", Path(tmp)/"out"
        output.mkdir()
        manifest = snapshot.freeze(root, source, job["revision"], False)
        for role in (rules, policy):
            tools = actions.Tools(source, output, role)
            tools.restore(patch)
            for name in role["tests"]:
                tools.call("test", {"name": name}, 60)
            if not tools.verified() or tools.patch() != patch:
                raise ValueError("verification failed")
        snapshot.verify(source, manifest)
    actions.apply(root, job["revision"], patch, rules)
    return dict(status="pass", applied=approval)
