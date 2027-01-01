import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from asm_opt.frontend import parse
from asm_opt.micro.flat import materialize


class Flat(unittest.TestCase):
    def test_roundtrip_and_receipts(self):
        p = parse(r"""
.macro update r
    v_add_nc_u32 v[\r], v[\r], 1
.endm
.loop:
    .irp r,1,2
        update \r
    .endr
    s_cbranch_scc1 .loop
""")
        with TemporaryDirectory() as d:
            args = (Path(d), p, [1, 0, 2], [{}, {}, {}])
            flat = materialize(*args)
            self.assertNotIn(".macro", flat.source)
            self.assertEqual(flat.labels, p.labels)
            self.assertEqual(flat.render([1, 0, 2]), p.render([1, 0, 2]))
            materialize(*args, audit=True)
            for file in ("instructions.json", "kernel.flat.s"):
                (Path(d) / file).write_text("{}")
                with self.assertRaises(ValueError):
                    materialize(*args, audit=True)
                materialize(*args)
