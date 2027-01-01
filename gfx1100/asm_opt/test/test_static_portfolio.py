from asm_opt.micro import static_portfolio as pool


def test_ranked_and_unranked_keep_independent_permutations(monkeypatch):
    monkeypatch.setattr(pool, "permutations", lambda *args: [("group",[1,0])])
    row = dict(actions=[], fast=1, steady=2, converged=True)
    rows = [{}, *[dict(row, family=f) for f in "abc"]]
    trial = list(pool.portfolio(None, None, None, [], (rows, {}), None))
    assert [x[0] for x in trial] == ["a","b","group","c"]
    unc = list(pool.portfolio(None, None, None, [], None, lambda: [("unranked",[])]))
    assert [x[0] for x in unc] == ["group","unranked"]
