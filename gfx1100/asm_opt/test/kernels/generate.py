"""Independent two-pointer wave32 validation fixtures."""

from pathlib import Path

HEADER = """.amdhsa_code_object_version 6
.text
.globl {name}
.type {name},@function
.p2align 8
{name}:
    s_setreg_imm32_b32 hwreg(26, 0, 2), 2
    s_load_b128 s[4:7], s[0:1], 0
    v_lshlrev_b32 v1, 2, v0
    s_lshl_b32 s8, s2, 9
    v_add_nc_u32 v2, s8, v1
    s_waitcnt lgkmcnt(0)
    s_waitcnt_depctr depctr_va_vdst(0)
    global_load_b32 v3, v2, s[4:5]
    v_mov_b32 v4, 3
    v_add_nc_u32 v5, 1, v0
    v_mov_b32 v6, 7
    v_add_nc_u32 v7, v4, v6
    s_waitcnt vmcnt(0)
"""
FOOTER = """    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v2, v8, s[6:7]
    s_waitcnt_vscnt null, 0
    s_endpgm
.Lend:
.size {name}, .Lend-{name}
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel {name}
    .amdhsa_group_segment_fixed_size 512
    .amdhsa_private_segment_fixed_size 0
    .amdhsa_kernarg_size 16
    .amdhsa_user_sgpr_kernarg_segment_ptr 1
    .amdhsa_system_sgpr_workgroup_id_x 1
    .amdhsa_system_vgpr_workitem_id 0
    .amdhsa_wavefront_size32 1
    .amdhsa_workgroup_processor_mode 1
    .amdhsa_next_free_vgpr 40
    .amdhsa_next_free_sgpr 16
    .amdhsa_reserve_vcc 0
.end_amdhsa_kernel
.amdgpu_metadata
---
amdhsa.version: [1, 2]
amdhsa.target: amdgcn-amd-amdhsa--gfx1100
amdhsa.kernels:
  - .args:
      - {{.value_kind: global_buffer, .offset: 0, .size: 8, .address_space: global}}
      - {{.value_kind: global_buffer, .offset: 8, .size: 8, .address_space: global}}
    .name: {name}
    .symbol: {name}.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 16
    .group_segment_fixed_size: 512
    .private_segment_fixed_size: 0
    .sgpr_count: 16
    .vgpr_count: 40
    .wavefront_size: 32
    .reqd_workgroup_size: [128, 1, 1]
    .max_flat_workgroup_size: 128
...
.end_amdgpu_metadata
"""
WMMA = """    .irp i,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
    v_mov_b32 v[\\i], 0x3c003c00
    .endr
    .irp i,32,33,34,35,36,37,38,39
    v_mov_b32 v[\\i], 0
    .endr
"""
MUL = "    v_wmma_f32_16x16x16_f16 v[32:39], v[16:23], v[24:31], v[32:39]\n"
END = """    s_waitcnt_depctr depctr_va_vdst(0)
    v_add_nc_u32 v8, v32, v3
"""
CASES = {
    "vector_add": """    v_add_nc_u32 v9, v3, v7
    v_add_nc_u32 v8, v9, v5
""",
    "vector_copy": "    v_mov_b32 v8, v3\n",
    "lds_transpose": """    ds_store_b32 v1, v3
    v_and_b32 v9, 15, v0
    v_lshrrev_b32 v10, 4, v0
    v_lshlrev_b32 v11, 3, v9
    v_add_nc_u32 v12, v11, v10
    v_lshlrev_b32 v13, 2, v12
    s_waitcnt lgkmcnt(0)
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b32 v8, v13
    s_waitcnt lgkmcnt(0)
""",
    "reduction": """    v_mov_b32 v8, v3
    .irp mask,4,8,16,32,64
    v_xor_b32 v9, \\mask, v1
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_bpermute_b32 v10, v9, v8
    s_waitcnt lgkmcnt(0)
    v_add_nc_u32 v8, v8, v10
    .endr
""",
    "wmma_basic": WMMA + MUL + END,
    "wmma_pipeline": WMMA + (MUL + "    v_add_f32 v9, v5, v6\n") * 4 + END,
}


def generate(root):
    root.mkdir(exist_ok=True, parents=True)
    for name, body in CASES.items():
        (root / (name + ".s")).write_text(
            HEADER.format(name=name) + body + FOOTER.format(name=name)
        )


if __name__ == "__main__":
    import sys

    generate(Path(sys.argv[1]))
