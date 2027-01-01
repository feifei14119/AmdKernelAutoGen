"""Register release_slot as a replayable permutation."""

from asm_opt.micro import release_slot
from .order_adapter import OrderAdapter

_adapter = OrderAdapter("release_slot", release_slot, "va_window")
context = _adapter.context
variants = _adapter.variants
proposals = _adapter.proposals
assemble = _adapter.assemble
