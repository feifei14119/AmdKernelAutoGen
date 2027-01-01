"""Synthetic accounting only. No device or captured timing needed."""

import pytest

from . import drain as d


def samples(rows):
    for k, (_, _, _, n, g) in enumerate(rows):
        for i, w in enumerate(d.WAVES):
            for rep in range(d.SAMPLES):
                nonce = 1 + k + (i + len(d.WAVES) * rep) * len(rows)
                ticks = 11 + 7 * n + 13 * (n // g if g else 1)
                packet = " ".join(f"{ticks + j} 2 0 {nonce}" for j in range(w))
                yield f"{rep} {k} {w} {packet}"


def test_accounting():
    results = d.analyze(samples(list(d.panel())))
    assert len(results) == len(d.KINDS) * 3 * len(d.WAVES)
    for result in results:
        assert result["tail_only_slope"]["median"] == 7
        assert result["middle_residual"]["median"] == 0
        for row in result["rows"]:
            assert (
                row["ticks"]["median"]
                == 11 + 7 * row["length"] + 13 * row["drains"] + result["waves"] - 1
            )
            if row["group"]:
                assert row["extra_per_drain"]["median"] == 13
                assert row["effective_interval"]["median"] == 20
            else:
                assert "extra_per_drain" not in row


def test_trace_integrity():
    rows = [next(d.panel())]
    lines = list(samples(rows))
    assert len(d.read_samples(lines, rows)) == len(lines)
    for bad in [
        lines[:-1],
        lines + [lines[0]],
        ["0 0 1 0 2 0 1"] + lines[1:],
        ["0 0 1 20 2 1 1"] + lines[1:],
        ["0 0 1 20 2 0 5"] + lines[1:],
        ["0 0 1 20 0 0 1"] + lines[1:],
    ]:
        with pytest.raises(ValueError):
            d.read_samples(bad, rows)


def test_packets_and_isa_guard():
    rows = list(d.panel())
    cases = []
    for i, row in enumerate(rows):
        kind, _, _, n, g = row
        packet = d.timed(row)
        assert packet[-1] == d.DRAIN
        assert packet.count(d.DRAIN) == (n // g if g else 1)
        assert sum(s.startswith(d.KINDS[kind]) for s in packet) == n
        assert packet.index(d.DRAIN) == (g or n)
        cases.extend(
            [
                f"0001 <probe{i}>:",
                "s_setreg_imm32_b32 hwreg(26, 0, 2), 2",
                "s_getreg_b32 s4, hwreg(HW_REG_SHADER_CYCLES, 0, 20)",
                *packet,
                "s_getreg_b32 s5, hwreg(HW_REG_SHADER_CYCLES, 0, 20)",
                "s_setreg_imm32_b32 hwreg(26, 0, 2), 0",
            ]
        )
    text = "\n".join(cases)
    d.verify_isa(text, rows)
    with pytest.raises(ValueError, match="mismatch"):
        d.verify_isa(text.replace(d.DRAIN, "s_nop 0", 1), rows)
    with pytest.raises(ValueError, match="mode"):
        d.verify_isa(text.replace("), 2", "), 0", 1), rows)
