from .att_windows import DRAIN, OP, cases, windows


def test_controlled_pairs():
    programs = list(windows())
    for i, (mode, chains, fence, n) in enumerate(cases()):
        regular, split = programs[2*i:2*i+2]
        assert regular[1:3] == split[1:3]
        assert not regular[3] and split[3] and mode in (0, 2)
        ops = regular[2]
        assert len({x for x in ops if x.startswith(OP)}) == chains
        assert ops.count(DRAIN) == (n if fence else 1)
    tail = programs[2*len(list(cases())):]
    for a,b in zip(tail[::2], tail[1::2]):
        assert sorted(a[2]) == sorted(b[2])
        assert b[2][-1] == DRAIN and a[2][1] == DRAIN


def test_raw_gfx11_blocks():
    import pytest
    from .att_raw import mapped, unpack

    header = (17 | (3 << 7)).to_bytes(8, "little")
    first = (header + b"\x0b\0").ljust(32, b"\0")
    # 35-tick MISC, then single-slot immediate. Four padding bits are alignment.
    second = bytes.fromhex("d111000d000b00").ljust(32, b"\0")
    gaps, tokens = unpack(first + second)
    assert gaps == [36] and tokens[36] == [("IMM_ONE", 0)]
    assert mapped(36, gaps) - mapped(1, gaps) == 52
    assert mapped(37, gaps) - mapped(36, gaps) == 1
    rt = (1 | 512 | (123 << 12)).to_bytes(6, "little")
    gaps, _ = unpack(first + (rt + b"\x0b\0").ljust(32,b"\0"))
    assert mapped(2,gaps)-mapped(1,gaps) == 18
    with pytest.raises(ValueError):
        unpack(first + bytes.fromhex("0101").ljust(32,b"\0"))
    with pytest.raises(ValueError):
        unpack(first[:-1])


def test_holdout_sequences():
    for mode, chains, delay, n in cases(True):
        assert mode in (0,2) and chains in (1,4) and n == 11
    for _, _, ops, _ in list(windows(True))[:136]:
        assert ops.count(DRAIN) == 1 and ops[-1] == DRAIN
        assert sum(x.startswith(OP) for x in ops) == 11


def test_threshold_sweep():
    from .att_queue import panel
    for check in (False,True):
        rows = list(panel(check))
        for first,second in zip(rows[::2],rows[1::2]):
            assert first[1] == second[1]
            assert first[2][:-1] == second[2][:-8]
            assert second[2][-8:] == [f"s_waitcnt_depctr depctr_va_vdst({n})"
                                     for n in reversed(range(8))]
            assert first[2][-1] == DRAIN


def test_clock_source(tmp_path):
    import json
    import pytest
    from .att_raw import audit
    folder = tmp_path / "ui_output_agent_1_dispatch_2"
    folder.mkdir()
    (folder / "code.json").write_text(json.dumps(dict(code=[["v_wmma_a"],["s_waitcnt"]])))
    header = (17 | (3 << 7)).to_bytes(8, "little")
    raw = (header + b"\x0b\0").ljust(32, b"\0") + bytes.fromhex("d111000d000b00").ljust(32,b"\0")
    (folder / "3_1_shader_engine_0_2.att").write_bytes(raw)
    path = folder / "se0_wv0.json"

    def check(wait, last):
        rows = [[1,6,0,1,0],[2,9,wait,wait+1,1],[last,6,0,1,0]]
        path.write_text(json.dumps(dict(num_stitched=3,num_insts=3,wave=dict(slot=0,instructions=rows))))
        return audit(path)

    assert check(34,37)["gaps"] == [36]
    assert check(51,54)["gaps"] == []
    with pytest.raises(ValueError):
        check(34,54)
