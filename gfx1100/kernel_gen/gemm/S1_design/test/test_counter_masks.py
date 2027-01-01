from scheduler.model import Node
from scheduler.counter_masks import uniform, suffix_table


def test_periodic_suffixes_before_origin():
    amount = suffix_table([1, 2, 4])
    assert amount(-3, 0) == amount(0, 3) == 7
    assert amount(-5, 2) == 16
    assert amount(-1, 0) == 4


def sample(packs):
    def read(tag, count, ready):
        return Node(
            (tag, 0, 0), "global_load", count, {}, count, ready, 0, {"发射": count}
        )

    a = read("first", 1, 1)
    b = read("future", 2, 6)
    w = Node(("wait", 0, 0), "wait_vmem", 0, {a.key: False}, 1, 1, 0, {"发射": 1})
    steps = [
        dict(
            id=x.key,
            op=x.op,
            access=dict(scope="tg", width_B=16, payload_B=count * 32 * 16),
        )
        for x, count in [(a, 4), (b, packs)]
    ]
    steps.append(dict(id=w.key, op=w.op))
    ir = dict(tiles_per_round=1, waves_per_tg=4, phases=dict(coreloop=steps))
    plan = dict(starts=[0, 1, 4], period=10, services=[{}, {}, {}])
    return ir, [a, b, w], plan


def test_masked_last_pack_cannot_stand_in_for_a_guaranteed_younger_request():
    ir, group, plan = sample(5)
    issue = uniform(ir, group, 1, plan)
    assert issue["conflicts"] == 1
    assert issue["example"] == dict(wait=["wait", 0, 0], minimum=2, maximum=1)
    group[1].ready = 2
    assert uniform(ir, group, 1, plan) == dict(partial=1, conflicts=0)
    ir, group, plan = sample(8)
    assert uniform(ir, group, 1, plan) == dict(partial=0, conflicts=0)


def test_covered_wait_needs_no_common_immediate_but_drain_is_explicit():
    ir, g, p = sample(5)
    from dataclasses import replace

    w = replace(g[2], key=("earlier", 0, 0))
    g.append(w)
    p["starts"] = [0, 2, 5, 1]
    p["services"].append({})
    assert not uniform(ir, g, 1, p)["conflicts"]
    ir["phases"]["coreloop"][-1]["max_outstanding"] = 0
    assert uniform(ir, g, 1, p)["conflicts"] == 1
