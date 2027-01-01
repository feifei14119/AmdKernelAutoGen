"""Bounded, disposable CPU work within a single online sweep."""

from copy import copy
import json
from math import isfinite
import multiprocessing as mp
import os
import resource
import signal
from time import monotonic

from asm_opt.core import digest, read, require, save, sha
from . import source_guard

MAX_RESULT = 32 << 20
MAX_ADDRESS = 1536 << 20


def validate(cfg):
    for k, low, high, default in [
        ("prefetch_workers", 0, 4, 0),
        ("round_prefetch_workers", 0, 4, 0),
        ("round_fast_cap", 0, cfg["max_fast"], 0),
        ("prefetch_seconds", 1, 1800, 180),
        ("first_round_fast", 0, cfg["max_fast"], 0),
    ]:
        value = cfg.get(k, default)
        require(type(value) is int and low <= value <= high, "invalid " + k)


def width(cfg, count):
    # Only precompute if every remaining first-round design is guaranteed
    # identical quotas, even without any binary duplicates or unused budget.
    if cfg.get("trace_policy") and not cfg.get("periodic_seeds"):
        return 0  # First proposals require an actual baseline capture.
    n = cfg.get("periodic_seeds") or cfg["batches"][0]
    limit = cfg.get("first_round_fast", 0)
    if (
        not limit
        or cfg.get("references")
        or cfg.get("hints")
        or min(cfg["max_gpu"], cfg["max_fast"]) < n * count
        or limit * count > cfg["max_fast"]
    ):
        return 0
    return min(cfg.get("prefetch_workers", 0), max(0, count - 1))


def ticket(context, symbol, n, fast):
    return digest(
        ["online-first/1", context, symbol, 0, n, fast, context["config"]["seed"]]
    )


def seed(cfg, rnd):
    return cfg["seed"] + rnd * 100003


def task_key(context, task, receipt=None):
    if receipt is not None:
        return digest(["online-att/1", task_key(context, task), receipt])
    symbol, history, rnd, n, fast = task
    if not rnd:
        return ticket(context, symbol, n, fast)
    # Normalize nested integer keys just as a checkpoint reload would.
    frozen = digest(json.loads(json.dumps(history)))
    return digest(["online-round/1", context, symbol, rnd, n, fast,
                   seed(context["config"], rnd), frozen])


def identity(space):
    # Cover the inputs consumed by Space, including optional offline orders.
    return digest(
        [
            space.symbol,
            space.cfg,
            space.mapped.base.cand["plan_sha256"],
            space.program.source,
            space.mapped.doc,
            space.imported,
            space.model,
        ]
    )


def produce(path, plan, folder, context, symbol, n, fast, rnd=0, history=None, evidence=None):
    """CPU proposals only. Feedback comes exclusively from this run."""
    os.environ.update(HIP_VISIBLE_DEVICES="", ROCR_VISIBLE_DEVICES="")
    signal.alarm(context["config"].get("prefetch_seconds", 180))
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(
        resource.RLIMIT_AS, (min(soft, MAX_ADDRESS) if soft >= 0 else MAX_ADDRESS, hard)
    )
    from gpu_sim.api import model_id
    from gpu_sim.profile import load

    from .online import tools
    from asm_opt_plugin.online_space import Space

    cfg = context["config"]
    # The worker can start asynchronously, after a checkout or file change.
    require(
        sha(plan) == context["plan"]
        and tools() == context["tools"]
        and model_id() == context["model"],
        "stale prefetch inputs",
    )
    space = Space(plan, read(plan), folder, symbol, load(), cfg)
    source = identity(space)
    history = history or []
    if evidence is not None:
        from .trace_policy import bind
        bind(space, history, evidence)
    key = task_key(context, (symbol, history, rnd, n, fast),
                   digest(evidence) if evidence is not None else None)
    t = monotonic()
    if not rnd and cfg.get("periodic_seeds"):
        from asm_opt.preschedule.warm_start import prepare
        require(not history, "preschedule expects Flat input")
        rows, stats = prepare(space, n, fast)
    else:
        rows, stats = space.generate(history, rnd, n, seed(cfg, rnd), fast)
    require(sha(plan) == context["plan"] and tools() == context["tools"]
            and model_id() == context["model"], "stale prefetch inputs after generation")
    save(
        path,
        {
            "ticket": key,
            "identity": source,
            "rows": rows,
            "stats": stats,
            "duration": monotonic() - t,
            "finished": monotonic(),
        },
    )


