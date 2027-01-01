"""Common exploration defaults and paired-budget checks for online search."""

from .comparison import validate
from .core import require
from .micro.feedback import paired, panel_size
from .micro.quotas import DEFAULT_SHARES, quotas


def configuration(config, count, overrides=None, *, edits, primary):
    """Bind client budgets and optional transform switches to a search policy."""
    cfg = dict(
        seed=config["seed"],
        search_mode=config["search_mode"],
        search_limits=config["search_limits"],
        wait_level=config["wait_level"],
        elite=config["scheduler"]["elite"],
        top=config["scheduler"]["top_k"],
        batches=config["batches"],
        patience=config["scheduler"]["patience"],
        screen=7,
        recheck_after_first=False,
        confirm=31,
        blocks=18,
        final_reps=7,
        workers=4,
        detail=4,
        max_seconds=1200,
        max_gpu=2048,
        max_fast=500000,
        att=True,
        strategy="full",
        race_after=0,
        protected_leaders=0,
        adaptive_tail=False,
        panel_diversity=True,
        depctr_share=0.10,
        release_share=0.4,
        carry_release=False,
        **edits,
        lead_cut=False,
        lead_color=False,
        lead_queue=False,
        position_attempts=1536,
        position_share=0.25,
        position_parents=3,
        parent_epsilon=0.0005,
        cut_threshold=16,
        cut_attempts=4096,
        shares=DEFAULT_SHARES.copy(),
        search_epsilon=0.001,
        resolution=0.005,
        pilot_blocks=8,
        hints=[],
        references={},
    )
    cfg.update(config.get("online", {}))
    cfg.update(overrides or {})
    seeds = cfg.get("periodic_seeds", 0)
    require(type(seeds) is int and (seeds == 0 or 3 <= seeds <= 8),
            "expected zero or 3-8 periodic proposals")
    if seeds and (cfg.get("references") or cfg["strategy"] in ("random", "legacy")):
        # Preserve the externally requested reference and pure ablations.
        cfg["periodic_seeds"] = 0
    if "max_rounds" in cfg:
        require(type(cfg["max_rounds"]) is int and cfg["max_rounds"] > 0, "invalid rounds")
    if "confirmation_blocks" in cfg:
        blocks = cfg["confirmation_blocks"]
        require(type(blocks) is int and 4 <= blocks <= 128 and blocks % 2 == 0,
                "expected balanced confirmation blocks")
    if "sim_filter" in cfg:
        from math import isfinite
        filt = cfg["sim_filter"]
        require(isinstance(filt, dict) and set(filt) ==
                {"bands", "shares", "margin", "minimum", "audit", "walk"},
                "invalid simulator policy")
        def positive(v):
            return type(v) in (int, float) and isfinite(v) and v > 0
        bands, shares = filt["bands"], filt["shares"]
        require(isinstance(bands, list) and len(bands) == 4
                and all(positive(b) for b in bands)
                and 1 < bands[0] < bands[1] < bands[2] < bands[3]
                and isinstance(shares, list) and len(shares) == 2
                and all(positive(s) for s in shares) and 1 >= shares[0] >= shares[1]
                and all(positive(filt[k]) and filt[k] <= 1 for k in ("margin", "audit", "walk"))
                and type(filt["minimum"]) is int and filt["minimum"] >= 2,
                "invalid simulator screening limits")
    # Explicit CLI limits retain the original whole-search clock.
    if "max_seconds" in (overrides or {}):
        cfg["time_scope"] = "search"
    require(cfg.get("time_scope", "search") in ("search", "feedback"), "invalid time scope")
    cfg.setdefault("max_blocks", max(32, cfg["blocks"]))
    require(
        cfg["strategy"] in ("full", "legacy", "random", "feedback", "structural")
        and type(cfg["lead_queue"]) is bool
        and type(cfg["lead_color"]) is bool
        and type(cfg["carry_release"]) is bool
        and type(cfg["lead_cut"]) is bool
        and all(type(cfg[name]) is bool for name in edits)
        and type(cfg["recheck_after_first"]) is bool
        and type(cfg["panel_diversity"]) is bool
        and type(cfg["adaptive_tail"]) is bool
        and type(cfg.get("plateau_tolerance", 0)) in (int, float)
        and 0 <= cfg.get("plateau_tolerance", 0) < 1
        and type(cfg["protected_leaders"]) is int and cfg["protected_leaders"] >= 0
        and type(cfg["race_after"]) is int and cfg["race_after"] >= 0
        and type(cfg["max_blocks"]) is int
        and type(cfg["pilot_blocks"]) is int
        and 4 <= cfg["pilot_blocks"] <= 128
        and not cfg["pilot_blocks"] % 2
        and 0 <= cfg["search_epsilon"] < 1,
        "bad exploration policy",
    )
    quotas(1, cfg["shares"])
    require(
        type(cfg["position_attempts"]) is int
        and 0 <= cfg["position_attempts"] <= 100000
        and type(cfg["position_parents"]) is int
        and 1 <= cfg["position_parents"] <= 64
        and all(
            type(cfg[k]) in (float, int) and 0 <= cfg[k] <= 1
            for k in ("parent_epsilon", "position_share", "depctr_share", "release_share")
        ),
        "invalid position policy",
    )
    require(
        type(cfg["cut_threshold"]) is int
        and 3 <= cfg["cut_threshold"] <= 256
        and type(cfg["cut_attempts"]) is int
        and cfg["cut_attempts"] >= 0,
        "invalid cut limits",
    )
    panel_size([], cfg["blocks"], cfg["max_blocks"], cfg["resolution"])
    require(
        count > 0
        and cfg["batches"]
        and all(
            type(x) == int and x > 0
            for x in [
                *cfg["batches"],
                *(
                    cfg[k]
                    for k in (
                        "max_gpu",
                        "max_fast",
                        "max_seconds",
                        "elite",
                        "top",
                        "screen",
                        "confirm",
                        "blocks",
                        "workers",
                        "patience",
                        "final_reps",
                    )
                ),
            ]
        )
        and cfg["max_gpu"] >= count
        and cfg["max_fast"] >= count
        and 16 <= cfg["blocks"] <= 512
        and cfg["blocks"] % 2 == 0
        and cfg["wait_level"] in (1, 2)
        and type(cfg["att"]) == bool
        and type(cfg.get("include_offline", True)) == bool,
        "invalid online limits",
    )
    cfg["policy"] = dict(
        config["policy"],
        primary=primary,
        confirm_pairs=cfg["blocks"],
        max_confirmations=count
        * 2
        * (1 + cfg["top"] + (1 + cfg["top"] if cfg["references"] else 0)),
    )

    validate(cfg["policy"])
    require(
        paired([1] * cfg["blocks"], [1] * cfg["blocks"], cfg["policy"])["rank"],
        "increase independent blocks for confirmation budget",
    )
    return cfg
