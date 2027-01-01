"""Diagnostic gfx11 SQTT time reconstruction. No execution-duration inference.

Token format reference: AMD ROCm/rocm-systems 2a2c557f7bbce28e0430add6a742c05a2129bdc0
projects/rocprof-trace-decoder/source/{gfx10,gfx11}/*token.{cpp,h}, gfx11parser.h.
The 17-cycle padding hypothesis is local, not an AMD timing specification.
"""
from bisect import bisect_right
from collections import defaultdict
import json

from .common import require, sha

# Low-bit prefixes grouped by prefix width. Each entry is (length, time offset, bits).
def _formats():
    table = {}
    for bits, fields in (
        (3, {2:(20,4,3), 3:(12,3,3)}),
        (4, {0:(4,0,0), 8:(8,4,4), 9:(64,4,3), 13:(12,4,3)}),
        (5, {4:(24,5,3), 20:(24,5,3), 12:(32,5,2), 28:(48,5,2),
             5:(20,5,3), 21:(20,5,3), 6:(52,5,3), 22:(28,5,3)}),
        (7, {33:(64,8,3), 49:(48,7,2), 81:(24,7,9), 113:(64,7,3),
             1:(48,12,36), 17:(64,0,0)}),
        (8, {97:(24,8,3), 225:(32,8,3)}),
    ):
        for prefix, spec in fields.items():
            for byte in range(prefix, 256, 1 << bits):
                table[byte] = (prefix, *spec)
    return table


FORMATS = _formats()


def unpack(data):
    """Return times of tentative gaps and token evidence at each original tick."""
    require(len(data) >= 32 and len(data)%32 == 0 and
            int.from_bytes(data[:2], 'little') & 8191 == (3 << 7 | 17), "expected gfx11 SQTT")
    gaps = []
    tokens = defaultdict(list)
    pos = tick = end = 0
    while pos < len(data)*8:
        byte = pos//8
        word = int.from_bytes(data[byte:byte+9], "little") >> (pos%8)
        spec = FORMATS.get(word & 255)
        require(spec is not None, "unknown SQTT token")
        tag, width, shift, bits = spec
        start = pos
        pos += width
        require(pos <= len(data)*8, "truncated SQTT")
        if tag == 0:
            continue
        padding = start-end
        end = pos
        if tag == 1:
            if word & 512:
                if start % 256 == 0 and padding > 4:
                    gaps.append(tick+1)
                continue
            require(not word & 256, "packet loss")
        tick += ((word >> shift) & ((1 << bits)-1)) + (4 if tag == 8 else 0)
        if start % 256 == 0 and padding > 4:
            gaps.append(tick)
        if tag == 3:
            tokens[tick].append(("VALU_INST", word >> 7 & 31))
        elif tag == 2:
            tokens[tick].append((f"INST_{word >> 13 & 127}", word >> 8 & 31))
        elif tag == 13:
            tokens[tick].append(("IMM_ONE", word >> 7 & 31))
        elif tag == 4:
            for slot in range(16):
                if word & (256 << slot):
                    tokens[tick].append(("IMMEDIATE", slot))
    return gaps, tokens


def mapped(tick, gaps):
    return tick + 17*bisect_right(gaps, tick)


def audit(path):
    """Match by dispatch, agent, SE, slot and original issue tick."""
    folder = path.parent
    data = json.loads(path.read_text())
    rows = data["wave"]["instructions"]
    require(len(rows) == data["num_stitched"] == data["num_insts"], "incomplete ATT")
    se = int(path.name.split("_")[0][2:])
    agent, dispatch = folder.name.split("agent_")[1].split("_dispatch_")
    raw, = folder.parent.glob(f"*/*_{agent}_shader_engine_{se}_{dispatch}.att")
    code = json.loads((folder/"code.json").read_text())["code"]
    gaps, tokens = unpack(raw.read_bytes())
    slot = data["wave"]["slot"]
    # Compare the entire wave on each clock. Never mix clocks per event.
    corrected = {mapped(t, gaps): events for t, events in tokens.items()}
    candidates = [(False, tokens, defaultdict(int)), (True, corrected, defaultdict(int))]
    for t, _, stall, _, i in rows:
        op = code[i][0].strip()
        if op.startswith("v_wmma_"):
            allowed = {"VALU_INST", "INST_108", "INST_109"}
        elif op.startswith("s_waitcnt"):
            allowed = {"IMM_ONE", "IMMEDIATE"}
        else:
            continue
        valid = []
        for patched, index, counts in candidates:
            hits = [k for k, s in index.get(t+stall, ()) if k in allowed and s == slot]
            if len(hits) == 1:
                counts[hits[0]] += 1
                valid.append((patched, index, counts))
        require(valid, f"ambiguous raw token at {t+stall} {op}")
        candidates = valid
    require(not gaps or len(candidates) == 1, "ambiguous ATT clock")
    patched, _, counts = candidates[0]
    require(counts, "no matched instructions")
    return dict(gaps=[] if patched else gaps, matched=dict(counts), raw_sha256=sha(raw),
                clock_source="decoder_corrected" if patched else "raw_tokens")


def clock_windows(path):
    """Replay a single complete interval delimited by two shader clock reads."""
    records = audit(path)
    instructions = json.loads(path.read_text())["wave"]["instructions"]
    code = json.loads((path.parent/"code.json").read_text())["code"]
    left, right = [t+stall for t, _, stall, _, i in instructions
                   if "HW_REG_SHADER_CYCLES" in code[i][0]]
    require(right > left, "invalid clock interval")
    gaps = records.pop("gaps")
    return dict(wave=path.stem, raw_ticks=right-left,
                estimated_sclk=mapped(right,gaps)-mapped(left,gaps), **records)
