"""Exercise paired continuation diversity without a model or a GPU."""
from copy import deepcopy

import pytest

from asm_opt.micro.lineages import exploration_peer
from asm_opt.actions import continuation


def branch(label, parent, order, times, advance=False):
    samples = [dict(seed=i, offset=i+3, p50=t) for i, t in enumerate(times)]
    return dict(id=label, parent=parent, family=f"{label}@edit", order=order,
                confirmed=True, confirm=samples, cycles=sum(times)/len(times),
                ratios=[150/t for t in times], gain=.2, increment=.1, round=3,
                advance=advance)


@pytest.mark.parametrize("size", [5, 17])
def test_handoff_branching(size, monkeypatch):
    order = list(range(size))
    leader = branch("owner", "root", order, [100]*4, True)
    near = branch("near", "root", [1, 0, *order[2:]], [100, 101, 100, 101])
    other = branch("new", "source", order[::-1], [106]*4)
    prior = dict(leader, id="root", family="any@edit", parent="initial", round=2, cycles=120)
    monkeypatch.setattr(continuation, "extend", lambda *a, **kw: iter(["proposal"]))
    for rivals in ([near, other], [other, near]):
        assert exploration_peer(leader, rivals) is near
        assert exploration_peer(leader, rivals, handoff=True) is other
        history = [prior, leader, *rivals]
        original = deepcopy(history)
        stream = continuation.proposals(None, history, dict(rejected=[]), 1)
        assert [p for _,_,p in stream] == ["owner", "new", "root"]
        assert history == original
    # Preserve the closer branch if the paired observations resolve it.
    resolved = branch("decisive", "root", near["order"], [101]*4)
    assert exploration_peer(leader, [resolved, other], handoff=True) is resolved
    mismatched = [dict(s, seed=7) for s in other["confirm"]]
    for invalid in [dict(parent="root"), dict(round=4), dict(confirmed=False),
                    dict(gain=0), dict(increment=-.1), dict(confirm=mismatched),
                    dict(confirm=[]), dict(order=order[1:]), dict(order=order),
                    dict(_feedback={})]:
        assert exploration_peer(leader, [near, dict(other, **invalid)], handoff=True) is near
