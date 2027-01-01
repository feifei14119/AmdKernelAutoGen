"""GFX11 Shader Programming Guide sections 4.7.5 and 5.3.1.5.
Only regular indexed LDS reads count towards an ordered LGKM suffix.
"""

from .ordered_loads import OrderedLoads

_policy = OrderedLoads("lgkm")
FULL = _policy.FULL
prove = _policy.prove
prove_split = _policy.prove_split
variants = _policy.variants
split_variants = _policy.split_variants
replay = _policy.replay
check_binary = _policy.check_binary
