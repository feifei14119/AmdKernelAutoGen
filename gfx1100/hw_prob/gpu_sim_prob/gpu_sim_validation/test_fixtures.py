from . import core

def test_fixture():
    assert core.sha(core.FIXTURE) == core.SOURCE
    assert core.instrument(core.FIXTURE.read_text()).count("HW_REG_SHADER_CYCLES") == 2


def test_pair_stub_preserves_loop_and_requires_known_layout():
    import pytest

    body = "    ds_load_b128 v[124:127], v20 offset:512\n    s_nop 0\n"
    loop = ".Lpair7:\n    s_branch .Lpair7\n.Ldone7:\n"
    tail = "    s_waitcnt_vscnt null, 0\n    s_endpgm\n.Lend:\n"
    stamped = core.instrument(body + loop + tail, ".Lpair7", ".Ldone7")
    assert loop in stamped
    assert stamped.startswith("    s_branch .Lclock_stub\n    s_nop 0\n    s_nop 0\n.Lpair7:")
    assert stamped.count("HW_REG_SHADER_CYCLES") == 2
    with pytest.raises(ValueError):
        core.instrument(body + "    s_barrier\n" + loop + tail, ".Lpair7", ".Ldone7")


