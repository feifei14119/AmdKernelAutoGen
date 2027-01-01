from collections import Counter
from hw_prob.gpu_sim_prob import mixed, schedule_panel as panel
from asm_opt.test.fidelity import freeze


def test_equal_work_groups():
    frozen = freeze()
    keys = [x["pattern"] for x in frozen["rows"]]
    assert len(set(keys)) == len(panel.PACKETS) * panel.SIZE
    for i in range(0, len(keys), panel.SIZE):
        for key in keys[i : i + panel.SIZE]:
            assert Counter(mixed.body(key)) == Counter(mixed.body(keys[i]))
            if "G" in key:
                assert key.rindex("G") < key.index("V")
    assert all(x["steady"] > 0 and x["detail"] > 0 for x in frozen["rows"])
