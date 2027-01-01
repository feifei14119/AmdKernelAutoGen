import pytest

from . import mode_state as probe
from .common import LLVM


@pytest.mark.parametrize("fault", [*probe.FAULTS, *probe.STORE])
def test_contrast(tmp_path, fault):
    a, b = (probe.body(m, fault) for m in (0, 2))
    assert a[0] != b[0] and a[1:] == b[1:]
    # The error wave does not exit before the others reach the barrier.
    assert not any("branch" in op for op in a)
    assert a.index("s_barrier") < a.index("s_endpgm")
    if (LLVM/"clang").exists():
        probe.build(tmp_path/fault, fault)


def test_machine_code_drift(tmp_path, monkeypatch):
    if not (LLVM/"clang").exists():
        pytest.skip("requires ROCm compiler")
    original = probe.body

    def drift(mode, fault):
        body = original(mode, fault)
        if mode:
            body.insert(-1, "s_nop 0")
        return body

    monkeypatch.setattr(probe, "body", drift)
    with pytest.raises(ValueError, match="entry-only"):
        probe.build(tmp_path/"drift", "clean")
