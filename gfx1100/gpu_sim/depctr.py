"""GFX11 Shader Programming Guide §§3.4.8, 4.3.6, 5.4.1.3."""

import re

MODE2 = "s_setreg_imm32_b32 hwreg(26, 0, 2), 2"
DRAIN = "s_waitcnt_depctr depctr_va_vdst(0)"


def mode(text):
    m = re.fullmatch(
        r"s_setreg_imm32_b32\s+hwreg\(\s*26\s*,\s*0\s*,\s*2\s*\)\s*,\s*(0|2)",
        text.strip(),
    )
    if not m:
        raise ValueError("unsupported scheduling mode or HW register write: " + text)
    return int(m[1])


def vdst(text):
    """Decode only VA_VDST. Other active counters need their own timing model."""
    if len(text.split()) < 2:
        raise ValueError("missing DEPCTR operand")
    value = text.split(None, 1)[1].strip()
    field = re.fullmatch(r"depctr_va_vdst\((\d+)\)", value)
    if field and int(field[1]) <= 15:
        return int(field[1])
    if re.fullmatch(r"0x[0-9a-fA-F]+|\d+", value):
        imm = int(value, 0)
        if imm <= 65535:
            return imm >> 12
    raise ValueError("unsupported depctr: " + text)


def wait_limit(text):
    limit = vdst(text)
    value = text.split(None, 1)[1].strip()
    if not value.startswith("depctr_") and int(value, 0) & 0xFFF != 0xF9F:
        raise ValueError("unmodeled DEPCTR fields: " + text)
    return limit