def restore(space, packet, key, n, fast):
    require(
        packet["ticket"] == key and packet["identity"] == identity(space), "input drift"
    )
    rows, stats = packet["rows"], packet["stats"]
    require(
        type(stats["fast"]) is int and 0 <= stats["fast"] <= fast
        and len(rows) <= n
        and len({r["id"] for r in rows}) == len(rows),
        "budget drift",
    )
    # Populate composed controls on the main thread before parallel builds.
    # Never pass a worker's proof, binary, source or executable to the compiler.
    groups = {}
    for row in rows:
        family = row["family"]
        if "@" in family and family not in space.controls:
            generate = space.control_generator(family)
            groups.setdefault((generate, tuple(row["order"])), set()).add(family)
    for (generate, order), pending in groups.items():
        for family in generate(list(order)):
            pending.discard(family)
            if not pending:
                break
        require(not pending, "missing composed control")
    for row in rows:
        actual = space.spec(row["family"], row["order"], row["parent"])
        require(all(row[k] == value for k, value in actual.items()), "proposal drift")
    return rows, stats


def close_process(proc):
    if proc.is_alive():
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    proc.join()
    proc.close()


class FirstRound:
    def __init__(self, tmp, plan, folders, context):
        self.tmp, self.plan, self.folders, self.context = tmp, plan, folders, context
        self.keys = context["queue"]
        cfg = context["config"]
        self.limit = width(cfg, len(self.keys))
        self.seconds = cfg.get("prefetch_seconds", 180)
        self.pending = {}

    def close(self):
        for path, proc, _ in self.pending.values():
            close_process(proc)
            path.unlink(missing_ok=True)
        self.pending.clear()

    def fill(self, records, current):
        if not self.limit:
            return
        cfg = self.context["config"]
        n, fast = cfg.get("periodic_seeds") or cfg["batches"][0], cfg["first_round_fast"]
        skip = {r["symbol"] for r in records} | {current}
        for symbol in self.keys:
            if len(self.pending) >= self.limit:
                break
            if symbol in skip or symbol in self.pending:
                continue
            if not self._start((symbol, [], 0, n, fast)):
                break

    def _start(self, task, evidence=None):
        source_guard.check()
        symbol, history, rnd, n, fast = task
        key = task_key(self.context, task, digest(evidence) if evidence is not None else None)
        path = self.tmp / ("proposal-" + key + ".json")
        args = path, self.plan, self.folders[symbol], self.context, symbol, n, fast
        proc = mp.get_context("spawn").Process(
            target=produce,
            args=args + ((rnd, history, evidence) if rnd else ()),
            daemon=True,
        )
        try:
            proc.start()
        except (OSError, RuntimeError):
            proc.close()
            return False
        self.pending[symbol] = path, proc, monotonic() + self.seconds
        return True

    def take(self, space, n, fast, rnd=0, history=None):
        item = self.pending.pop(space.symbol, None)
        if not item:
            return None, "serial"
        path, proc, deadline = item
        try:
            receipt = (getattr(space, "trace_feedback", None) or {}).get("receipt")
            key = task_key(self.context, (space.symbol, history, rnd, n, fast), receipt)
            if path.name != "proposal-" + key + ".json":
                return None, "changed"
            proc.join(max(0, deadline - monotonic()))
            if proc.is_alive():
                return None, "timeout"
            if proc.exitcode == -signal.SIGALRM:
                return None, "timeout"
            if proc.exitcode or path.stat().st_size > MAX_RESULT:
                return None, "discarded"
            packet = read(path)
            if packet["finished"] > deadline:
                return None, "timeout"
            from gpu_sim.api import model_id

            from .online import tools

            if tools() != self.context["tools"] or model_id() != self.context["model"]:
                return None, "changed"
            if sha(self.plan) != self.context["plan"]:
                return None, "changed"
            duration = packet["duration"]
            require(isfinite(duration) and 0 < duration <= self.seconds, "duration")
            # Isolate replay from live caches until all proposals pass.
            scratch = copy(space)
            scratch.controls = space.controls.copy()
            for name in ("_address_stream", "_address_tags"):
                scratch.__dict__.pop(name, None)
            rows, stats = restore(scratch, packet, key, n, fast)
            require(stats.get("trace", {}).get("receipt") == receipt,
                    "worker trace receipt drift")
            if rnd:
                seen = {space.base["id"], *(row["id"] for row in history)}
                for row in rows:
                    require(row["id"] not in seen and not {
                        "proof", "source", "binary", "plain_sha256", "confirmed"
                    }.intersection(row), "invalid proposal")
                    scratch.prove(row)
            source_guard.check()
            space.controls.update(scratch.controls)
            return (rows, stats, duration), "hit"
        except source_guard.SourceDrift:
            raise
        except Exception:
            # Speculation is optional. Errors in the real build, device checks
            # or replayed serial search are handled outside this block.
            return None, "discarded"
        finally:
            close_process(proc)
            path.unlink(missing_ok=True)


