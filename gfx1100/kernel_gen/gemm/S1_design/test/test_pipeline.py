import unittest

from gemm_pipeline import vgpr_thread_groups


def program(dtype, waves):
    return dict(
        vgpr_thread_groups=vgpr_thread_groups(
            dict(
                problem=dict(dtype=dtype),
                wave_mn=[16, 16] if waves == 2 else [4, 8],
                wave_repeat_mn=[1, 1],
                block_mnk=[32, 16, 32],
                waves_per_tg=waves,
                copy_slots=waves - 1,
                copy_pack_bytes=16,
                staged="AB" if waves == 2 else "",
            )
        )
    )


class PipelineTests(unittest.TestCase):
    def test_register_slots_for_uneven_int8_copies(self):
        data = program("int8", 2)
        groups = data["vgpr_thread_groups"]
        # The TG has 64 threads. A has 64 packs of 16 B, B has only 32.
        self.assertEqual([g["thread_range"] for g in groups], [[0, 32], [32, 64]])
        for group, b_regs in zip(groups, [4, 0]):
            self.assertEqual(
                group["vgpr_per_slot"],
                {
                    "V_D": 8,
                    "Vfrag_A": 4,
                    "Vfrag_B": 4,
                    "Vcopy_A": 4,
                    "Vcopy_B": b_regs,
                },
            )

    def test_direct_scalar_register_slots(self):
        data = program("fp32", 1)
        self.assertEqual(
            data["vgpr_thread_groups"],
            [
                {"thread_range": [0, 32], "vgpr_per_slot": {"V_D": 1, "Vfrag_A": 1, "Vfrag_B": 1}},
            ],
        )
