from collections import Counter, defaultdict

from . import issue_pairs, mixed


def test_fixed_work_and_consumers():
    groups = defaultdict(list)
    for name, split, seq in issue_pairs.panel():
        groups[name.rsplit("/", 1)[0]].append((split, seq))
        # Only a read released by its own counter may feed an accumulator.
        outstanding = {"vmcnt": [], "lgkmcnt": []}
        for op in seq:
            if op.startswith(("ds_load", "global_load")):
                dst = int(op.split("[")[1].split(":")[0])
                outstanding["vmcnt" if op.startswith("global") else "lgkmcnt"].append(dst)
            elif op.startswith("s_waitcnt "):
                counter, depth = op.split()[1][:-1].split("(")
                requests = outstanding[counter]
                assert 0 <= int(depth) <= len(requests)
                del requests[:len(requests)-int(depth)]
            elif op.startswith("v_add"):
                reg = int(op.split()[-1][1:])
                assert all(reg not in q for q in outstanding.values())
        assert not any(outstanding.values())
    assert len(groups) == 9
    for members in groups.values():
        assert len(members) == 4
        split, ref = members[0]
        assert all(s == split and Counter(seq) == Counter(ref) for s, seq in members)
        assert len({tuple(seq) for _, seq in members}) == 4


def test_probe_is_separate():
    assert mixed.cases("issue") != mixed.cases("diversity")
    assert all(name.startswith("issue/") for name, _ in mixed.cases("issue"))
