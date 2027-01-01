"""Admit one frozen candidate, never look for an approximate match."""

import sys
from pathlib import Path

from asm_opt.core import digest, read, require, sha

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "S1_design"))
from contract import launch, load_candidate
from gemm_pipeline import build_pipeline

from S3_asm.gap import analyze, check_identity


class RegressionCases:
    def case(self, m, n, k, pads=(0, 0, 0)):
        return launch(
            {
                "problem": self.cand["problem"],
                "model": self.cand["model"],
                "launch_contract": self.cand["launch_contract"],
            },
            [m, n, k],
            pads,
        )["problem"]

    def regression(self, period):
        # Cover every exit of the unrolled loop, prefill, rollover and multiple TG.
        # Keep a real padded case for every vector width. Each unpadded
        # full-tile test already satisfies the candidate's LD contract.
        multiples = self.cand["launch_contract"]["ld_multiple"]
        padded = tuple((n + step - 1) // step * step for n, step in zip((8, 16, 7), multiples, strict=True))
        return [self.cand["problem"]] + [
            self.case(
                self.pipe["block_mnk"][0] * (1 if i == 1 else 2),
                self.pipe["block_mnk"][1] * (1 if i % 2 else 2),
                i * self.bk,
                padded if i % 2 else (0, 0, 0),
            )
            for i in range(1, period + 3)
        ]

    def slopes(self, period):
        m, n = (self.cand["problem"][k] for k in ["m", "n"])
        native = self.pipe["tiles"]
        require(period > 0 and native >= 2, "invalid K-series geometry")
        # Keep all four samples at the same loop exit. A long ring can
        # leave no positive shorter case, so anchor that series at native.
        delta = max(1, (native - 2) // period) * period
        start = native - delta if native - delta >= 2 else native
        return [self.case(m, n, self.bk * (start + i * delta)) for i in range(4)]


class Baseline(RegressionCases):
    def __init__(self, plan, symbol, report=None):
        self.plan = Path(plan).resolve()
        data = read(self.plan)
        self.cand = c = load_candidate(self.plan, symbol)
        require(symbol in data["validation_order"], "candidate not in validation_order")
        suffix = "" if symbol == data["validation_order"][0] else "." + symbol
        self.pipeline_file = self.plan.with_suffix(suffix + ".pipeline.json")
        self.pipe = p = read(self.pipeline_file)
        require(digest(p) == digest(build_pipeline(data, sha(self.plan), symbol)), "pipeline drift")
        require(
            p["order_role"] == "reference_only" and p["model_timing"]["unit"] == "sclk",
            "timing contract",
        )
        require(
            c["problem"]["layout"] == "rcr"
            and c["problem"]["dtype"] == "fp16"
            and c["launch_contract"]["shape"] == "full_tiles"
            and p["sub_k"] > 0
            and p["block_mnk"][2] % p["sub_k"] == 0,
            "unsupported GEMM mapping",
        )
        self.report = d = (
            Path(report).resolve() if report else ROOT / "S3_asm/report" / sha(self.plan) / symbol
        )
        require(d.name == symbol and d.parent.name == sha(self.plan), "report identity")
        self.source = ROOT / "S3_asm/kernels" / (c["kernel_symbol"] + ".s")
        self.co = d / "verified.co"
        hip = ROOT / "S2_hip" / (c["kernel_symbol"] + ".hip")
        flat = self.source.with_suffix(".flat.s")
        for stage, src in (("hip", hip), ("verify", self.source), ("flat", flat)):
            receipt = read(d / (stage + ".json"))
            check_identity(c, receipt, "hip" if stage == "hip" else "verify")
            require("gfx1100" in receipt.get("device", "")
                    and receipt.get("source_sha256") == sha(src), "unverified " + stage)
            if stage == "flat":
                require(sha(d / "flat.co") == receipt["code_object_sha256"], "flat binary drift")
        files = [d / (name + ".json") for name in ["verify", "bench", "ttrace"]]
        self.gap = analyze(c, *(read(f) for f in files))
        reported = read(d / "gap.json")
        require(
            all(digest(v) == digest(reported[k]) for k, v in self.gap.items()),
            "gap record mismatch",
        )
        require(sha(self.co) == self.gap["code_object_sha256"], "unverified baseline")
        self.identity = {
            str(f): sha(f)
            for f in [
                self.plan,
                self.pipeline_file,
                self.source,
                self.co,
                hip, flat, d / "flat.json", d / "flat.co",
                d / "hip.json",
                d / "gap.json",
                d / "impl.md",
                *files,
            ]
        }
        self.symbol = symbol
        self.bk = p["block_mnk"][2]
        self.slots = p["lds_slots"]
