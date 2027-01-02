"""Broker-only environment. Call isolate before loading work or forking children."""
import json
import os
import re

_PRIVATE = {}
_SENSITIVE = re.compile(r"(?:KEY|PASSWORD|SECRET|TOKEN|AUTH|AGY_LLM_|AMD_LLM_|GIT_CONFIG_)")
_PATTERN = re.compile(r"(?i)(?:bearer\s+\S{8,}|\bsk-[\w-]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY|(?:password|api[_-]?key|access_token)\s*[:=]\s*['\"]?[\w.-]{6,})")


def isolate():
    for name in list(os.environ):
        if _SENSITIVE.search(name):
            _PRIVATE[name] = os.environ.pop(name)


def get(name, default=None):
    return _PRIVATE.get(name, os.environ.get(name, default))


def guard(value):
    def strings(item):
        if isinstance(item, str):
            yield item
        elif isinstance(item, dict):
            for k, v in item.items():
                yield from strings(k)
                yield from strings(v)
        elif isinstance(item, (list, tuple)):
            for v in item:
                yield from strings(v)
    values = [env[n] for env in (_PRIVATE, os.environ) for n in env
              if _SENSITIVE.search(n) and not n.startswith("GIT_CONFIG_")
              and not n.endswith(("_MODELS", "_URL", "_WIRE_PROTOCOL"))]
    try:
        headers = json.loads(get("AGY_LLM_GATEWAY_HEADERS", "{}"))
        values.extend(headers.values())
    except (ValueError, AttributeError):
        pass
    for text in strings(value):
        if _PATTERN.search(text) or any(isinstance(s,str) and len(s) >= 6 and s in text for s in values):
            raise ValueError("sensitive content rejected")
    return value
