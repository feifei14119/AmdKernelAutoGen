"""GFX11 Shader Programming Guide sections 2.4 and 5.3.1.3.
Regular GLOBAL loads retire in load order for both MEM_ORDERED settings.
Samples are never included, even if counter decrements are ordered.
"""

from .ordered_loads import OrderedLoads

_policy = OrderedLoads("vm")
FULL = _policy.FULL
prove = _policy.prove
prove_split = _policy.prove_split
variants = _policy.variants
split_variants = _policy.split_variants
replay = _policy.replay
check_binary = _policy.check_binary
