"""Register va_window as a replayable permutation."""

from asm_opt.micro import va_window
from .order_adapter import OrderAdapter

_adapter = OrderAdapter("va_window", va_window, "va_window")
context = _adapter.context
variants = _adapter.variants
proposals = _adapter.proposals
assemble = _adapter.assemble
