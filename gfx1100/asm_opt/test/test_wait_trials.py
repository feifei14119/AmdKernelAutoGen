from dataclasses import replace
from random import Random
from asm_opt.frontend import parse
from asm_opt.depctr import MODE2, DRAIN, validate, wait_trials
from asm_opt.isa import GFX1100


def test_wait_precheck_matches_full_cfg():
    p = parse(
        "\n".join(
            [
                MODE2,
                ".loop:",
                "v_exp_f32 v7, v2",
                "v_rcp_f32 v9, v3",
                DRAIN,
                "ds_load_b32 v2, v8",
                "s_waitcnt lgkmcnt(0)",
                "s_cbranch_scc1 .finish",
                "v_add_f32 v4, v7, v9",
                DRAIN,
                "ds_load_b32 v9, v4",
                "s_waitcnt lgkmcnt(0)",
                "s_branch .loop",
                ".finish:",
                DRAIN,
                "s_endpgm",
            ]
        )
    )
    legal = wait_trials(p)
    ids = list(range(len(p.code)))
    assert not legal(ids[::-1], {})
    assert not legal(ids[:-1], {})
    assert not legal(ids, {1: DRAIN})
    rng = Random(2026)
    for _ in range(150):
        order = ids.copy()
        for start, end in [(1, 6), (7, 11)]:
            order[start:end] = rng.sample(order[start:end], end - start)
        edits = {
            i: DRAIN.replace("(0)", f"({rng.randrange(15)})")
            for i, x in enumerate(p.code)
            if x.text == DRAIN and rng.randrange(2)
        }
        trial = replace(
            p,
            code=[replace(p.code[j], text=edits.get(j, p.code[j].text)) for j in order],
        )
        try:
            validate(trial, mandatory=True)
        except ValueError:
            assert not legal(order, edits)
        else:
            assert legal(order, edits)


def test_template_has_no_position_and_implicit_exec_is_visible():
    isa = GFX1100()
    text = "s_and_saveexec_b32 s12, s14"
    a, b = isa.decode(1, text, 5, ("a",)), isa.decode(9, text, 15, ("b",))
    assert a.reads == b.reads == ("exec", "s14")
    assert b.writes == ("exec", "s12", "scc")
    assert (a.id, a.line, a.stack) == (1, 5, ("a",))
    assert (b.id, b.line, b.stack) == (9, 15, ("b",))
