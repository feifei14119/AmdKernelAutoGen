from gpu_sim.api import model_id
from gpu_sim.audit.transfer import replay_panel
from gpu_sim.profile import digest, load
from hw_prob.gpu_sim_prob import mixed


def test_transfer_archive_and_panel():
    p = load()
    for name in ("transfer", "unrolled"):
        panel = replay_panel(name, p)
        assert panel["count"] == 144
        assert panel["groups"]["non_wmma"]["count"] == 96
        assert panel["groups"]["wmma"]["count"] == 48
        assert {row["name"] for row in panel["rows"]} == {
            f"{w}/{key}" for key, _ in mixed.cases(name) for w in (1, 2, 4)
        }
        if model_id() == panel["frozen_model"] and digest(p) == panel["frozen_profile"]:
            assert all(
                row["predicted"] == row["prior"] and row["converged"] == row["prior_converged"]
                for row in panel["rows"]
            )
