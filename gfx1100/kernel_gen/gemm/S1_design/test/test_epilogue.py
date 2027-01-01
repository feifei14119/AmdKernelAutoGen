"""Check evidence for output mechanisms independently of physical ISA scheduling."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from knowledge_review import ROOT, prepare, review


def candidate(m, n, layout="rcr"):
    return dict(problem=dict(layout=layout, m=m, n=n, k=64, ld=[64, 64, n]),
                assessment={}, symbol="example",
                frozen_ir=dict(block_mnk=[32, 32, 16], wave_mn=[16, 32], wave_repeat_mn=[1, 2],
                               waves_per_tg=2, staged="B", tiles=4, grid_mn=[1, 1], grid=1,
                               wave_grid_mn=[2, 1], lds_layout="xor16", schedule=dict(structure={}),
                               resources=dict(lds_bytes=512, vgpr_est=64), prefetch_tiles=1,
                               copy_slots=1, fragment_sets=1, tiles_per_round=1, instruction="matrix",
                               phases=dict(coreloop=[], epilogue=[dict(access=dict(width_B=4,
                                                                                  payload_B=4096))])))


class Epilogue(unittest.TestCase):
    def setUp(self):
        self.plan = dict(knowledge_manifest=prepare(), constraints={}, abi=[], automatic=dict(coverage={}),
                         profile=dict(wgp=8, lds_per_block=65536))

    def test_output_ownership_and_edge_remainders(self):
        result = review(candidate(31, 27), self.plan)
        self.assertEqual(set(result), set(self.plan["knowledge_manifest"]["strategies"]))
        self.assertEqual(result["edge_output"]["evidence"]["remainder"], [31, 27])
        self.assertEqual(result["direct_output"]["evidence"]["payload_B"], 4096)
        self.assertFalse(result["output_permutation"]["applicable"])
        aligned = review(candidate(32, 32), self.plan)
        self.assertEqual(aligned["vector_output"]["evidence"]["width_B"], [8, 16])
        self.assertEqual(aligned["output_permutation"]["evidence"]["columns_per_lane"], [2])
        self.assertEqual(aligned["lane_exchange"]["evidence"]["groups"][0]["lanes"], 2)
        self.plan["profile"]["lds_per_block"] = 1536
        striped = review(candidate(32, 32), self.plan)["lds_output"]
        self.assertEqual(striped["evidence"]["minimum_passes"], 3)
        self.assertEqual(striped["evidence"]["additional_lds_traffic_B"], 8192)
        self.plan["profile"]["lds_per_block"] = 512
        self.assertFalse(review(candidate(32, 32), self.plan)["lds_output"]["applicable"])
        self.assertEqual(result["lds_output"]["evidence"]["full_tile_bytes"], 4096)
        other = review(candidate(32, 32, "rcc"), self.plan)
        for key in ("edge_output", "lane_exchange", "output_permutation"):
            self.assertFalse(other[key]["applicable"])

    def test_distinguish_disabled_unmodeled_rejected_and_frozen(self):
        row = candidate(32, 32)
        current = review(row, self.plan)
        for key in ("pre_shuffle_B", "instruction_prefetch", "wave_pair_lds"):
            self.assertEqual(current[key]["status"], "disabled")
        for key in ("gl2_prefetch", "page_table_prefetch"):
            self.assertEqual(current[key]["status"], "gap")
        self.plan["constraints"]["wave_pair_lds"] = True
        row["assessment"]["wave_pair_lds"] = "VGPR"
        failed = review(row, self.plan)["wave_pair_lds"]
        self.assertEqual((failed["status"], failed["reason"]), ("rejected", "VGPR"))
        row["frozen_ir"].update(lds_pair_axis="B", inst_prefetch_distance=2, pre_shuffle="A")
        row["assessment"]["wave_pair_lds"] = "B"
        after = review(row, self.plan)
        for key in ("pre_shuffle_A", "instruction_prefetch", "wave_pair_lds"):
            self.assertEqual(after[key]["status"], "represented")

    def test_absent_knowledge_and_incomplete_controls_block_design(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = shutil.copytree(ROOT, Path(tmp) / "knowledge")
            catalog = root / "strategies.json"
            for key in ("controls", "strategies"):
                data = json.loads((ROOT / catalog.name).read_text())
                if key == "controls":
                    del data[key]["pre_shuffle"]["AB"]
                else:
                    data[key]["direct_output"][1] = "missing"
                catalog.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "Knowledge"):
                    prepare(root)
            data = json.loads((ROOT / catalog.name).read_text())
            data["controls"]["output"]["lds_widths_B"].remove(8)
            catalog.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "Knowledge"):
                prepare(root)
            shutil.copy(ROOT / catalog.name, catalog)
            (root / "layout.md").unlink()
            with self.assertRaisesRegex(ValueError, "Knowledge"):
                prepare(root)
