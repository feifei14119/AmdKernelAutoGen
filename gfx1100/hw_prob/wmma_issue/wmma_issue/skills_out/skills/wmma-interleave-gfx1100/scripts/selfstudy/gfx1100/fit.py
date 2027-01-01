"""Learn the model parameters from the recorded probe families and write
results/knowledge.json.

    python3 -m selfstudy.gfx1100.fit [--rounds 2]

1. tables read directly off dedicated families
   - sgpr_pair[P|X]   = X - P of the sgpr family at j = 0 (SGPR interlock)
   - mem[X]           = [first completion, completion spacing] (latency family)
   - valu_lat_override[X] / wmma latency (alulat family)
2. coordinate descent over the scalar / queue / fetch parameters, minimising
   the summed |predicted - measured| issue error of the cases that exercise
   each parameter. The random family is held out (validation only).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import statistics

from . import analyze as A
from . import catalog
from . import model as M

HOLDOUT = ("random", "wmma_queue_v3")  # New-family row scores are validation, not a selection objective.


def _issue(r, cls=None, text=None):
    out = []
    for x in r["rows"]:
        if x["issue"] is None:
            continue
        if cls and x["cls"] == cls or text and x["text"].startswith(text):
            out.append(x["issue"])
    return out


def learn_sgpr(P):
    # These probes sit inside a WMMA window. On RDNA3 the observed spacing
    # includes delayed WMMA stalls; it cannot be treated as an SGPR latency.
    P["sgpr_pair"] = {}
    return 0


def learn_mem(P):
    lat = A.load("latency")
    n = 0
    for x in catalog.names():
        r1, r16 = lat.get("lat_{}_1".format(x)), lat.get("lat_{}_16".format(x))
        if not r1 or r1.get("error"):
            continue
        s = [v for _c, v in A.stream_issue(r1)]
        if len(s) < 2 or s[0] is None or s[-1] is None:
            continue
        first = s[-1] - s[0]
        sp = P["mem"].get(x, [first, 1])[1]
        if r16 and not r16.get("error"):
            s16 = [v for _c, v in A.stream_issue(r16)]
            if None not in s16:
                iss, wait = [v - s16[0] for v in s16[:-1]], s16[-1] - s16[0]

                def last_done(s):
                    d = -10 ** 6
                    for t in iss:
                        d = max(t + first, d + s)
                    return d
                sp = min(range(1, 80), key=lambda s: (abs(last_done(s) - wait), s))
        P["mem"][x] = [first, sp]
        n += 1
    return n


def learn_alu(P):
    d = A.load("alulat")
    if not d:
        return 0
    calib = d.get("al_calib")
    if not calib or calib.get("error"):
        return 0
    measured = [v for _, v in A.stream_issue(calib) if v is not None]
    if len(measured) < 2:
        return 0
    idle_cost = measured[-1] - measured[0]
    n = 0
    for name, r in d.items():
        m = r.get("meta", {})
        if r.get("error") or not m.get("x") or m.get("in_wmma") or m.get("n") != 1 or m.get("va", 0):
            continue
        s = [v for _c, v in A.stream_issue(r)]
        if s[0] is None or s[-1] is None:
            continue
        lat = s[-1] - s[0] - idle_cost
        x = m["x"]
        if x in P["wmma"]:
            P["wmma"][x]["latency"] = lat
        else:
            P["valu_lat_override"][x] = lat
        n += 1
    return n


def learn_wmma(P):
    """Every hardware-legal WMMA class: interval / slots / free / D->C chain from the
    wmma family, its issue-window group, and the switch gaps between groups (wmmamix)."""
    from . import wmmafit
    rows = wmmafit.derive_all()
    groups = wmmafit.groups(rows)
    rep = {m: g for g, ms in groups.items() for m in ms}
    r = lambda x: int(round(x))
    for w, d in rows.items():
        p = P["wmma"].setdefault(w, {})
        p.update(interval=r(d["interval"]), valu_slots=sorted(d["valu_slots"] + d["valu_ext"]),
                 valu_free=r(d["valu_free"] if d["valu_free"] is not None else d["interval"]),
                 group=rep[w])
        if "scale" in catalog.WMMA_FORMS[catalog.WMMA_VARIANT[w][0]]:
            p["ld_scale"] = True
        if d.get("latency") is not None:
            p["latency"] = r(d["latency"])
        p.setdefault("latency", 0)
        if d.get("acc_chain") and d["acc_chain"] > d["interval"]:
            p["acc_chain"] = r(d["acc_chain"])
        else:
            p.pop("acc_chain", None)
    P["wmma_switch"] = {}
    for k, v in wmmafit.derive_mix().items():
        a, b = k.split("|")
        ab, ba = v.get("bare", [None, None])
        if ab is not None:
            P["wmma_switch"]["{}|{}".format(a, b)] = r(ab)
        if ba is not None:
            P["wmma_switch"]["{}|{}".format(b, a)] = r(ba)
    return len(rows)


# --- coordinate descent -------------------------------------------------------
def learn_barrier(P):
    """barrier_period = median spacing of consecutive barriers in the barrier stream."""
    r = A.load("barrier").get("br_stream")
    if not r or r.get("error"):
        return None
    ts = [x["issue"] for x in r["rows"] if x["issue"] is not None and x["role"] == "item"
          and x["text"].startswith(("s_barrier_signal", "s_barrier "))]
    d = [b - a for a, b in zip(ts, ts[1:])]
    if d:
        P["barrier_period"] = int(statistics.median(d))
    return P.get("barrier_period")


def _cases(exclude=HOLDOUT):
    out = {}
    for fam in A.families():
        if fam in exclude:
            continue
        for n, r in A.load(fam).items():
            if not r.get("error") and r.get("rows"):
                out[(fam, n)] = r
    return out


def _uses(r, classes):
    return any(x["cls"] in classes for x in r["rows"])


def total(cases, P):
    return sum(M.score_case(r, P)["abs"] for r in cases.values())


def _get(P, path):
    for k in path[:-1]:
        P = P[k]
    return P[path[-1]]


def _set(P, path, v):
    for k in path[:-1]:
        P = P[k]
    P[path[-1]] = v


def search_space(P):
    sp = [(("backedge",), range(0, 41), None)]
    for qn, q in P["queues"].items():
        sp.append((("queues", qn, "S"), [1, 1.5, 2, 2.5, 3, 4], set(q["members"])))
        sp.append((("queues", qn, "B"), range(0, 31), set(q["members"])))
    for k, v in P["inflight"].items():
        mem = set(v.get("members", [k]))
        sp.append((("inflight", k, "N"), range(1, 17), mem))
        sp.append((("inflight", k, "release"), range(max(1, v["release"] - 12), v["release"] + 13), mem))
    sp.append((("tdm_after_stall",), range(3, 16), {"tensor_load_to_lds"}))
    sp.append((("fetch_rate",), [8, 8.5, 9, 9.6, 10, 10.67, 12], None))
    sp.append((("fetch_cap",), [12, 16, 20, 24, 28, 32, 40], None))
    return sp


def descend(P, cases, rounds=2, log=print):
    for rd in range(rounds):
        for path, values, classes in search_space(P):
            sub = cases if classes is None else {n: r for n, r in cases.items() if _uses(r, classes)}
            if not sub:
                continue
            cur = _get(P, path)
            best, best_e = cur, total(sub, P)
            for v in values:
                if v == cur:
                    continue
                _set(P, path, v)
                e = total(sub, P)
                if e < best_e:
                    best, best_e = v, e
            _set(P, path, best)
            if best != cur:
                log("  round {} {} {} -> {} (err {})".format(rd, "/".join(path), cur, best, best_e))
    return P


def calibrated_candidates(base):
    from . import calibration
    evidence = calibration.derive()
    rates = {x: int(v["value"]) for x,v in evidence["rates"].items()
             if v.get("identified") and float(v["value"]).is_integer()}
    candidate = copy.deepcopy(base)
    candidate["standalone"] = {"rates": rates}
    yield "standalone issue spacing", candidate, evidence
    candidate = copy.deepcopy(base)
    for x,v in evidence["latencies"].items():
        if not v.get("identified"):
            continue
        obs = v["observations"]
        one = [o["observed_span"] for o in obs if o["n"] == 1]
        if not one or min(one) != max(one):
            continue
        span = one[0]
        if x in candidate["wmma"]:
            candidate["wmma"][x]["latency"] = span
        elif catalog.C[x].counter:
            many = [o for o in obs if o["n"] == 16]
            def error(spacing):
                total = 0
                for o in many:
                    done = -10**6
                    for t in o["issues"]:
                        done = max(t-o["issues"][0]+span, done+spacing)
                    total += abs(done-o["observed_span"])
                return total
            spacing = min(range(1,80), key=lambda n: (error(n),n)) if many else 1
            candidate["mem"][x] = [span,spacing]
        else:
            candidate["valu_lat_override"][x] = span
    yield "independent wait-release parameters", candidate, evidence
    from . import issue_queue, queuefit
    candidate = copy.deepcopy(base)
    candidate['issue_queue'] = issue_queue.parameters()
    yield 'shared WMMA/VALU issue queue', candidate, dict(evidence, issue_queue=queuefit.evidence())


def main():
    from . import evaluate, paths, provenance
    ap = argparse.ArgumentParser(description="Calibrate with independent probes; reject per-family regressions")
    ap.add_argument("--rounds", type=int, default=0)
    ap.add_argument("--no-descent", action="store_true")
    ap.add_argument("--update", action="store_true")
    ap.add_argument("--baseline", help="knowledge.json to compare against reproducibly")
    a = ap.parse_args()
    base = M.load_params() if os.path.exists(M.KNOWLEDGE) else copy.deepcopy(M.PARAMS)
    if a.baseline:
        base = copy.deepcopy(M.PARAMS)
        base.update(json.load(open(a.baseline))["params"])
    if not base["wmma"]:
        if not learn_wmma(base):
            raise SystemExit("No stable WMMA measurements")
    # Candidate selection uses training families only. Random holdout is assessed once afterwards.
    families = [f for f in A.families() if f not in HOLDOUT]
    before, _ = evaluate.evaluate(params=base)
    current, evidence, decisions = base, {}, []
    for name, candidate, evidence in calibrated_candidates(base):
        for key, value in current.items():
            if candidate.get(key) == base.get(key):
                candidate[key] = copy.deepcopy(value)
        old, _ = evaluate.evaluate(families, params=current)
        new, errors = evaluate.evaluate(families, params=candidate)
        regressions = {f: new[f][3]/max(new[f][2],1)-v[3]/max(v[2],1) for f,v in old.items()
                       if new[f][3]/max(new[f][2],1) < v[3]/max(v[2],1)-.01}
        scoring_failed = any(s.get("first_bad") and s["first_bad"][0] == "exception" for _,_,_,s in errors)
        improved = sum(v[3] for v in new.values()) > sum(v[3] for v in old.values())
        accepted = not regressions and not scoring_failed and improved
        decisions.append({"candidate":name,"accepted":accepted,"regressions":regressions,
                          "training_exact_before":sum(v[3] for v in old.values()),
                          "training_exact_after":sum(v[3] for v in new.values())})
        if accepted:
            current = candidate
        print(name, "accepted" if accepted else "rejected", regressions, flush=True)
    if a.rounds and not a.no_descent:
        raise SystemExit("Unconstrained coordinate descent is disabled for RDNA3; propose an evidence-backed candidate")
    after, _ = evaluate.evaluate(params=current)
    record = json.load(open(M.KNOWLEDGE)) if os.path.exists(M.KNOWLEDGE) else {}
    record.update(target=paths.TARGET, status="experimental", params=current,
                  note="Batch-launch calibration; multi-wave contention has not been excluded",
                  parameter_evidence=evidence,
                  unvalidated_mechanisms=["IU4 entrance phase", "dependent VALU and memory interlocks",
                                          "isolated-wave contention"],
                  unidentified_parameters={kind:[x for x,v in evidence.get(kind,{}).items() if not v.get("identified")]
                                           for kind in ("rates","latencies")})
    paths.atomic_json(M.KNOWLEDGE, record)
    report = {"decisions":decisions,"before":dict(before),"after":dict(after),
              "random_used_for_selection":False,"source_hash":provenance.source_hash(),
              "before_params":base,"after_params":current,
              "limitations":["Queue model covers independent v_add_f32 / s_add_u32; IU4 entry remains inaccurate",
                             "Batch-launch measurements may include inter-wave contention"]}
    paths.atomic_json(os.path.join(paths.RESULTS,"model_revision_v3.json"),report)
    print("random row exact:", before.get("random"), "->", after.get("random"))


if __name__ == "__main__":
    main()
