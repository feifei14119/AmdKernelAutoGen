"""Register barrier_slot as a replayable permutation."""

from asm_opt.micro import barrier_slot
from .order_adapter import OrderAdapter

_adapter = OrderAdapter("barrier_slot", barrier_slot)
context = _adapter.context
variants = _adapter.variants
proposals = _adapter.proposals
assemble = _adapter.assemble
