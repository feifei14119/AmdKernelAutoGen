import pytest
from .matrix_service import source, reference, ISA, BF, PANEL, analyze


@pytest.mark.parametrize('waves',[1,2,4])
def test_service(waves):
    s=source(waves)
    for isa in (ISA,BF):
        assert s.count(isa)==16*len(PANEL)
        r=reference(isa,waves)
        assert r['service']==pytest.approx(32,abs=.25)
        assert r['status']=='diagnostic_only'


def test_reject():
    with pytest.raises(ValueError):
        source(8)
    with pytest.raises(ValueError):
        analyze(['gfx1100 0000:03:00.0 4 70','64 0 100 0'],4)
    with pytest.raises(ValueError):
        reference('other',4)
