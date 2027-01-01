"""Bind a validated GEMM workload to the common Flat ISA search engine."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from S3_asm.generate import admit
from S3_asm.lower import flat_program
from S3_asm.static_search import StaticPaths, readback
from asm_opt.contract import ScheduleContract
from asm_opt.core import require, digest, read
from asm_opt.frontend import parse
from asm_opt.micro.online_space import OnlineSpace
from asm_opt_plugin.mapping import mapping_for
from asm_opt_plugin.semantics import check
from .static_search import portfolio
from .timing import timing_for
from . import measure_core as mc


class Space(OnlineSpace):
    objective = "steady"
    from asm_opt_plugin import transforms
    readback = staticmethod(readback)

    @property
    def periods(self):
        return self.tiles

    @property
    def timed_prefix(self):
        # SemanticMapping.walk executes tiles-1 steps before the exit path.
        return self.tiles - 1

    @property
    def has_steady(self):
        return hasattr(self.mapped, "steady")

    @property
    def has_exits(self):
        return "exits" in self.mapped.doc.get("attributes", {})

    def prove_semantics(self, order, *, refill):
        if refill:
            return self.mapped.check(order, refill_paths=self.loops)
        return check(self.mapped, order)

    def portfolio(self, seed, limits):
        return portfolio(
            self.program, self.graph, self.allowed, seed, self.model, "DRAM",
            self.scopes, self.loops, limits, self.mapped.base, self.groups,
            self.cfg["wait_level"],
        )

    def __init__(self, plan, data, folder, symbol, model, cfg):
        from S3_asm.legacy_receipt import selected
        b = selected(admit(plan, data, symbol), folder)
        c = b.cand
        p = c["problem"]
        self.name = name = c["kernel_symbol"]
        self.m, self.n = p["m"], p["n"]
        self.tiles=b.pipe["tiles"]
        require(data["objective"] == self.objective and p["k"] == self.tiles*b.bk,"core work mismatch")
        src = folder / "asm/kernels" / name
        original = parse(src.with_suffix(".s").read_text())
        self.mapped = mapping_for(original, b, read(src.with_suffix(".semantic.json")))
        self.timing = timing_for(self.mapped)
        f = flat_program(
            original, src.with_suffix(".flat.s").read_text()
        )
        ctx = StaticPaths(self.mapped, list(range(len(f.code))))
        self.bind(f, ScheduleContract.from_context(f, ctx), model, cfg, symbol,
                  waves=b.pipe["waves_per_tg"])
        self.k = p["k"]
        self.rotation = mc.rotation(self.m, self.n, data["profile"], self.k)
        self.design = c["model"]["coreloop"]["rate_Tops"]
        self.clock = data["profile"]["clock_MHz"]
        # Portable proposals supply orders only. Recreate and certify all ISA from
        # the validated Flat baseline. Never load an imported CO or trust a score.
        if (folder / "predictions.json").exists() and cfg.get("include_offline", True):
            rows = read(folder / "predictions.json")["rows"]
            for entry in rows:
                if entry["stage"] != "isa_opt":
                    continue
                order = entry["order"]
                family = entry["family"]
                require(
                    family != "asm" and sorted(order) == self.ids, "invalid proposal"
                )
                if entry["proof"].get("clauses") and order != self.ids:
                    family = family + "@" + digest(order)[:16]
                    self.restore_control(family, order)
                child, _ = self.prove(dict(family=family, order=order))
                require(
                    digest(child.source.encode()) == entry["source_sha256"],
                    "proposal replay drift",
                )
                self.imported.append((family, order))

    def build(self, folder, row, original=None):
        from asm_opt_plugin.core_worker import clock_abi
        clock_abi(self.mapped.base)
        start = monotonic()
        child, proof = self.prove(row)
        waves = mc.clock_waves(child.source)
        require(waves == self.mapped.base.pipe["waves_per_tg"], "clock metadata drift")
        clock=self.mapped.doc["attributes"]["clock"]
        # All certified insertions/deletions are confined to the core region.
        window=(clock["start"],clock["stop"]+len(child.code)-len(self.ids))
        with TemporaryDirectory(dir=folder) as d:
            built = self._assemble(Path(d), row, child, proof, original)
            stamp = mc.build(
                folder,
                child.source,
                row["id"],
                self.m,
                self.n,
                self.name,
                Path(d) / "build", window=window,
            )
            if "prune_wait" in proof:
                from .prune_wait import check_clocks
                check_clocks(self, Path(d), folder, row, child, proof, stamp)
        require(stamp["plain_sha256"] == built["co"], "CO rebuilt differently")
        row.update(
            stamp,
            source_sha256=built["source"],
            proof=proof,
            kernel=self.name,
            m=self.m,
            n=self.n,
            k=self.k,
            waves=waves,
            rotation=self.rotation,
            design=self.design,
            clock=self.clock,
            build_seconds=monotonic() - start,
        )
        return built
