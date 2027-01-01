"""Product instruction supply on gfx1100, independent of operand prefetch."""

import re

from asm_opt.core import require
from asm_opt.depctr import MODE2


OP = "s_set_inst_prefetch_distance"
# Keep padding outside the function and mark it as data. The instruction map
# used by the scheduler and dual-clock build must end at the real S_ENDPGM.
_GUARD = """.type gfx11_fetch_guard,@object
gfx11_fetch_guard:
.fill 64, 4, 0xbf9f0000
.p2alignl 7, 0xbf9f0000
.size gfx11_fetch_guard, .-gfx11_fetch_guard
"""


def _check(distance):
    require(type(distance) is int and 1 <= distance <= 3, "invalid instruction prefetch distance")


def apply(source, distance):
    """Preserve the unspecialized baseline exactly when no mode is requested."""
    if distance is None:
        return source
    _check(distance)
    entry = f"    {MODE2}\n"
    boundary = '.section .rodata,"a",@progbits\n'
    require(
        source.count(entry) == source.count(boundary) == 1
        and OP not in source
        and "gfx11_fetch_guard" not in source,
        "unexpected instruction prefetch template",
    )
    return source.replace(entry, entry + f"    {OP} {distance}\n").replace(
        boundary, _GUARD + boundary
    )


def source_distance(source):
    """Accept exactly one literal, nonreserved setting following Mode 2."""
    if OP not in source:
        return None
    fields = re.findall(rf"(?m)^[ \t]*{OP}[ \t]+([1-3])[ \t]*$", source)
    require(
        len(fields) == source.count(OP) == 1
        and re.search(rf"{re.escape(MODE2)}\n[ \t]*{OP} ", source),
        "invalid instruction prefetch setup",
    )
    return int(fields[0])


def verify_image(image, distance):
    """Check final single-entry .text bytes, including the unexecuted guard."""
    _check(distance)
    require(
        image[:8] == bytes.fromhex("1a0880b9 02000000")
        and image[8:12] == (0xBF840000 | distance).to_bytes(4, "little"),
        "instruction prefetch entry drift",
    )
    # The guard extends through the next 128-byte SQC line boundary after
    # 256 bytes of S_CODE_END, even when timing instrumentation moves the end.
    end = image.rfind(bytes.fromhex("0000b0bf"))
    size = len(image) - (end + 4)
    require(
        end >= 12 and end % 4 == 0 and len(image) % 128 == 0
        and 256 <= size < 384
        and image[end + 4:] == bytes.fromhex("00009fbf") * (size // 4),
        "invalid instruction prefetch guard",
    )
