"""New fixed-work probe permutations, independent of solver or device scores."""

from random import Random

NAME = "scheduling"
PACKETS = (
    "D" * 7 + "M" * 6,
    "G" * 3 + "M" * 7,
    "D" * 5 + "G" * 2 + "M" * 5,
    "D" * 8 + "G" * 3 + "A" * 4 + "L" * 3,
    "D" * 6 + "M" * 4 + "G" * 2 + "A" * 3 + "L" * 2,
    "D" * 9 + "M" * 5 + "A" * 4 + "L" * 3,
)
CONFIRM = "scheduling-confirm"
TRANSFER = (
    "D" * 10 + "M" * 3,
    "G" * 2 + "M" * 6,
    "D" * 7 + "G" * 3 + "M" * 4,
    "D" * 5 + "G" * 2 + "A" * 3 + "L" * 2,
    "D" * 8 + "M" * 5 + "G" * 3 + "A" * 4 + "L",
    "D" * 6 + "M" * 7 + "A" * 3 + "L" * 2,
)
SIZE = 12
STORES = "store-splits"


def store_splits():
    # Equal work within each packet. Include early and late matrix runs
    # and independent store operands on unseen request counts.
    for reads, writes, matrices, src, split in (
        (8, 4, 6, "W", "train"),
        (11, 7, 8, "W", "train"),
        (5, 5, 7, "S", "holdout"),
        (10, 8, 6, "S", "holdout"),
    ):
        for lead in (1, matrices // 2):
            for cut in range(writes + 1):
                yield (
                    "D" * reads
                    + src * cut
                    + "M" * lead
                    + src * (writes - cut)
                    + "M" * (matrices - lead)
                    + "TB"
                ), split


def cases(panel=NAME):
    if panel == STORES:
        return list(store_splits())
    rng = Random(4122026 if panel == NAME else 718175)
    rows = []
    for i, packet in enumerate(PACKETS if panel == NAME else TRANSFER):
        patterns = []
        while len(patterns) < SIZE:
            s = "".join(rng.sample(packet, len(packet)))
            if s not in patterns:
                patterns.append(s)
        # Keep the same trailing waits/barrier for every member of a packet.
        tail = ("V" if "G" in packet else "") + ("TB" if i in (3, 5) else "")
        rows.extend((s + tail, "holdout") for s in patterns)
    return rows
