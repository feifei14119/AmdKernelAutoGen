import pytest
from asm_opt.micro import composite


def test_closed_registry_and_valid_adapters():
    assert len(composite.BY_NAME) == len(composite.EDITS)
    for rule in composite.EDITS:
        assert all(callable(getattr(rule.adapter, n)) for n in ("variants", "assemble", "proposals"))
        source = "nested+example+other@0123"
        restore = composite.restore(None, rule.name + "+key+" + source + "@abcd")
        assert restore.func is rule.adapter.variants
        assert restore.keywords["source"] == source
    for family in ("arbitrary.module+a+b", "requeue+", "repaint+key+"):
        with pytest.raises(ValueError):
            composite.restore(None, family)


def test_registered_streams_respect_history_and_freeze():
    assert not list(composite.streams(None, {}, [], {}))
    enabled = dict.fromkeys(composite.OPTIONS, True)
    for hist in ([], [{}]):
        names = [name for name, _ in composite.streams(None, enabled, hist, {})]
        assert names == [e.name + "+" for e in composite.EDITS if hist or not e.needs_history]
