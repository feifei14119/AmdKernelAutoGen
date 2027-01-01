import json
from pathlib import Path

import pytest

from ttrace_tools import bindings, capture_command, decode, observations, parse_att_directory


def test_unpatched_capture(tmp_path):
    cmd = capture_command("rocprofv3", ["app", "--flag"], symbol="f.0", directory=tmp_path,
                          decoder=Path("/usr/lib"), simd=2, cu=3, first=1, last=5)
    assert cmd[cmd.index("--kernel-include-regex")+1] == r"^f\.0$"
    assert "--att-shader-engine-mask" not in cmd
    assert cmd[-4:] == [str(tmp_path), "--", "app", "--flag"]
    assert cmd[cmd.index("--att-library-path")+1] == "/usr/lib"


def test_offline_nonmatrix(tmp_path):
    (tmp_path / "code.json").write_text(json.dumps({"code": [["s_waitcnt vmcnt(0)", 0, 7, 0, 0, 8]]}))
    for n in (0, 1):
        record = dict(num_insts=1, num_stitched=n, wave=dict(
            begin=0, end=20, instructions=[[1, 0, 3, 1, 7]]))
        (tmp_path / f"se0_wv{n}.json").write_text(json.dumps(record))
    data = decode(tmp_path, [dict(pc=8, asm="s_waitcnt vmcnt(0)", id=0)])
    assert data["complete"] == 1 and data["rejected"] == {"partial_or_empty": 1}
    enc = [{"encoding": "abc"}]
    ev = observations(data, bindings(enc, enc, [0]), (0, 1), "co", "source")
    assert ev["sites"][0]["ticks"] == 3
    assert parse_att_directory(tmp_path)["wait_sites"][0]["stall_cycles"] == 3
    with pytest.raises(ValueError, match="unbound"):
        observations(decode(tmp_path), [0], (0, 1), "co", "source")
