from collections import Counter, defaultdict
from hw_prob.gpu_sim_prob import mixed


def test_equal_work():
    groups = defaultdict(list)
    for pattern, split in mixed.cases("diversity"):
        seq = list(mixed.body(pattern))
        assert split == "holdout"
        assert not any(x.startswith(("ds_", "v_wmma")) for x in seq)
        if "/hot/" in pattern:
            assert seq.index("s_waitcnt vmcnt(0)") < next(
                i for i, x in enumerate(seq) if x.startswith("v_max"))
        groups[pattern.rsplit("/", 1)[0]].append(seq)
    assert len(groups) == 12
    for a,b,c in groups.values():
        assert Counter(a) == Counter(b) == Counter(c)
        assert a != c != b and a != b
