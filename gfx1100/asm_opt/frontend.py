"""Offline expansion for a checked subset of LLVM AMDGPU assembly."""

import ast
import operator
import re
from dataclasses import dataclass, replace
from functools import lru_cache

from .core import require
from .isa import GFX1100

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: lambda a, b: (abs(a) // abs(b)) * (-1 if a * b < 0 else 1),
    ast.Mod: operator.mod,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
    ast.Lt: operator.lt,
    ast.Gt: operator.gt,
    ast.Eq: operator.eq,
    ast.LtE: operator.le,
    ast.GtE: operator.ge,
    ast.NotEq: operator.ne,
}


def integer(expr):
    def walk(n):
        if isinstance(n, ast.Constant) and type(n.value) is int:
            return n.value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -walk(n.operand)
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            return OPS[type(n.ops[0])](walk(n.left), walk(n.comparators[0]))
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            a, b = walk(n.left), walk(n.right)
            if isinstance(n.op, (ast.LShift, ast.RShift)):
                require(0 <= b < 64, "invalid shift")
            return OPS[type(n.op)](a, b)
        raise ValueError("unsupported expression: " + expr)

    return walk(ast.parse(expr.strip(), mode="eval").body)


def body(rows, i, ends):
    depth = 0
    start = i
    while i < len(rows):
        op = rows[i][1].split()[0]
        if depth == 0 and op in ends:
            return rows[start:i], i + 1, op
        depth += int(op in (".irp", ".rept", ".macro", ".if"))
        depth -= int(op in (".endr", ".endm", ".endif"))
        i += 1
    raise ValueError("unterminated " + str(ends))


def expand(source):
    macros, symbols = {}, {}
    serial = 0
    rows = []
    for n, raw in enumerate(source.splitlines(), 1):
        text = raw.split("//")[0].strip()
        if text.startswith(";"):
            continue
        if text:
            rows.append((n, text))

    def process(lines, env, stack):
        nonlocal serial
        require(len(stack) < 48, "expansion depth")
        i = 0
        while i < len(lines):
            n, text = lines[i]
            i += 1
            if "\\" in text:
                text = re.sub(r"\\(\w+|@)", lambda m: env.get(m[1], m[0]), text)
            op, _, arg = text.replace("\t", " ").partition(" ")
            if op in macros or op in (".irp", ".rept", ".set"):
                args = [a.strip() for a in arg.split(",")] if arg else []
            if op == ".macro":
                block, i, _ = body(lines, i, {".endm"})
                name, *params = re.split(r"[,\s]+", arg.strip())
                macros[name] = (params, block)
            elif op in macros:
                params, block = macros[op]
                serial += 1
                local = dict(zip(params, args, strict=True))
                local["@"] = str(serial)
                yield from process(block, local, stack + (f"{op}@{n}#{serial}",))
            elif op in (".irp", ".rept"):
                block, i, _ = body(lines, i, {".endr"})
                values = args[1:] if op == ".irp" else range(integer(arg))
                require(len(values) <= 65536, "excessive repetition")
                for j, val in enumerate(values):
                    local = env | {args[0]: str(val)} if op == ".irp" else env
                    yield from process(block, local, stack + (f"{op}@{n}#{j}",))
            else:
                if symbols:
                    text = re.sub(
                        r"(?<![\w.])[A-Za-z_.]\w*", lambda m: str(symbols.get(m[0], m[0])), text
                    )
                if op == ".set":
                    symbols[args[0]] = integer(text.split(",", 1)[1])
                elif op == ".if":
                    block, i, end = body(lines, i, {".else", ".endif"})
                    other = []
                    if end == ".else":
                        other, i, _ = body(lines, i, {".endif"})
                    yield from process(block if integer(text[3:]) else other, env, stack)
                else:
                    yield n, text, stack

    return process(rows, {}, ())


@dataclass
class Program:
    source: str
    lines: list
    code: list
    labels: dict
    boundaries: set

    def render(self, order, fixes=None, *, flat=False):
        fixes = fixes or {}
        if not flat and order == list(range(len(self.code))) and not fixes:
            return self.source
        return (
            "\n".join(
                x if isinstance(x, str) else "    " + fixes.get(order[x], self.code[order[x]].text)
                for x in self.lines
            )
            + "\n"
        )


@lru_cache(maxsize=8192)
def _located(index, text, line, stack, mode):
    # Immutable instruction only. Do not cache expansions, labels, requests
    # or successful validations. Macro provenance and mode are part of the key.
    return replace(GFX1100._template(text), id=index, line=line, stack=stack, dep_mode=mode)


def _expand_program(source, target=None):
    target = target or GFX1100()
    code, lines, labels, boundaries = [], [], {}, {0}
    metadata = False
    for line, text, stack in expand(source):
        if text == ".amdgpu_metadata":
            metadata = True
        if metadata:
            lines.append(text)
            metadata = text != ".end_amdgpu_metadata"
            continue
        idx = len(code)
        if text.endswith(":"):
            require(text[:-1] not in labels, "duplicate label")
            labels[text[:-1]] = idx
            boundaries.add(idx)
            lines.append(text)
        elif text.startswith("."):
            require(
                not text.startswith((".include", ".incbin", ".irp", ".if", ".rept", ".macro")), text
            )
            boundaries.add(idx)
            lines.append(text)
        else:
            require(";" not in text and "\\" not in text, "unsupported syntax: " + text)
            if type(target) is GFX1100:
                mode = 2 if (code[0].op if code else text).startswith("s_setreg") else None
                code.append(_located(idx, text, line, stack, mode))
            else:
                code.append(target.decode(idx, text, line, stack))
            lines.append(idx)
    require(code and not metadata, "missing instructions or unterminated metadata")
    # YAML indentation and metadata must survive without whitespace normalization.
    if ".amdgpu_metadata" in source:
        start = lines.index(".amdgpu_metadata")
        end = lines.index(".end_amdgpu_metadata")
        lines[start : end + 1] = [
            source[
                source.index(".amdgpu_metadata") : source.index(".end_amdgpu_metadata")
                + len(".end_amdgpu_metadata")
            ]
        ]
    # A later pass must not split an existing clause, including at the
    # first or last member. Refuse unsupported forms rather than guessing.
    for x in code:
        if x.op == "s_clause":
            from gpu_sim.isa import check_clauses, decode

            i = x.id
            end = i + 1 + decode(x.text).width
            check_clauses([decode(y.text) for y in code[i:end]], {b-i for b in boundaries})
            for j in range(i+1, end):
                code[j] = replace(code[j], fixed=True)
            boundaries.update((i, end))
    return Program(source, lines, code, labels, boundaries)


def parse(source, target=None, *, _linked=None):
    p = _expand_program(source, target)
    if any(x.op.startswith("s_setreg") for x in p.code):
        from .depctr import validate
        if target is not None and type(target) is not GFX1100:
            p.code = [replace(x, dep_mode=2) for x in p.code]
        validate(p, _linked=_linked)
    return p
