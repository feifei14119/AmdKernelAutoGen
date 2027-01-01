"""One search transaction, executable with either live GPU or audited receipts."""

import random
from copy import copy
from asm_opt.micro.domain import Domain
from asm_opt.micro.neighborhood import Limits
from asm_opt.micro.scheduling import windows
from asm_opt_plugin.static_search import portfolio as generate
from collections import Counter
from pathlib import Path
from statistics import linear_regression

from asm_opt import harness
from asm_opt.analysis import dependencies
from asm_opt.comparison import compare
from asm_opt.core import digest, event, read, require, save, sha
from asm_opt.frontend import parse
from asm_opt.micro.search import explore, refine
from asm_opt.micro import portfolio, hardware
from itertools import chain
from asm_opt.plugin import load

from asm_opt_plugin.diagnostics import checked_trace
from asm_opt_plugin.l2.plugin import diagnose
from S3_asm.lower import flat_program

ROOT = Path(__file__).resolve().parents[1]


def decision(timings, model_us):
    if timings["aa"]["verdict"] != "INCONCLUSIVE" or not timings["aa"]["rank"]:
        return "NOISY"
    if (
        min(
            timings["confirm"]["candidate_us"],
            timings["confirm"]["baseline_us"],
            timings["asm"]["baseline_us"],
        )
        < model_us
    ):
        return "REVIEW_BOUND"
    if any(timings[k]["verdict"] == "LOSS" for k in ("confirm", "replicate", "asm")):
        return "LOSS"
    if any(timings[k]["verdict"] != "WIN" for k in ("confirm", "replicate", "asm")):
        return "INCONCLUSIVE"
    for row in timings["series"]["rows"]:
        if (
            row["interval"][0] is None
            or row["interval"][0] < timings["series"]["policy"]["regression_ratio_floor"]
        ):
            return "NONINFERIORITY_UNPROVEN"
    return "WIN"


