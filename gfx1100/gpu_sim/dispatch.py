"""Falsifiable read admission hypotheses. Timing inputs belong to the profile."""

from dataclasses import dataclass


@dataclass
class ReadIngress:
    # Effective issue-side reservation, independent of actual bank service and
    # return latency. One request can be accepted ahead of vector handoff.
    service: int = 2
    capacity: int = 128  # bytes per lane of an unbroken request train
    next_slot: float = 0
    payload: int = 0
    decoupled: bool = False

    def reserve(self, edge, width):
        self.payload += width
        self.next_slot = max(self.next_slot, edge) + self.service
        if self.payload > self.capacity:
            # Competing hypothesis: pressure breaks the persistent lockstep
            # between SIMD dispatchers. This is NOT an identified queue depth.
            self.decoupled = True

    def transition(self, unit):
        if unit == "lds_read":
            return 0
        gate = self.next_slot - 1 if self.payload and not self.decoupled and unit=="matrix" else 0
        self.payload = 0
        self.next_slot = 0
        return gate


def read_handoff(profile, unit, resident):
    """Mode 2 launch-to-compute hypothesis, in SCLK, not a retirement time.

    The independently measured reverse transition is visible behind short
    arithmetic and hidden behind long service. Keep the legacy reservation
    outside one resident wave per SIMD and for unmeasured write directions.
    """
    if unit in ("global_read", "lds_read") and resident <= profile["simds_per_wgp"]:
        return profile["assumptions"].get("hot_read", {}).get("read_to_vector", 0)
    return 0


def scalar_write_window(inst):
    """GFX11 Shader Programming Guide §5.4, wait states and Table 78.

    SA_SDST protects flat/texture operations, not ordinary indexed LDS.
    Return issue distance, including the cycle of the scalar operation.
    """
    if inst.unit != "scalar" or not any(r.startswith("s") and r[1:].isdigit() for r in inst.write):
        return 0
    # A 64-bit SGPR pair is one source, even when both dwords are read.
    from .isa import registers

    sources = [
        int(regs[0][1:]) for arg in inst.text.split(",")[1:]
        if (regs := registers(arg)) and regs[0].startswith("s")
    ]
    if not sources:
        return 1 + 8 - 2
    conflict = len(sources) >= 2 and sources[0] // 2 % 8 == sources[1] // 2 % 8
    return 1 + 8 + int(conflict)
