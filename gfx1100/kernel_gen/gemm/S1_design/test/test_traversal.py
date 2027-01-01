"""The selected scan depends on actual sharing and physical request widths."""

import pytest
from gemm_types import Problem
from hardware import load_profile
from scheduler.traversal import scan, traffic


def sample(m, n, grid=(8, 8)):
    bk = 32
    problem = Problem(grid[0] * m, grid[1] * n, bk * 20, "fp16", "rcr", (0, 0, 0))
    loads = [
        dict(op="global_load", access=dict(operand=x, scope="tg", width_B=16))
        for x in "AB"
    ]
    ir = dict(
        block_mnk=(m, n, bk),
        wave_grid_mn=(2, 2),
        grid_mn=grid,
        grid=grid[0] * grid[1],
        tiles=20,
        m_fast=False,
        stagger=0,
        phases=dict(coreloop=loads),
    )
    return ir, problem, load_profile(None)


@pytest.mark.parametrize("m,n", [(32, 64), (128, 32), (64, 64)])
def test_scan_swapped_roles_and_explicit_domain(m, n):
    ir, p, hw = sample(m, n)
    chosen, diag = scan(ir, p, hw, ["M", "N"])
    assert chosen == (n > m)
    assert scan(ir, p, hw, ["N", "M"])[0] == chosen
    assert scan(ir, p, hw, ["M"])[0]
    assert not scan(ir, p, hw, ["N"])[0]
    assert diag["services_per_tile"]["M"] == pytest.approx(
        traffic(*sample(n, m), False)
    )
    assert not ir["m_fast"]


def test_panel_service_does_not_count_partitions_as_new_panels():
    ir, p, hw = sample(64, 96, (6, 8))
    before = traffic(ir, p, hw, True)
    ir["phases"]["coreloop"] *= 3
    assert traffic(ir, p, hw, True) == before
    hw = dict(hw, wgps_per_sa=1)
    assert traffic(ir, p, hw, True) == traffic(ir, p, hw, False)
    assert not scan(ir, p, hw, ["M", "N"])[0]


@pytest.mark.parametrize("m,n", [(32, 48), (128, 64), (64, 128)])
def test_local_sharing_does_not_change_physical_addresses(m, n):
    from scheduler.locality import independent_panels

    ir, p, hw = sample(m, n, (6, 8))
    private = independent_panels(hw)
    assert hw["wgps_per_sa"] == private["wgps_per_sa"]
    assert "share_panels_within_sa" not in hw
    for direction in (True, False):
        a = traffic(ir, p, hw, direction)
        b = traffic(ir, p, private, direction)
        assert b["L2 读"] > a["L2 读"]
        for level in ("L1 读", "Infinity Cache 读", "显存读"):
            assert b[level] == a[level]
    assert traffic(ir, p, private, True) == traffic(ir, p, private, False)


def test_independent_panel_front_keeps_only_verified_tradeoffs_per_wave():
    from scheduler.locality import frontier

    def row(rank, x, y, waves=2, status="constructed", cohort=1):
        return dict(
            id=str(rank),
            rank=rank,
            waves=waves,
            ranks=dict(nominal=cohort),
            bound=dict(transfer_pressure=x),
            independent_panels=dict(pressure=y, service=dict(status=status)),
        )

    rows = [
        row(1, 0.4, 0.9),
        row(2, 0.4, 0.9),
        row(3, 0.5, 0.8),
        row(4, 0.6, 0.83),
        row(5, 0.7, 0.7, status="unresolved"),
        row(6, 0.8, 0.8, 4),
        row(7, 0.2, 0.3, cohort=2),
    ]
    assert {r["rank"] for r in frontier(reversed(rows))} == {1, 3, 6}


@pytest.mark.parametrize("width", [32, 64, 128, 256])
@pytest.mark.parametrize("bk", [16, 32, 48, 64, 80])
def test_panel_line_sensitivity_counts_aligned_full_periods(width, bk):
    from math import gcd
    from gemm_memory import tile_traffic
    from scheduler.locality import scenario

    rows = 7
    length = width // gcd(2 * bk, width)
    k = length * 3 * bk
    hw = dict(line_bytes=width)
    panels = [
        {
            (row * k + offset) * 2 // width
            for row in range(rows)
            for offset in range(start, start + bk)
        }
        for start in range(0, k, bk)
    ]
    retained = len(set.union(*panels)) * width / len(panels)
    separate = sum(map(len, panels)) * width / len(panels)
    assert retained <= separate
    for case in ["independent_panels", "separate_k_lines", "separate_both"]:
        other = scenario(hw, case)
        expected = retained if case == "independent_panels" else separate
        assert tile_traffic(rows, bk, True, k, 2, k, other) == expected
    assert hw == dict(line_bytes=width)


def test_joint_frontier_keeps_only_cross_scenario_tradeoffs():
    from scheduler.locality import CASES
    from scheduler.selection import rotation_front

    def item(rank, nominal, stress, rotation, registers, waves=4):
        return dict(
            waves=waves,
            rank=rank,
            ranks=dict(nominal=1),
            rotation_tiles=rotation,
            vgpr=registers,
            conservative_service=dict(status="constructed"),
            bound=dict(transfer_pressure=nominal),
            **{
                name: dict(service=dict(status="constructed"), pressure=value)
                for name, value in zip(CASES, stress, strict=True)
            },
        )

    rows = [
        item(1, 0.5, (0.6, 0.6, 0.8), 2, 200),
        item(2, 0.6, (0.7, 0.8, 0.9), 2, 150),
        item(3, 0.6, (0.7, 0.8, 0.9), 3, 170),
        item(4, 0.6, (0.6, 0.6, 0.7), 4, 220),
        item(5, 0.6, (0.6, 0.6, 0.7), 4, 220),
        item(6, 0.4, (0.6, 0.6, 0.7), 2, 140),
        item(7, 0.6, (0.6, 0.6, 0.8), 3, 200, 8),
        item(8, 0.6, (0.5, 0.7, 0.9), 4, 220),
    ]
    rows[5]["separate_both"]["service"]["status"] = "unresolved"
    for ordered in (rows, rows[::-1]):
        assert {r["rank"] for r in rotation_front(ordered, tuple(CASES))} == {
            1,
            2,
            4,
            7,
            8,
        }
        assert {r["rank"] for r in rotation_front(ordered)} == {6, 7}
