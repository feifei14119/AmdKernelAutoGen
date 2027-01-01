from types import SimpleNamespace as NS

import pytest

from asm_opt_plugin import witness


def test_project_layers_with_repeated_paths(monkeypatch):
    monkeypatch.setattr(witness.terminal, "domain", lambda *_: ([], {9, 10}, []))
    origin = [dict(positions=[3, 4, 5, 6] * 2)]
    mapped = NS(p=NS(code=range(10)), steady=range(3, 7), loops=origin)
    parent = NS(code=range(12))
    layers = ([4], [7])
    paths = [dict(positions=list(range(3, 9)) * 2)]
    allowed = {3, 4, 8}
    assert witness.window(mapped, parent, allowed, paths, layers=layers) == allowed | {9, 10}
    with pytest.raises(ValueError, match="missing guard projection"):
        witness.window(mapped, parent, allowed, paths)
    with pytest.raises(ValueError, match="loop drift"):
        witness.window(mapped, parent, allowed, origin, layers=layers)
    with pytest.raises(ValueError, match="guard sites"):
        witness.window(mapped, parent, allowed, paths, layers=([4], [8]))
