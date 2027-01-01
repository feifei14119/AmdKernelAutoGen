import pytest
from S5_isaOpt.core_prefix import _prefix


def test_only_terminal_bytes_can_change():
    dump = """s_branch 0 // 00000100: BFA00000 <entry+0x4>
v_wmma_f32_16x16x16_f16 v[0:7], v[8:15], v[16:23], v[0:7]// 104: CC404000 1F201108
s_waitcnt lgkmcnt(0) // 10c: BF89FC07
s_endpgm // 110: BFB00000"""
    parent = _prefix(dump, 1)
    assert parent == _prefix(dump.replace("BF89FC07", "BF800000"), 1)
    for word in ("BFA00000", "1F201108"):
        assert _prefix(dump.replace(word, "00000000"), 1) != parent
    for broken in (dump.replace("104:", "108:"), dump.replace("s_endpgm", "s_nop")):
        with pytest.raises(ValueError):
            _prefix(broken, 1)
    with pytest.raises(ValueError):
        _prefix(dump, 2)
