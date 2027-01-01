import ast
from pathlib import Path

def check(root):
    for path in root.rglob("*.py"):
        if {"test", "tests"}.intersection(path.relative_to(root).parts):
            continue
        tree = ast.parse(path.read_bytes(), filename=str(path))
        loaders = {"__import__", "import_module"}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in {"importlib", "builtins"}:
                loaders.update(a.asname or a.name for a in node.names if a.name in loaders)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if {"op", "kernel_gen", "mlop"}.intersection(node.value.split("/")[:-1]):
                    raise SystemExit(f"{path}:{node.lineno}: operator path")
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", getattr(node.func, "attr", ""))
                if name not in loaders:
                    continue
                arg = node.args[0] if node.args else next(
                    (kw.value for kw in node.keywords if kw.arg == "name"), None)
                # A closed absolute package prefix fixes the dependency root.
                while isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add):
                    arg = arg.left
                    if isinstance(arg, ast.Constant) and not str(arg.value).endswith("."):
                        raise SystemExit(f"{path}:{node.lineno}: partial package name")
                if not isinstance(arg, ast.Constant) or not isinstance(arg.value, str):
                    raise SystemExit(f"{path}:{node.lineno}: unresolved dynamic import")
                modules = [arg.value.lstrip(".")]
            elif isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
                if node.module in ("gfx1100", None):
                    modules.extend(alias.name for alias in node.names)
            else:
                continue
            for name in modules:
                if name.removeprefix("gfx1100.").split(".")[0] in {
                    "ttrace_patch", "op", "kernel_gen", "mlop", "gemm", "asm_opt_plugin", "isa_opt", "peekperf_regression",
                    "S0_algorithm", "S1_design", "S2_hip", "S3_asm",
                    "S4_preSchedule", "S5_isaOpt", "S6_bench", "S7_report"
                }:
                    raise SystemExit(f"{path}:{node.lineno}: operator dependency {name}")

if __name__ == "__main__":
    for root in ("hw_prob", "gpu_sim", "asm_opt", "ttrace_tools"):
        check(Path(root))
