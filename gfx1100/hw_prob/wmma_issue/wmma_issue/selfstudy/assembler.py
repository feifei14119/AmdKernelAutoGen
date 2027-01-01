"""Distinguish per-instruction rejection from a failed LLVM invocation."""
import re


def rejected_lines(result, count):
    bad = set()
    fatal = result.returncode < 0
    for line in result.stderr.splitlines():
        match = re.match(r"<stdin>:(\d+):\d+: error:", line)
        if match:
            index = int(match.group(1)) - 1
            if not 0 <= index < count:
                fatal = True
            else:
                bad.add(index)
        elif re.search(r"error|fatal|LLVM ERROR|not a recognized|unknown target", line, re.I):
            fatal = True
    if fatal or (result.returncode and not bad):
        raise RuntimeError("llvm-mc failed (exit {}):\n{}".format(result.returncode, result.stderr[-4000:]))
    return bad
