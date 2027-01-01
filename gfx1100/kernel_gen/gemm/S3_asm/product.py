"""Physical mapping shared by both backends for verified Design fragment products."""

from math import gcd, lcm

from asm_opt.core import require
from S3_asm.generate import Unsupported
from S3_asm.legacy_writeback import replay_rows
from gemm_memory import pack_row
from scheduler.verifier import verify
from scheduler.pools import decode
from scheduler.program import validate_rotation


class Product:
    def __init__(self, b):
        self.b = b
        p = self.p = b.pipe
        self.name = b.cand["kernel_symbol"]
        self.replay_rows = replay_rows(b.cand, p)
        self.bm, self.bn, self.bk = p["block_mnk"]
        self.wm, self.wn = p["wave_grid_mn"]
        self.m, self.n = p["wave_repeat_mn"]
        self.slices = self.bk // 16
        self.batch = p["tiles_per_round"]
        self.waves = self.wm * self.wn
        require(
            all(type(v) is int and v > 0 for v in (self.wm, self.wn, self.m, self.n))
            and self.waves == p["waves_per_tg"]
            and (self.bm, self.bn) == (16 * self.wm * self.m, 16 * self.wn * self.n)
            and self.bk > 0 and self.bk % 16 == 0,
            "product wave geometry drift",
        )
        self.threads = 32 * self.waves
        self.pre_shuffle = p.get("pre_shuffle", "")
        # The device gets the frozen policy from IR, the host from its ABI tag.
        # Reject mismatches before either backend can generate a kernel.
        suffix = f"_pack{self.pre_shuffle}{self.bk}_"
        require(
            self.pre_shuffle in ("", "A", "B", "AB")
            and self.name.count("_pack") == int(bool(self.pre_shuffle))
            and (not self.pre_shuffle or suffix in self.name),
            "product input packing drift",
        )
        self.chunks = self.bk // 8
        self.factor = max(1, 8 // self.chunks)
        self.rows = dict(A=self.bm, B=self.bn)
        self.rings = p["rings"]
        self.depths = p["fragment_depths"]
        self.prime = p["phases"]["prologue"]
        self.core = p["phases"]["coreloop"]
        self.period = self.batch
        self.base = {}
        self.packs = {}
        self.lds = 0
        self.frag = {}
        self.pools = decode(p.get("fragment_pools", ()))
        self.copy = {}
        self.layout = p["resources"].get("operand_layout")
        self.pair_axis = p.get("lds_pair_axis")
        if self.pair_axis is not None:
            require(
                self.layout
                and self.pair_axis in ("A", "B")
                and self.pair_axis in self.rings
                and not (self.wm * self.wn) % 2
                and not (self.m if self.pair_axis == "A" else self.n) % 2,
                "invalid LDS wave pair axis",
            )
        self.gaps = []
        reg = 0

        def align(index):
            nonlocal reg
            if self.layout:
                mod = self.layout["modulus"]
                pad = (self.layout["relative"][index] - reg) % mod
                self.gaps.extend(range(reg, reg + pad))
                reg += pad

        for side in "AB":
            align("AB".index(side))
            if side in self.pools:
                pool = self.pools[side]
                self.frag[side, None] = reg
                reg += 8 * pool.size
                self.period = lcm(self.period, pool.period(self.slices))
            else:
                for j, d in enumerate(self.depths[side]):
                    self.frag[side, j] = reg
                    reg += 8 * d
                    self.period = lcm(self.period, d // gcd(self.slices, d))
            if side in self.rings:
                r = self.rings[side]
                self.period = lcm(self.period, r["copy"], r["lds"])
                self.base[side] = self.lds
                self.lds += self.rows[side] * self.chunks * r["lds"]
                self.packs[side] = (
                    self.rows[side] * self.chunks + self.threads - 1
                ) // self.threads
                self.copy[side] = reg
                reg += 4 * self.packs[side] * r["copy"]
        align(2)
        self.data = reg
        self.lds *= 16
        self.wide = "writeback" in p
        self.permute_copy = p.get("writeback", {}).get("b_permute_at") == "global_copy"
        self.n16 = (p.get("writeback") or {}).get("n_permutation") == 16
        require(p.get("writeback") == b.cand.get("writeback"), "writeback handoff drift")
        if self.wide:
            from gemm_pipeline import replay_writeback

            require(isinstance(p["writeback"], dict), "invalid writeback descriptor")
            width = p["writeback"].get("width_B")
            require(type(width) is int and width in (4, 8, 16)
                    and p["writeback"] == replay_writeback(p, p["writeback"])
                    and "epilogue_choices" not in b.cand
                    and p["launch_contract"]["ld_multiple"] == [8, 8, width // 4],
                    "invalid vector writeback contract")
            if self.n16:
                require(width == 16 and p["writeback"]["layout"] == "compact",
                        "N16 requires compact B128 C transfer")
            self.lds = max(self.lds, p["writeback"]["scratch_B"])
            require(self.lds <= 65536, "writeback exceeds workgroup LDS capacity")
        self.acc_count = 8 * self.m * self.n
        require(
            reg - len(self.gaps) + self.acc_count
            == p["resources"]["vgpr_slot_allocation"],
            "physical product allocation drift",
        )
        require(
            self.lds == b.cand["lds"]
            and self.threads == b.cand["threads"]
            and p["grid"] == b.cand["grid"],
            "product launch drift",
        )
        # Locate the beginning of each TileK from translated issue IDs. The
        # number of MAC groups may change between successive physical tiles.
        tag, off, sub = self.core[0]["id"]
        cuts = [
            i
            for i, x in enumerate(self.core)
            if x["id"][0] == tag and x["id"][2] == sub
        ]
        require(
            [self.core[i]["id"][1] for i in cuts] == list(range(off, off + self.batch)),
            "ambiguous product phases",
        )
        self.steps = [self.core[i:j] for i, j in zip(cuts, cuts[1:] + [len(self.core)])]
        for i, steps in enumerate(self.steps):
            require(all(step["id"][1] >= i for step in steps), "backward product event")
            require(
                sum(step.get("count", 0) for step in steps if step["op"] == "wmma")
                == self.slices * self.m * self.n,
                "incomplete product phase",
            )
        if self.layout:
            layout = self.layout
            require(
                layout["mode"] == 2
                and layout["isa"] == p["instruction"].split()[0]
                and len(self.gaps) == layout["holes"]
                and min(self.gaps, default=8) >= 8,
                "operand phase contract",
            )
            for side, residue in zip("AB", layout["relative"]):
                banks = (
                    [(None, self.pools[side].size)]
                    if side in self.pools
                    else enumerate(self.depths[side])
                )
                for j, d in banks:
                    for i in range(d):
                        require(
                            (self.frag[side, j] + 8 * i) % layout["modulus"] == residue,
                            "fragment placement drift",
                        )
            require(
                all(
                    (reg + i) % layout["modulus"] == layout["relative"][2]
                    for i in range(0, self.acc_count, 8)
                ),
                "accumulator placement drift",
            )
        self.audit()

    def audit(self):
        if self.layout and "global_periods" in self.layout:
            periods = self.layout["global_periods"]
            require(
                isinstance(periods, dict)
                and periods
                and periods.keys() <= self.rings.keys(),
                "invalid global address sides",
            )
            saved = steps = 0
            for side, owners in periods.items():
                self.global_address(side, 0)
                saved += self.packs[side] - owners
                steps += (self.packs[side] - 1) // owners
            require(
                saved == self.layout["global_saved"]
                and 2 * steps == self.layout["global_scalar_ops"],
                "global address resource drift",
            )
        for x in self.rings:
            rows = self.rows[x]
            # Every remainder is a whole number of wave32 copies. The final
            # producer group can consequently gate EXEC once per wave.
            require(rows * self.chunks % 32 == 0, "partial wave copy")
            values = {
                k * rows + pack_row(row, k, rows, self.chunks)
                for row in range(rows)
                for k in range(self.chunks)
            }
            require(values == set(range(rows * self.chunks)), "LDS swizzle alias")
        cells = set()
        for tid in range(self.threads):
            wave, lane = divmod(tid, 32)
            a, b = divmod(wave, self.wn)
            row_flip = wave % 2 if self.pair_axis == "A" else 0
            col_flip = wave % 2 if self.pair_axis == "B" else 0
            for i in range(8 * self.m):
                for j in range(self.n):
                    if self.n16:
                        # Accumulator e belongs to physical B column 2*e + half.
                        # The B consumer maps this to e + 8*half.
                        cells.add((16 * (a*self.m + (i//8 ^ row_flip)) + lane%16,
                                   16 * (b*self.n + (j ^ col_flip)) + 8*(lane//16) + i%8))
                        continue
                    cells.add(
                        (
                            16 * a * self.m + 2 * (i ^ (row_flip * 8)) + lane // 16,
                            16 * (b * self.n + (j ^ col_flip)) + lane % 16,
                        )
                    )
        require(
            len(cells) == self.bm * self.bn
            and max(cells) == (self.bm - 1, self.bn - 1),
            "output coverage",
        )

    def global_address(self, side, pack):
        """Return the vector owner and cumulative whole-row SGPR translation."""
        if side not in (self.layout or {}).get("global_periods", {}):
            return pack, 0
        period = self.layout["global_periods"][side]
        require(
            type(period) is int
            and period > 0
            and (period * self.threads) % self.chunks == 0,
            "invalid global period",
        )
        require(
            self.rows[side] * self.chunks % self.threads == 0
            and period < self.packs[side],
            "invalid translated panel",
        )
        owner = pack % period
        delta, tail = divmod((pack - owner) * self.threads, self.chunks)
        require(not tail and delta < self.rows[side], "invalid global row translation")
        if side == "B" and self.permute_copy:
            require(delta % 16 == 0, "N16 global translation splits a permutation group")
        return owner, delta

    def store_address(self, side, pack):
        """Return address owner and the row displacement in 16-byte packs."""
        period = (self.layout or {}).get("store_period")
        if period is None:
            return pack, 0
        require(type(period) is int and period > 0, "invalid LDS store period")
        owner = pack % period
        delta, tail = divmod((pack - owner) * self.threads, self.chunks)
        require(not tail and not delta % 8, "invalid LDS row translation")
        require(delta < self.rows[side], "LDS store translation exceeds panel")
        return owner, delta

    def slot(self, side, j, q, sub):
        at = q * self.slices + sub
        if side in self.pools:
            return self.frag[side, None] + 8 * self.pools[side].slot(at, j)
        return self.frag[side, j] + 8 * (at % self.depths[side][j])

    def copy_slot(self, x, q):
        return self.copy[x] + 4 * self.packs[x] * (q % self.rings[x]["copy"])

    def lds_slot(self, x, q):
        return self.base[x] + self.rows[x] * self.chunks * (q % self.rings[x]["lds"])


def admit(b):
    p = b.pipe
    if (
        p["problem"]["dtype"] != "fp16"
        or p["problem"]["layout"] != "rcr"
        or p["launch_contract"]["shape"] != "full_tiles"
        or ("writeback" not in p and p["launch_contract"]["ld_multiple"] != [8, 8, 1])
        or p["lds_pad"]
        or p["sub_k"] != 16
        or p["copy_pack_bytes"] != 16
        or p["lds_layout"] != ("xor16" if p["rings"] else "none")
    ):
        raise Unsupported(
            "product lowering requires full FP16 RCR tiles with contiguous K packs"
        )
    verify(p)
    validate_rotation(p)
    r = Product(b)
    # A short native K may already have clipped the frozen prime. Such an IR
    # cannot be reused for larger K without rebuilding the missing operations.
    lead = max(map(max, p["schedule"]["structure"]["leads"]))
    if p["tiles"] < max(p["prefetch_tiles"], (lead + r.slices - 1) // r.slices):
        raise Unsupported("clipped prime does not cover the full_tiles ABI")
    return b


def render(b, ext):
    r = Product(b)
    if ext == "hip":
        from S2_hip.product import render_hip

        return render_hip(r)
    require(ext == "s", "unknown product output")
    from S3_asm.product_isa import assembly
    from asm_opt.depctr import protect

    from S3_asm.product_queue import full_waves, verify_queue

    source = protect(assembly(r))
    if full_waves(r):
        verify_queue(source)
    return source


def layout(b, hip, asm):
    r = Product(admit(b))
    require(hip == render(b, "hip") and asm == render(b, "s"), "product source drift")
    return dict(
        outputs=r.bm * r.bn,
        abi_args=9,
        waves_per_tg=r.waves,
        **({"writeback": r.p["writeback"]} if r.wide else {}),
        **({"pre_shuffle": r.pre_shuffle} if r.pre_shuffle else {}),
        lds_bytes=r.lds,
        fragment_depths=r.depths,
        **({"fragment_pools": r.p["fragment_pools"]} if r.pools else {}),
        staged=r.p["staged"],
        **({"lds_pair_axis": r.pair_axis} if r.pair_axis else {}),
        period=r.period,
        rings=r.rings,
    )
