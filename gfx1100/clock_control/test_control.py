from unittest.mock import Mock
import pytest
from . import standard
from .__main__ import supervise


def test_refusal():
    ctx = Mock()
    ctx.sensor.return_value = 1800
    for state, target in [(1, 1800), (0, 1900)]:
        ctx.state.return_value = state
        with pytest.raises(RuntimeError), standard(ctx, target):
            pytest.fail()
        ctx.state.assert_called_once_with()
        ctx.reset_mock()


@pytest.mark.parametrize("failure", ["exception", "timeout", "lost", "normal"])
def test_cleanup(failure):
    ctx = Mock()
    ctx.sensor.return_value = 1800
    calls = []
    def state(x=None):
        if x is not None:
            calls.append(x)
        return calls[-1] if calls else 0
    ctx.state.side_effect = state
    def run():
        with standard(ctx, 1800):
            if failure == "exception":
                raise RuntimeError("child")
            if failure == "timeout":
                supervise(ctx, None, ["sleep", "5"], 0)
            if failure == "lost":
                ctx.healthy.side_effect = RuntimeError("reset")
    if failure == "normal":
        run()
    else:
        with pytest.raises(RuntimeError):
            run()
    assert calls == [1, 0]


def test_term_unwinds():
    import signal
    from . import interruptible
    old = signal.getsignal(signal.SIGTERM)
    with pytest.raises(KeyboardInterrupt), interruptible():
        signal.raise_signal(signal.SIGTERM)
    assert signal.getsignal(signal.SIGTERM) == old
