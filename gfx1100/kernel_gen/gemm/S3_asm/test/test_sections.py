"""Structured assembly must remain navigable without changing execution order."""

import re

import pytest

from asm_opt.frontend import parse
from S3_asm.annotations import emitted, event_bindings
from S3_asm.fragment import admit as fragment
from S3_asm.generate import FAMILIES, StaticInput, render
from S3_asm.product import admit as product
from S3_asm.test.test_fragment import inputs
from S3_asm.test.test_products import baseline


def check_sections(source):
    titles = ["辅助函数", "地址计算函数", "数据读写", "计算函数", "循环控制函数", "主函数"]
    headings = re.findall(r"^// ={20,}\n// (\S+).*\n// ={20,}$", source, re.M)
    assert headings == titles
    parts = re.split(r"^// ={20,}\n// .*\n// ={20,}$", source, flags=re.M)
    header, helpers, addr, transfers, compute, control, entry = parts
    assert ".set v_acc," in header
    assert ".macro get_indices" in helpers and ".macro load_kernargs" in helpers
    assert ".macro addr_global_c" in addr
    assert not re.search(r"^\s*(?:global|ds)_(?:load|store)_", addr, re.M)
    assert "global_store_b32" in transfers and "global_load_b128" in transfers
    assert "v_wmma_" in compute and ".macro compute_k16" in compute
    assert "global_load_" not in compute
    for name in ("prologue", "coreloop", "epilogue"):
        assert f".macro {name}\n" in control
    assert re.search(
        r"load_kernargs\s+s_waitcnt lgkmcnt\(0\)\s+get_indices\s+"
        r"prologue\s+coreloop\s+epilogue\s+s_endpgm", entry
    )
    assert ".amdhsa_kernel " in entry


@pytest.mark.parametrize("path", ["", "A", "B", "AB"])
def test_product_structure_and_shared_macro_events(path):
    b = product(baseline(path))
    source = render(b, "s")
    check_sections(source)
    assert ".macro tile" not in source.split("// 计算函数")[1]
    assert ".macro compute_k16 dst, a, b" in source
    p = parse("// Offset every source location.\n" + source)
    events, _, _, _ = emitted(b, p)
    bindings = event_bindings(p, events)
    for x in p.code:
        if x.kind == "wmma":
            assert events[bindings[x.id]]["purpose"] == "wmma"
        if x.op.startswith(("global_load_", "ds_load_", "ds_store_")):
            assert events[bindings[x.id]]["purpose"] in {"global_load", "ds_read", "ds_write"}
    corrupted = source.replace("// @event ", "// @event changed_", 1)
    with pytest.raises(ValueError, match="event call drift"):
        emitted(b, parse(corrupted))


@pytest.mark.parametrize("side", ["", "A", "B"])
def test_fragment_structure(side):
    check_sections(render(fragment(inputs([2, 2], [2, 2], side)), "s"))


@pytest.mark.parametrize("slots", FAMILIES)
def test_original_two_sided_structure(slots):
    bk, _, _, stagger = FAMILIES[slots]
    b = StaticInput(dict(kernel_symbol="example", symbol="test"),
                    dict(staged="AB", stagger=stagger), bk, slots)
    check_sections(render(b, "s"))
