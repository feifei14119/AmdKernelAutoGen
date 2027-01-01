"""Identify drained wave32 store service. No execution or workload imports."""
from statistics import median
from .traffic_model import clocks
from .profile import check, digest


def identify(rows):
    train = list(clocks(rows))
    solo = [(c,v) for c,v in train if c["waves"] == 1 and c["mix"] == "none"
            and not c["shift"] and c["lanes"] == 32]
    slopes = [(v-u)/((c["n"]-d["n"])*c["width"]/4) for c,v in solo for d,u in solo
              if c["width"] == d["width"] and c["n"] > d["n"]]
    check({c["width"] for c,_ in solo} == {4,8,16} and slopes, "incomplete store data")
    line = median(slopes)
    base = median(v-line*c["n"]*c["width"]/4 for c,v in solo)
    # Measured mixed service after subtracting matched pure bursts.
    def key(c):
        return c["width"], c["waves"], c["n"], c["lanes"], c["shift"]
    plain = {key(c):v for c,v in train if c["mix"]=="none"}
    costs = {}
    for mode in ("overlap", "drain"):
        costs[mode] = median((v-plain[key(c)])/c["n"] for c,v in train
                             if c["mix"]==mode and key(c) in plain and c["n"]>1 and c["waves"]==1)
    # Throughput per WGP in saturated multi-wave streams. Do not include
    # partially active cache lines in this estimate.
    shared = median((v-base)/(c["n"]*c["waves"]*c["width"]/4) for c,v in train
                    if c["mix"]=="none" and c["waves"]>1 and not c["shift"]
                    and c["lanes"]==32 and c["n"]==max(d["n"] for d,_ in solo))
    check(min(line,base,shared,*costs.values())>0, "invalid service fit")
    return dict(base=base, spacing=line, shared=shared, mixed=costs,
                stable=len(train), training=len(rows), digest=digest(rows))


def sectors(addresses, width, size):
    return len({line for a in addresses for line in range(a//size,(a+width-1)//size+1)})


def project(c, fit):
    # Average transactions over wave start alignments. Only the first
    # request needs the full acknowledgement latency.
    width=c["width"]
    wave_lines=[]
    for wave in range(c["waves"]):
        lane=[wave*c["span"]+c["shift"]+i//c["lanes"]*32*c["n"]*width+i%c["lanes"]*width for i in range(32)]
        wave_lines.append(sectors(lane,width,128))
    service=max(fit["spacing"]*max(wave_lines), fit["shared"]*sum(wave_lines))
    return fit["base"] + c["n"]*(service+fit["mixed"].get(c["mix"],0))


if __name__ == "__main__":
    import sys
    from .profile import read, save
    rows=read(sys.argv[1])["rows"]
    fit=identify([r for r in rows if r["spec"]["split"]=="train"])
    save(sys.argv[2],fit)
