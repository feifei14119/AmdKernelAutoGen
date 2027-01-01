from .read_pressure import cases, generate, prefixes, summarize


def test_bounds_and_clock_order():
    for prefix, panel in [(False, cases), (True, prefixes)]:
        blocks = generate(4, 2, prefix).split('asm volatile(')[1:]
        for block, (kind,width,stride,n) in zip(blocks,panel(),strict=True):
            assert 16 + n*width//4 <= 240 and n <= 63
            ds = kind == 'ds'
            assert block.count('_load_b') == n
            end = block.index('s_getreg_b32 %1')
            drain = block.index('s_waitcnt lgkmcnt' if ds else 's_waitcnt vmcnt')
            assert block.rindex('_load_b') < min(end, drain)
            assert (end < drain) == prefix
            step = 64 if ds else width if kind=='scatter' else 32*width
            assert 31*stride+(n-1)*step+width <= (8192 if ds else 32768)


def test_pressure_index():
    row = dict(gaps=[1,1,3,1,7],completion=45,wait=8,span=47)
    assert summarize([row])['first_break'] == 3
    assert summarize([row])['first_over_four'] == 5
    assert summarize([dict(row,gaps=[1]*62)])['first_break'] is None
