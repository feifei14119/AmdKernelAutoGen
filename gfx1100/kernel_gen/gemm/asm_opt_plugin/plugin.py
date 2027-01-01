import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asm_opt.core import require, read

from asm_opt_plugin.baseline import Baseline
from asm_opt_plugin.mapping import mapping_for


class Plugin:
    name = "gemm"
    api_version = 1
    resources = (
        "baseline.py",
        "mapping.py",
        "fragments.py",
        "../S3_asm/legacy.py",
        "../S3_asm/annotations.py",
        "semantics.py",
        "strategies.py",
        "evaluator.py",
        "diagnostics.py",
        "host.cpp",
        "../common/preshuffle.inc",
    )

    def identify(self, program, context):
        require(
            context.get("plan") and context.get("candidate"),
            "explicit GEMM plan and ID required",
        )
        self.base = Baseline(
            context["plan"], context["candidate"], context.get("baseline")
        )
        require(program.source.encode() == self.base.source.read_bytes(), "wrong seed")
        from asm_opt_plugin.semantics import check

        sidecar = self.base.source.with_suffix(".semantic.json")
        require(sidecar.is_file(), "missing semantic contract")
        self.m = mapping_for(program, self.base, read(sidecar))
        self.paths = check(self.m, list(range(len(program.code))))

    def groups(self, program):
        return self.m.groups

    def constraints(self, program):
        return self.m.extra

    def mapping(self, program):
        return self.m.meta

    def diagnostics(self, trace, mapping):
        from asm_opt_plugin.diagnostics import diagnose

        return diagnose(self.m, trace)

    def make_evaluator(self, manifest, path, device):
        from asm_opt_plugin.evaluator import Evaluator, build_host

        return Evaluator(self.m, build_host(path), path, device)
