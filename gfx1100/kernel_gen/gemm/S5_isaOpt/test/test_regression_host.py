"""Exercise device-reference lifetimes with CPU-only stand-ins."""
from contextlib import ExitStack
from types import SimpleNamespace

import pytest

from asm_opt.core import read
from S5_isaOpt import online


def space(key):
    return SimpleNamespace(base={"id": key}, mapped=key)


def test_alternating_references_are_exclusive(tmp_path, monkeypatch):
    log = []
    active = set()

    def new(stack, root, mapped, co, device):
        assert not active and co == root / (mapped + ".co")
        log.append(mapped)
        active.add(mapped)
        stack.callback(active.remove, mapped)
        return SimpleNamespace(receipt=dict(device=device, key=mapped))

    monkeypatch.setattr(online, "Regression", new)
    with ExitStack() as workers:
        ref = online._RegressionHost(workers, tmp_path, tmp_path, 7)
        a, b = space("first"), space("second")
        first = ref.acquire("a", a)
        assert ref.acquire("a", a) is first
        ref.acquire("b", b)
        assert ref.acquire("a", a) is not first
        assert active == {"first"} and log == ["first", "second", "first"]
    assert not active
    # Resume on a changed device must fail even with a warm CPU cache.
    with ExitStack() as workers:
        ref = online._RegressionHost(workers, tmp_path, tmp_path, 9)
        with pytest.raises(ValueError, match="changed device or reference"):
            ref.acquire("a", a)
        assert not active
    assert read(tmp_path / "a.regression.json") == dict(device=7, key="first")


def test_failed_construction_drops_partial_and_stale_contexts(tmp_path, monkeypatch):
    live = []

    def new(stack, root, mapped, co, device):
        assert not live
        live.append(mapped)
        stack.callback(live.remove, mapped)
        if mapped == "bad":
            raise RuntimeError("invalid reference")
        return SimpleNamespace(receipt=dict(mapped=mapped))

    monkeypatch.setattr(online, "Regression", new)
    with ExitStack() as workers:
        ref = online._RegressionHost(workers, tmp_path, tmp_path, 0)
        prior = ref.acquire("x", space("good"))
        with pytest.raises(RuntimeError, match="invalid reference"):
            ref.acquire("y", space("bad"))
        assert not live and not (tmp_path / "y.regression.json").exists()
        assert ref.acquire("x", space("good")) is not prior
    assert not live