class Session:
    def __init__(self, root, job, profile, row, audit=False):
        self.dir = root / row["symbol"]
        self.job = job
        self.row = row
        self.audit = audit
        self.cfg = job["config"]
        self.profile = profile
        self.host = root / "host"

        self.attempts = {}
        self.identity = None

    def record(self, path, data):
        if self.audit:
            require(digest(read(path)) == digest(data), "receipt mismatch " + str(path))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            save(path, data)

    def log(self, stage, **data):
        if not self.audit:
            event(self.dir, stage, **data)

    def prepare(self):
        row = self.row
        ctx, ph = load(ROOT / "asm_opt_plugin/l2")
        p = parse((Path(self.job["kernels"]) / row["source"]).read_text())
        ctx.identify(p, dict(parent=row, plan=self.job["plan"]))
        self.ctx = ctx
        self.b = b = ctx.base
        self.source = p.source
        flat = b.source.with_suffix(".flat.s")
        require(sha(flat) == row["flat_sha256"], "flat input drift")
        p = ctx.p = flat_program(p, flat.read_text())
        self.original = list(range(len(ctx.ids)))
        graph = dependencies(p, ctx.constraints(p))
        domain = ctx.domain(graph)
        limits = Limits.preset(self.cfg["search_mode"], **self.cfg["search_limits"])
        require(not limits.cpu_seconds, "replay needs a deterministic evaluation budget")
        self.profile = copy(self.profile)
        self.profile.launch = dict(self.profile.launch, active_wgps=b.pipe["grid"])
        allowed = set(domain["allowed"])
        scopes = domain["sync_scopes"]
        groups = domain["operation_groups"]
        if not self.cfg.get("use_groups", True):
            groups = [g for g in groups if g.get("strength") != "soft"]
            domain["operation_groups"] = groups
        domain["mixed"] = windows(p, graph, allowed)
        space = Domain(p, graph, allowed, scopes, groups, wait_level=self.cfg["wait_level"],
                       free_reads=limits.free_reads, free_matrix=limits.free_matrix)
        domain["constraints"] = space.stats
        self.guard = lambda order: space.accepts(order, limits.relaxation == "strict")
        candidates = generate(p, graph, allowed, self.cfg["seed"], self.profile.device,
                              self.profile.launch["cache"], scopes, domain["loops"],
                              limits, b, groups, self.cfg["wait_level"])
        proposals = ((family, moves) for family, moves, _ in candidates)
        self.record(
            self.dir / "manifest.json",
            dict(
                parent=row,
                plugin=ph,
                inputs=b.identity,
                l1_to_asm=ctx.ids,
                domain=domain,
                context=digest([row, self.cfg, self.profile.info]),
            ),
        )
        self.record(self.dir / "analysis.json", dict(code=p.code, **graph))
        archive = explore(p, graph, domain, self.profile, self.cfg, ctx.check,
                          proposed=proposals, guard=self.guard)
        self.graph = graph
        self.domain = domain
        self.record(self.dir / "archive.json", archive)
        pool = archive["legal"]
        require(pool, "no legal instruction schedules")
        self.write_sources(pool)
        self.pool = pool
        self.result = dict(
            symbol=row["symbol"],
            slots=b.slots,
            parent=row["parent"],
            problem=b.cand["problem"],
            model_us=b.cand["model"]["model_us"],
            legal=len(pool),
            rejected=len(archive["rejected"]),
            baseline_projection=hardware.evaluate(
                p, domain, list(range(len(p.code))), {}, self.profile, self.cfg["scheduler"]
            )
            if self.cfg.get("scheduler")
            else {},
            status="PENDING",
            trials=[],
            timings={},
            traces={},
        )
        print(row["symbol"], "legal", len(pool), "rejected", len(archive["rejected"]), flush=True)

    def write_sources(self, pool):
        p = self.ctx.p
        for v in pool:
            f = self.dir / "candidates" / v["id"] / "kernel.s"
            if not self.audit:
                f.parent.mkdir(parents=True, exist_ok=False)
                f.write_text(p.render(v["order"], {int(i): s for i, s in v["fixes"].items()}))
            require(sha(f) == v["source_sha256"], "source drift")

    def refine(self, hist, rnd):
        cfg = self.cfg.get("scheduler")
        stream = refine(self.pool, hist, self.cfg["width"])
        if cfg:
            stream = chain(stream, portfolio.mutations(self.pool, hist, self.cfg, rnd, self.domain))
        archive = explore(
            self.ctx.p,
            self.graph,
            self.domain,
            self.profile,
            self.cfg,
            self.ctx.check,
            proposed=stream, guard=self.guard,
        )
        known = {v["id"] for v in self.pool}
        new = [v for v in archive["legal"] if v["id"] not in known]
        if cfg:
            capacity = cfg["population"] - len(self.pool)
            if len(new) > capacity:
                new = new[:capacity]
                archive["stop"] = "population"
            archive["legal"] = new
        self.record(self.dir / f"refine_{rnd}.json", archive)
        self.write_sources(new)
        self.pool.extend(new)
        self.result["legal"] = len(self.pool)
        self.result["rejected"] += len(archive["rejected"])

    def check_identity(self, identity, co, ref):
        require(
            identity["base"] == sha(ref)
            and identity["co"] == sha(co)
            and identity["index"] == self.job["device"]
            and identity["compiled"] == self.b.gap["compiled"]
            and identity["arch"].split(":")[0] == "gfx1100",
            "device or CO drift",
        )
        common = {k: v for k, v in identity.items() if k not in ("co", "base")}
        if self.identity is None:
            self.identity = common
        require(self.identity == common, "device/runtime drift")

    def build(self, key, v=None):
        b = self.b
        f = self.dir / ("candidates" if v else "") / ("baseline" if key == "asm" else key)
        if v:
            source = (f / "kernel.s").read_text()
            require(digest(source.encode()) == v["source_sha256"], "changed candidate")
            ids = [self.ctx.ids[i] for i in v["order"]]
            fixes = {self.ctx.ids[int(i)]: t for i, t in v["fixes"].items()}
        else:
            source = self.ctx.m.p.source if key == "asm" else self.source
            ids = self.original if key == "asm" else self.ctx.ids
            fixes = {}
        path = f / "build"
        if self.audit:
            built = read(path / "build.json")
        else:
            built = harness.build(path, source, b.cand["kernel_symbol"], ids)
        co = path / "kernel.co"
        require(
            built["source"] == digest(source.encode()) == sha(path / "kernel.s")
            and built["co"] == sha(co)
            and not co.stat().st_mode & 0o222
            and built["metadata"] == sha(path / "metadata.txt")
            and [x["id"] for x in built["pcs"]] == ids,
            "build identity drift",
        )
        if key != "asm":
            harness.check_binary(self.attempts["asm"]["build"], built, fixes)
        if not v:
            require(
                built["co"] == (sha(b.co) if key == "asm" else self.row["co_sha256"]),
                "seed rebuild mismatch",
            )
        else:
            match = next(
                (name for name, a in self.attempts.items() if a["build"]["co"] == built["co"]), None
            )
            if match:
                return match
        self.attempts[key] = dict(folder=f, co=co, build=built, ids=ids)
        self.verify(key, "asm")
        return None

    def verify(self, key, reference):
        r = self.attempts[key]
        f = r["folder"]
        parent = self.attempts[reference]["co"] if reference == "l1" else self.b.co
        ev = self.ctx.evaluator(
            self.host, f, self.job["device"], parent if reference == "l1" else None
        )
        name = f / ("verify_" + reference + ".json")
        proof = read(name) if self.audit else ev.verify(r["co"])
        self.check_identity(proof["identity"], r["co"], parent)
        cases = self.b.regression(self.ctx.m.period) + [
            x for x in self.b.slopes(self.ctx.m.period) if x != self.result["problem"]
        ]
        require(
            proof["cases"] == cases
            and proof["co_sha256"] == r["build"]["co"]
            and proof["bitwise_seeds"] == [0, 37],
            "verification identity",
        )
        for x, check in zip(cases, proof["checks"], strict=True):
            v = check["verification"]
            require(
                v["mode"] == "full"
                and v["passed"]
                and v["verified_outputs"] == v["total_outputs"] == x["m"] * x["n"]
                and v["padding_elements"] == x["padding"][2] * x["m"],
                "incomplete output",
            )
        self.record(name, proof)
        r[reference] = ev

    def pairs(self, key, ref, name, offset):
        r = self.attempts[key]
        if ref not in r:
            self.verify(key, ref)
        ev = r[ref]
        cfg = self.cfg
        policy = cfg["policy"].copy()
        if name == "screen":
            policy["confirm_pairs"] = cfg["screen_pairs"]
        seed = policy["seed"] + offset
        n = policy["confirm_pairs"]
        seq = list("01" * (n // 2) + ("0" if n % 2 else ""))
        random.Random(seed).shuffle(seq)
        require(
            sha(r["co"]) == r["build"]["co"]
            and sha(self.attempts[ref]["co"]) == self.attempts[ref]["build"]["co"],
            "CO changed since build",
        )
        self.record(
            r["folder"] / (name + ".policy.json"),
            dict(
                policy=policy,
                seed=seed,
                sequence=seq,
                reference=ref,
                co=r["build"]["co"],
                base=self.attempts[ref]["build"]["co"],
                repeats=cfg["repeats"],
            ),
        )
        series = name == "series"
        file = r["folder"] / (name + ".json")
        rec = read(file) if self.audit else ev.pairs(r["co"], policy, cfg["repeats"], seed, series)
        require(
            rec["policy"] == policy and rec["sequence"] == seq and rec["repeats"] == cfg["repeats"],
            "policy drift",
        )
        self.check_identity(rec["identity"], r["co"], self.attempts[ref]["co"])
        problems = self.b.slopes(self.ctx.m.period) if series else [self.result["problem"]]
        for x, row in zip(problems, rec["rows"], strict=True):
            require(
                row == dict(problem=x, samples=row["samples"], **compare(row["samples"], policy)),
                "comparison drift",
            )
        if series:
            xs = [x["k"] // self.b.bk for x in problems]
            for k in ("baseline_us", "candidate_us"):
                ys = [row[k] for row in rec["rows"]]
                a, b = linear_regression(xs, ys)
                require(
                    rec[k]
                    == dict(
                        slope_per_tile=a,
                        intercept=b,
                        residuals=[y - (a * x + b) for x, y in zip(xs, ys)],
                    ),
                    "slope drift",
                )
        self.record(file, rec)
        return rec if series else rec["rows"][0]

    def trace(self, key, tag):
        r = self.attempts[key]
        pcs = r["build"]["pcs"]
        if self.audit:
            trace = checked_trace(r["folder"] / "att", r["co"], self.b.cand["kernel_symbol"], pcs)
        else:
            trace = r["asm"].capture(r["co"], pcs)["trace"]
        stats = diagnose(self.ctx.m, trace, r["ids"])
        self.record(r["folder"] / "trace.json", dict(co=sha(r["co"]), trace=trace))
        self.record(r["folder"] / "diagnostics.json", stats)
        self.result["traces"][tag] = {k: v for k, v in stats.items() if k != "waves"}

    def run(self):
        require(self.audit or not self.job["gpu"], "use S5_isaOpt.online for live core measurements")
        self.prepare()
        r = self.result
        hist = {}
        timings = r["timings"]
        if self.job["gpu"]:
            self.build("asm")
            self.attempts["l1"] = self.attempts["asm"]
            self.trace("asm", "asm")
            r["traces"]["l1"] = r["traces"]["asm"]
            timings["aa"] = self.pairs("l1", "l1", "aa", 0)
            dynamic = self.cfg.get("scheduler", {})
            for rnd, queue, stop in portfolio.rounds(self.pool, hist, self.cfg, self.refine):
                if stop:
                    r["stop"] = stop
                    break
                self.record(
                    self.dir / f"round_{rnd}.json",
                    dict(history=hist, queue=[v["id"] for v in queue]),
                )
                for v in queue:
                    key = v["id"]
                    trial = dict(
                        id=key,
                        round=rnd,
                        family=v["family"],
                        score=v["score"],
                        interleaved=v["interleaved"],
                    )
                    hist[key] = 0
                    self.log("begin", **trial)
                    duplicate = self.build(key, v)
                    if duplicate:
                        trial["duplicate_of"] = duplicate
                    else:
                        screen = self.pairs(key, "l1", "screen", len(hist))
                        trial.update(ratio=screen["ratio"], co=self.attempts[key]["build"]["co"])
                        hist[key] = screen["ratio"]
                    r["trials"].append(trial)
                    self.log("screen", **trial)
                    if not self.audit:
                        print(key, v["family"], round(hist[key], 5), flush=True)
            r["finalists"] = []
            for rank, key in enumerate(
                portfolio.finalists(self.pool, hist, dynamic.get("top_k", 1))
            ):
                samples = dict(aa=timings["aa"])
                for i, (tag, ref) in enumerate(
                    [("confirm", "l1"), ("asm", "asm"), ("series", "l1"), ("replicate", "l1")]
                ):
                    samples[tag] = self.pairs(key, ref, tag, 20000 + rank * 4 + i)
                r["finalists"].append(
                    dict(
                        id=key,
                        screen=hist[key],
                        timings=samples,
                        status=decision(samples, r["model_us"]),
                    )
                )
            best = portfolio.winner(r["finalists"])
            r["tested"] = key = best["id"]
            r["timings"] = timings = best["timings"]
            r["status"] = best["status"]
            for row in r["finalists"]:
                self.trace(row["id"], "l2" if row["id"] == key else row["id"])
            r["device"] = self.identity
            r["recommended"] = key if r["status"] == "WIN" else "l1"
            print(
                "confirmation",
                r["status"],
                timings["confirm"]["ratio"],
                timings["replicate"]["ratio"],
                flush=True,
            )
        r["pending"] = [v["id"] for v in self.pool if v["id"] not in hist]
        r["coverage"] = {
            k: dict(
                legal=count, screened=sum(t["family"] == k and "ratio" in t for t in r["trials"])
            )
            for k, count in Counter(v["family"] for v in self.pool).items()
        }
        self.record(self.dir / "result.json", r)
        return r
