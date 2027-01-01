from itertools import count, islice
from asm_opt.analysis import dependencies
from asm_opt.fair import round_robin
from asm_opt.frontend import parse
from asm_opt.micro.search import batch
from asm_opt.models import NullModel
from asm_opt.plugin import Generic
from asm_opt.search import search


def test_late_sources_not_starved():
    assert list(islice(round_robin((count(), [], ["late"], count(10))), 6)) == [
        0, "late", 10, 1, 11, 2]


def test_no_producer_privilege():
    p = parse("v_mov_b32 v1, 1\nv_mov_b32 v2, 2\nv_add_nc_u32 v3, v1, v2\nv_mov_b32 v4, 4\n")
    orders = ([1,0,2,3], [0,1,3,2])
    def run(label):
        class Provider(Generic):
            def strategies(self, p, level):
                for name, order in zip(("first", label), orders):
                    yield name, [dict(op="schedule_region", region=list(range(4)), order=order)]
        g = Provider()
        result = search(p, dependencies(p), g.groups(p), g, NullModel(),
                        dict(level="L2", budget=1, width=2, seed=42))
        assert result["selected"]
        pool = [dict(id=i, family=fam, order=o, fixes={}, score=0)
                for i,(o,fam) in enumerate(zip(orders, ("first",label)))]
        return result["selected"], batch(pool, {}, 1, 42, [])[0]["id"]
    for label in ("matrix_spacing", "advisor", "combine", "first", "redundant_vm_wait"):
        assert run(label) == run("other")