def round_width(cfg, count):
    if cfg.get("references") or cfg.get("hints"):
        return 0
    return min(cfg.get("round_prefetch_workers", 0), max(0, count - 1))


def predict(cfg, keys, records, current, limit):
    """Worst-case consumption can predict a quota, never reserve it."""
    from asm_opt.online import schedule

    projected = records.copy()
    task = current
    for _ in range(limit):
        symbol, _, rnd, n, fast = task
        if not rnd:
            return
        projected.append(dict(symbol=symbol, round=rnd, rows=[{}] * n,
                              stats={"fast": fast}, gain=0, rate=0))
        task, _ = schedule(cfg, keys, projected, 0)
        if not task or task[2] != rnd:
            return
        from .workpoint import feedback_task
        yield feedback_task(cfg, records, task)


class LaterRounds(FirstRound):
    def __init__(self, tmp, plan, folders, context):
        super().__init__(tmp, plan, folders, context)
        self.limit = round_width(context["config"], len(self.keys))
        self.rnd = None

    def fill(self, records, current):
        if not self.limit:
            return
        if self.rnd != current[2]:
            self.close()
            self.rnd = current[2]
        for task in predict(self.context["config"], self.keys, records, current, self.limit):
            if len(self.pending) >= self.limit:
                break
            evidence = None
            policy = self.context["config"].get("trace_policy")
            if policy:
                from .trace_policy import latest, trigger
                previous = [r for r in records if r["symbol"] == task[0]]
                if trigger(policy, previous):
                    continue  # A real capture must happen before any proposals.
                evidence = latest(previous)
            if task[0] not in self.pending and not self._start(task, evidence):
                break


def audit(context, records):
    """Replay actual assignments, never speculative work or the wall clock."""
    from asm_opt.online import schedule

    cfg = context["config"]
    if not (cfg.get("prefetch_workers") or cfg.get("round_prefetch_workers")):
        return
    reviewed = []
    keys = context["queue"]
    for rec in records:
        stat = rec["stats"]
        rnd = rec["round"]
        if not cfg.get("round_prefetch_workers") and rnd:
            require(len(reviewed) == len(keys) and "prefetch" not in stat,
                    "prefetch outside first sweep")
            continue
        task, _ = schedule(cfg, keys, reviewed, 0)
        require(task and (task[0], task[2]) == (rec["symbol"], rnd), "prefetch order")
        from .workpoint import feedback_task
        task = feedback_task(cfg, reviewed, task)
        reviewed.append(rec)
        if not rnd and not cfg.get("prefetch_workers"):
            require("prefetch" not in stat, "unexpected first sweep prefetch")
            continue
        _, _, _, n, fast = task
        stamp = stat["prefetch"]
        require(
            stamp["ticket"] == task_key(context, task, stat.get("trace", {}).get("receipt"))
            and not (stamp["status"] == "hit" and "capture" in stat)
            and len(rec["rows"]) <= n
            and 0 <= stat["fast"] <= fast,
            "prefetch quota",
        )
        available = round_width if rnd else width
        require(
            stamp["status"] in ("hit", "discarded", "serial", "timeout", "changed")
            and isfinite(stamp["effort"])
            and 0 <= stamp["effort"] <= cfg.get("prefetch_seconds", 180)
            and ((stamp["status"] == "hit") == (stamp["effort"] > 0))
            and (stamp["status"] != "hit" or available(cfg, len(keys))),
            "invalid prefetch status",
        )
