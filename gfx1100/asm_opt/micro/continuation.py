"""Identity of a re-proven control transform across nearby permutations."""


def supports(proof):
    """Only transformations with an explicit continuation identity can match.

    A fixed-parent cut schedule may have merged_order without a width.
    Its concrete program needs its own proof path for subsequent edits.
    """
    if any(k in proof for k in ("ladder", "vmcnt", "lgkm")):
        return True
    d = proof.get("depctr")
    allocation = proof.get("allocation")
    if allocation:
        # Only a certified merge owns a relocatable batch. Standalone
        # coloring is proven on its concrete program, never a permutation.
        if not isinstance(allocation, dict) or not isinstance(d, dict):
            return False
        fields = {"lo", "width", "target", "sites"}
        if "merged_order" in d:
            batch = allocation.get("batch")
            if not isinstance(batch, (tuple, list)) or not batch or not all(
                isinstance(r, dict) and fields <= r.keys() for r in batch
            ):
                return False
        elif "batch" in allocation or not fields <= allocation.keys():
            return False
    return (isinstance(d, dict) and "moves" in d and "limits" in d
            and not d.get("anchors")
            and ("merged_order" not in d or d.get("merge_width") is not None))


def identity(order, proof):
    """Represent source identities, not positions or generator ordinal numbers.

    Only use this to match two independently certified transforms. It is
    never a substitute for proving either transform or checking its binary.
    """
    if not supports(proof):
        return None
    if "ladder" in proof:
        row = proof["ladder"]
        return (
            "ladder",
            row["counter"],
            *(
                tuple(sorted((order[int(i)], n) for i, n in row[key].items()))
                for key in ("fixes", "inserts")
            ),
        )
    counter = "vmcnt" if "vmcnt" in proof else "lgkm"
    if counter in proof:
        limits = tuple(
            sorted(
                (order[int(i)], limit) for i, limit in proof[counter]["fixes"].items()
            )
        )
        return counter, limits, tuple(order[j] for j in proof.get("guards", []))
    d = proof["depctr"]
    limits = tuple(sorted((order[int(i)], limit) for i, limit in d["limits"].items()))
    moves = tuple(sorted((order[int(i)], order[j]) for i, j in d["moves"].items()))
    a = proof.get("allocation")
    allocation = None
    if "merged_order" in d:
        # A nearby position edit has to change the final schedule to be
        # useful. Preserve transformation policy and source version IDs,
        # and require the caller to re-prove the entire new merge.
        moved = d["merge_width"]
        batch = tuple(
            (r["lo"], r["width"], r["target"], tuple(order[i] for i in r["sites"]))
            for r in (a or {}).get("batch", [])
        )
        return "merged", bool(proof.get("loan")), moved, batch
    if a:
        allocation = (
            a["lo"],
            a["width"],
            a["target"],
            tuple(sorted(order[i] for i in a["sites"])),
        )
    return limits, moves, allocation


def matching(parent, order, variants):
    expected = identity(parent["order"], parent["proof"])
    if expected is None:
        return None
    for tag, proof in variants:
        if identity(order, proof) == expected:
            return tag
    return None
