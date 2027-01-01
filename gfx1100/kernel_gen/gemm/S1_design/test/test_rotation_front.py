from scheduler.selection import rotation_front, rotation_period


def test_period_includes_every_physical_axis():
    ir = dict(
        block_mnk=[64, 32, 32],
        sub_k=16,
        tiles_per_round=2,
        rings={"A": {"copy": 3, "lds": 1}, "B": {"copy": 2, "lds": 4}},
        fragment_depths={"A": [1, 5], "B": [3, 4]},
    )
    assert rotation_period(ir) == 60
    ir["rings"] = {}
    assert rotation_period(ir) == 30


def test_preserve_distinct_nondominated_costs_per_wave_group():
    def item(i, pressure, period, vgpr, rank=1, waves=4, ok=True):
        return dict(
            rank=i,
            waves=waves,
            ranks=dict(nominal=rank),
            bound=dict(transfer_pressure=pressure),
            rotation_tiles=period,
            vgpr=vgpr,
            conservative_service=dict(status="constructed" if ok else "unresolved"),
        )

    rows = [
        item(1, 0.4, 12, 240),
        item(2, 0.5, 2, 202),
        item(3, 0.5, 1, 230),
        item(4, 0.5 - 1e-13, 1, 230),
        item(5, 0.6, 2, 230),
        item(6, 0.6, 1, 190),
        item(7, 0.7, 1, 120, rank=3),
        item(8, 0.8, 1, 240, waves=8),
        item(9, 0.1, 1, 100, ok=False),
    ]
    assert {r["rank"] for r in rotation_front(rows)} == {1, 2, 3, 6, 8}
    assert {r["rank"] for r in rotation_front(rows[::-1])} == {1, 2, 3, 6, 8}


def test_same_cost_point_prefers_reconstruction_then_window():
    def item(rank, status, peak):
        return dict(
            rank=rank,
            waves=8,
            ranks=dict(nominal=1),
            bound=dict(transfer_pressure=0.5),
            rotation_tiles=2,
            vgpr=180,
            conservative_service=dict(
                status="constructed",
                sensitivity=dict(operations=dict(load=dict(extra_quantum=status))),
                demand_windows=dict(channel=dict(fraction=peak)),
            ),
        )

    rows = [
        item(1, "channel", 0.4),
        item(2, "constructed", 0.9),
        item(3, "constructed", 0.8),
    ]
    assert [r["rank"] for r in rotation_front(rows)] == [3]


def test_tied_paths_have_independent_reconstruction_choices():
    def row(priority, path):
        return dict(
            rank=priority, waves=3, ranks=dict(nominal=1),
            bound=dict(transfer_pressure=0.7), rotation_tiles=3, vgpr=180,
            conservative_service=dict(status="constructed"), structure=dict(staged=path),
        )

    rows = [row(3, "A"), row(1, "A"), row(2, "B")]
    assert [r["rank"] for r in rotation_front(rows)] == [1, 2]
    assert [r["rank"] for r in rotation_front(rows[::-1])] == [1, 2]
