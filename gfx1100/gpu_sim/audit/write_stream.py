"""Reproduce store service identification and score reserved wave/length pairs."""
import json
from statistics import median
from itertools import combinations
from ..profile import CALIBRATION, read, check
from ..stream_bounds import calibration
from ..write_service import project, identify


def replay():
    rows=read(CALIBRATION / "write_stream.json")["rows"]
    fit=calibration()
    rebuilt=identify([r for r in rows if r["spec"]["split"]=="train"])
    check(all(fit[k]==v for k,v in rebuilt.items()), "fit drift")
    test=[r for r in rows if r["spec"]["split"]=="holdout"]
    pairs=[]
    for row in test:
        a,_,b=row["points"]
        c=row["spec"]
        actual=median([(y-x)/(2*c["lo"]) for x,y in zip(a,b)])
        pairs.append((actual,project(c,fit),row["stable"]))
    def metrics(points):
        errors=[abs(v-p)/v for v,p,_ in points]
        ranked=[(v-w)*(p-q)>0 for (v,p,_),(w,q,_) in combinations(points,2)
                if max(v,w)>min(v,w)*1.05]
        return dict(count=len(points),median_abs_pct=100*median(errors),
                    max_abs_pct=100*max(errors),significant_pairs=len(ranked),
                    correct_order=sum(ranked))
    return dict(all=metrics(pairs),stable=metrics([r for r in pairs if r[2]]))


if __name__=="__main__":
    print(json.dumps(replay(),indent=2))
