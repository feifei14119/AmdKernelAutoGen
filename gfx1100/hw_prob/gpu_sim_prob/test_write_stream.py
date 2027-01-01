from .traffic import cases, body, kernel, summary, ROOT
import json


def test_panel():
    raw = json.loads((ROOT / "calibration/write_stream.json").read_text())
    for c, row in zip(cases("write_stream"), raw["rows"], strict=True):
        assert c == row["spec"]
        assert summary(row["points"], c["lo"])[1] == row["stable"]
        assert c["span"] * c["waves"] <= c["stride"] <= c["size"]
        assert c["size"] % c["stride"] == 0
        ops = body(c)
        assert sum(x.startswith("global_store_b" + str(c["width"]*8)) for x in ops) == c["n"]
        assert ops.count("s_waitcnt_vscnt null, 0") == 1
        assert ("ds_load_b32" in kernel(0,c)) == (c["mix"] != "none")
        assert (c["waves"] in (2,6)) == (c["split"] == "holdout")
