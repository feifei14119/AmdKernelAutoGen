import json
from pathlib import Path
from gpu_sim.retirement import deadline, guaranteed_domain, evidence
from gpu_sim.fast import State


def test_domains_and_forks():
    state = State()
    assert deadline(state.retire_at, "trans", 21) == 21
    assert deadline(state.retire_at, "vector", 17) == 17
    assert deadline(state.retire_at, "trans", 19) == 21
    deadline(state.fork().retire_at, "trans", 30)
    assert state.retire_at["trans"] == 21
    assert (
        guaranteed_domain("v_rcp_f32_e32")
        == guaranteed_domain("v_exp_f32")
        == "trans32"
    )
    assert not guaranteed_domain("v_wmma_f32_16x16x16_f16")
    assert not guaranteed_domain("v_add_f32")


def test_observations():
    root = Path(__file__).resolve().parents[2]
    samples = json.loads(
        (root / "hw_prob/gpu_sim_prob/regression/retirement/pairs.json").read_text()
    )
    pairs = evidence(samples)
    assert len(pairs) == 9
    assert pairs["trans", "vector"]["second_only"] > 0
