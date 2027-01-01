"""CPU regression for the complete-ring and per-batch delay contract."""
from pathlib import Path
import re

from S6_bench.external import fixed


def test_minimal_complete_rotation():
    for cap in range(1, 258):
        spec = fixed.rotation([16, 32, 64], "fp16", cap)
        assert spec["ring"] == cap
        assert spec["warm"] == ((128 + cap - 1) // cap) * cap


def test_fixed_delay_precedes_input_reset_not_each_dispatch():
    source = (Path(fixed.__file__).with_name("fixed.cpp")).read_text()
    loop = source[source.index("progress.round=r;"):source.index("hipEventRecord(end,s)")]
    assert re.findall(r"usleep\s*\((.*?)\)", loop) == ["5000"]
    assert loop.index("usleep") < loop.index("reset();") < loop.index("hipGraphLaunch")
