"""Read committed changes without importing candidate code or trusting diff drivers."""
import ast
from pathlib import PurePosixPath
import re

from .snapshot import _git, _commit


def _changes(root, base, head):
    raw = _git(root, "diff-tree", "-r", "--raw", "--no-abbrev", "--no-renames",
               "--no-commit-id", "-z", base, head)
    items = iter(raw.rstrip(b"\0").split(b"\0")) if raw else iter(())
    for header in items:
        oldmode, mode, old, new, status = header.decode().split()
        yield next(items).decode(), oldmode.lstrip(":"), mode, old, new, status


def _threshold(policy, row):
    return any(policy.THRESHOLD.search(name) for name in re.findall(r"\w+", row))


def _lines(root, old, new, status, text, policy, report):
    if status == "A":
        return set(range(1, len(text.splitlines()) + 1))
    delta = _git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-U0", old, new)
    if any(_threshold(policy, row[1:]) for row in delta.decode().splitlines()
           if row.startswith("-") and not row.startswith("---")):
        report(0, "block", "acceptance-threshold", "removed acceptance or timing rule")
    result = set()
    for start, count in re.findall(rb"^@@ -[0-9,]+ \+(\d+)(?:,(\d+))? @@", delta, re.M):
        number = int(start)
        result.update(range(number, number + max(1, int(count or 1))))
    return result


def _string(node, names):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div)):
        a, b = _string(node.left, names), _string(node.right, names)
        if a is not None and b is not None and len(a) + len(b) < 4096:
            return a + ("/" if isinstance(node.op, ast.Div) else "") + b
    return None


def _python(text, changed, layer, policy, report):
    tree = ast.parse(text)
    names = {}
    loaders = {"__import__", "import_module", "spec_from_file_location", "run_module"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            loaders.update(a.asname or a.name for a in node.names if a.name in loaders)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names[target.id] = _string(node.value, names)
                    if ast.unparse(node.value).split(".")[-1] in loaders:
                        loaders.add(target.id)
    input_nodes = set()
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        name = getattr(call.func, "attr", getattr(call.func, "id", ""))
        if name in {"open", "read", "load", "read_text", "read_bytes", "Path", "glob", "rglob"}:
            input_nodes.update(ast.walk(call))
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if not line:
            continue
        modules = []
        if isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module] if node.module else []
            if node.module in (None, "gfx1100"):
                modules.extend(a.name for a in node.names)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            first = node.args[0] if node.args else next(
                (k.value for k in node.keywords if k.arg == "name"), None)
            if name in loaders:
                target = _string(first, names)
                if target is None:
                    report(line, "block", "dynamic-import", "cannot establish module origin")
                else:
                    modules = [target]
            if name in {"eval", "exec", "compile", "getattr", "run_path", "load_module"} and line in changed:
                report(line, "review", "indirection", name)
        # Dependencies are checked across each touched module. A changed constant
        # can alter an otherwise untouched import or path expression.
        literal = _string(node, names)
        for target in modules + ([literal] if literal else []):
            # A field named "model" or "holdout" can describe a generic hardware
            # probe. Distinguish its label from a path or imported dependency.
            source = bool(modules) or node in input_nodes or "/" in target or "." in target
            if layer == "public" and policy.forbidden(target) and source:
                report(line, "block", "operator-dependency", "operator input in public layer")
            if policy.HISTORY.search(target) and (source or line in changed):
                report(line, "block" if source else "review", "restricted-input",
                       "historical or private data reference")
        if isinstance(node, (ast.If, ast.IfExp, ast.While, ast.Assert, ast.Match)):
            expr = node.subject if isinstance(node, ast.Match) else node.test
            if any(i in changed for i in range(line, expr.end_lineno + 1)):
                condition = ast.unparse(expr)
                if policy.SENSITIVE.search(condition) or any(
                        isinstance(x, ast.Constant) and type(x.value) in (int, float, str)
                        for x in ast.walk(expr)):
                    report(line, "review", "sensitive-branch", condition[:240])
        if isinstance(node, ast.Compare) and line in changed and policy.SENSITIVE.search(ast.unparse(node)):
            report(line, "review", "feature-comparison", ast.unparse(node)[:240])
        if line in changed and isinstance(node, ast.Constant):
            value = node.value
            if type(value) in (int, float) and value not in (0, 1):
                report(line, "review", "constant", "justify numeric constant and test adjacent values")
            if isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{16,128}", value):
                report(line, "block", "fingerprint", "fixed program identity")


def scan(root, base, head, policy) -> list[dict]:
    """Review both sides of renames, including deleted tests and policy files."""
    findings = {}
    base, head = _commit(root, base), _commit(root, head)
    for path, oldmode, mode, old, new, status in _changes(root, base, head):
        def report(line, severity, rule, detail):
            findings[path, line, rule] = dict(path=path, line=line, severity=severity, rule=rule, detail=detail)

        layer = policy.classify(path)
        if layer in ("protected", "test"):
            severity = "review" if layer == "test" and status == "A" else "block"
            report(0, severity, "acceptance-change", "independent acceptance surface changed")
            continue
        if status == "D":
            if layer in {"public", "search"} and oldmode in {"100644", "100755"}:
                size = int(_git(root, "cat-file", "-s", old))
                if size > 2 ** 21 or _threshold(policy, _git(root, "cat-file", "blob", old).decode(errors="replace")):
                    report(0, "block", "acceptance-threshold", "removed acceptance or timing source")
            report(0, "review", "deletion", "verify removed behavior and coverage")
            continue
        if mode not in {"100644", "100755"} or oldmode not in {"000000", mode}:
            report(0, "block", "source-mode", "new link, submodule or file mode")
            continue
        if layer not in ("public", "search"):
            report(0, "review", "outside-boundary", "review indirect inputs and dependencies")
            continue
        if int(_git(root, "cat-file", "-s", new)) > 2 ** 21:
            report(0, "block", "opaque-input", "artifact exceeds source inspection limit")
            continue
        try:
            text = _git(root, "cat-file", "blob", new).decode()
            if "\0" in text:
                raise ValueError("binary")
            changed = _lines(root, old, new, status, text, policy, report)
            python = PurePosixPath(path).suffix in (".py", ".pyi")
            if python:
                _python(text, changed, layer, policy, report)
            for number, row in enumerate(text.splitlines(), 1):
                if number not in changed or not row.strip() or row.lstrip().startswith("# "):
                    continue
                if _threshold(policy, row):
                    report(number, "block", "acceptance-threshold", "changed acceptance or timing rule")
                if not python:
                    if policy.HISTORY.search(row):
                        report(number, "block", "restricted-input", "historical or private data reference")
                    if layer == "public" and any(policy.forbidden(t) for t in re.findall(r"[\w./]+", row)):
                        report(number, "block", "operator-dependency", "operator reference in public layer")
                    if policy.SENSITIVE.search(row) or re.search(r"\d", row):
                        report(number, "review", "sensitive-source", "inspect fixed data or special case")
        except (SyntaxError, UnicodeError, ValueError, RecursionError):
            report(0, "block", "opaque-input", "unparseable or binary source")
    return [findings[k] for k in sorted(findings)]
