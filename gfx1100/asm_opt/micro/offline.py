"""Standalone proof-checked schedule generation. No device or operator imports."""

from gpu_sim import create_state
from ..analysis import dependencies
from ..core import guard, new, require, save, sha
from ..frontend import parse
from ..plugin import contract, load
from .profile import Profile
from .scheduling import windows
from .search import explore


def optimize(args):
    require(0 < args.width <= 256 and 0 < args.budget <= 10000, "invalid search limits")
    plugin, identity = load(args.plugin)
    with guard([args.input]) as pins:
        p = parse(args.input.read_text())
        groups, extra = contract(plugin, p)
        graph = dependencies(p, extra)
        ids = list(range(len(p.code)))
        blocks = windows(p, graph, ids, True)
        loops = []
        # Only infer single-block, unambiguous back edges, not arbitrary CFG paths.
        for a, b in zip(graph["blocks"], graph["blocks"][1:]):
            if a in graph["successors"][b - 1] and p.code[b - 1].op.startswith(
                ("s_branch", "s_cbranch")
            ):
                loops.append(dict(name=f"block-{a}", positions=list(range(a, b)), period=1))
        domain = dict(
            allowed=ids,
            mixed=blocks,
            regions=[],
            fill=[],
            vm=[],
            wait=[],
            generic_groups=groups,
            loops=loops,
        )
        launch = dict(
            waves=getattr(args, "waves", 4),
            groups=getattr(args, "groups", 1),
            cache=getattr(args, "cache", "GL2"),
        )
        model = Profile(args.profile, device=create_state(**launch).profile, **launch)
        cfg = dict(
            scheduler=dict(
                beam_width=args.width, random_paths=args.width, warmup=2, max_periods=10
            ),
            seed=args.random_seed,
            families=[],
            proposal_limit=args.budget,
            wait_level=0,
        )
        result = explore(p, graph, domain, model, cfg, lambda *_: identity)
        out = new(args.out)
        save(
            out / "analysis.json",
            dict(
                graph=graph,
                domain=domain,
                model=model.info,
                config=cfg,
                inputs=pins,
                plugin=identity,
            ),
        )
        save(out / "archive.json", result)
        for v in result["legal"]:
            d = new(out / v["id"])
            src = d / "kernel.s"
            src.write_text(p.render(v["order"], {}))
            require(sha(src) == v["source_sha256"], "render drift")
        return dict(
            legal=len(result["legal"]),
            rejected=len(result["rejected"]),
            out=str(out),
            status="offline",
        )
