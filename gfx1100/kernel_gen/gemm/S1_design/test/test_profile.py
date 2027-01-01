import json
import unittest

from gemm_costs import PROFILE
from hardware import PROFILE_PATH, resolve_profile


class ProfileTests(unittest.TestCase):
    def test_invalid_bandwidth_cannot_enter_ranking(self):
        record = json.loads(PROFILE_PATH.read_text())
        record["captures"]["lds"]["samples"]["chip"]["gbps"] = 0
        with self.assertRaisesRegex(ValueError, r"CHIP\.gbps"):
            resolve_profile(record)

    def test_legacy_lds_capture_replays_the_same_cost_inputs(self):
        record = json.loads(PROFILE_PATH.read_text())
        legacy = {
            "base": record["base"],
            "profile_version": 1,
            "captures": {"lds": record["captures"]["lds"]},
        }
        before = resolve_profile(legacy)
        after = resolve_profile(record)
        self.assertEqual(before["dispatch_us"], PROFILE["dispatch_us"])
        samples = record["captures"]["dispatch"]["samples"]["rows"][1]["process_medians"]
        self.assertEqual(after["dispatch_us"], sorted(samples)[4])
        for key in PROFILE.keys() - {"sources", "dispatch_us"}:
            self.assertEqual(before[key], after[key])
        self.assertNotIn("gl1_read_GBs", before)
        self.assertEqual(after["gl1_read_GBs"], record["captures"]["gl1"]["samples"]["bw"]["gbps"])
