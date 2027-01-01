"""Project GEMM loops and check the generic engine's proposals against operator semantics."""

from S3_asm.predict import stream
from asm_opt.micro import static_portfolio
from asm_opt_plugin.semantics import check
from S3_asm.static_search import StaticPaths, readback


def shortlist(
    p, graph, allowed, seed, profile, cache, scopes, loops, limits, b, groups=(), wait_level=1
):
    return static_portfolio.shortlist(
        p, graph, allowed, seed, profile, cache, scopes, loops, limits,
        lambda trial, loop: stream(trial, loop, b.bk),
        b.pipe["waves_per_tg"], b.pipe["grid"], groups, wait_level,
    )


def portfolio(
    p, graph, allowed, seed, profile, cache, scopes, loops, limits, b, groups, wait_level=1
):
    ranked = shortlist(p, graph, allowed, seed, profile, cache, scopes, loops,
                       limits, b, groups, wait_level) if profile else None
    return static_portfolio.portfolio(
        p, graph, allowed, loops, ranked,
        lambda: static_portfolio.unscored(p, graph, allowed, scopes, limits, groups, wait_level),
    )


def extend(folder, m, parents, record, seen, rejected, seed, budget, profile, cache, limits=None):
    def proposals(program, graph, allowed, scopes, loops, groups):
        return portfolio(program, graph, allowed, seed, profile, cache, scopes,
                         loops, limits, m.base, groups)

    return static_portfolio.extend(
        m.p, parents, record, seen, rejected, budget, lambda order: StaticPaths(m, order),
        proposals, lambda order: check(m, order), readback, stage="isa_opt",
    )
