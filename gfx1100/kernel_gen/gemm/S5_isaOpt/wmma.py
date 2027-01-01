"""Core-only FP16 RCR throughput accounting for the verified full-grid clock ABI."""
from collections import defaultdict
from html import escape
from math import isclose
from statistics import median, quantiles

from asm_opt.core import read, require, save

from asm_opt_plugin.measure_core import WGPS, SIMDS, dispatch_width

FLOPS_PER_WGP = 1024
MATRIX_FLOPS = 2 * 16**3


def budget(m, n, k, grid=WGPS):
    require(type(grid) is int and 1 <= grid <= WGPS, "invalid active grid")
    require(all(type(x) is int and x > 0 for x in (m,n,k)), "invalid work")
    return 2*m*n*k/(grid*FLOPS_PER_WGP)


def peak_percent(row, cycles):
    # Preserve operation order for exact replay of historical floating-point fields.
    require(cycles > 0 and row["clock"] > 0, "invalid clock")
    rate = 2*row["m"]*row["n"]*row["k"]*row["clock"]/cycles/1e6
    return 100*rate/(WGPS*FLOPS_PER_WGP*row["clock"]/1e6)


def distribution(samples, ideal):
    rates = [100*ideal/c for c in samples]
    q = quantiles(rates, n=20, method="inclusive") if len(rates)>1 else rates*19
    center = median(samples)
    return dict(n=len(samples), cycles=center, percent=100*ideal/center,
                minimum=min(rates), p05=q[0], p95=q[-1], maximum=max(rates))


class Profile:
    def __init__(self, m, n, k, waves=4, grid=WGPS):
        self.grid = grid
        dispatch_width(waves)
        self.waves = waves
        self.shape = [m,n,k]
        self.ideal = budget(m,n,k,grid)
        count, rem = divmod(2*m*n*k, grid*waves*MATRIX_FLOPS)
        require(not rem and count > 0, "nonuniform matrix work")
        self.count = count
        self.wave = defaultdict(list)
        self.groups = defaultdict(list)
        self.logical = defaultdict(list)

    def add(self, panel, block, rep, tg, wave, wgp, simd, elapsed):
        require(0 <= tg < self.grid and 0 <= simd < SIMDS and 0 <= wave < self.waves
                and 0 < elapsed < 2**19 and wgp >= 0 and not wgp & ~0x1d3c00,
                "bad wave coordinate")
        self.wave[wgp,simd].append(elapsed)
        self.logical[tg,wave].append(elapsed)
        self.groups[panel,block,rep,wgp].append((tg,wave,simd,elapsed))

    def report(self, cycles, att=None, aggregate="block_medians"):
        from hw_prob.gpu_sim_prob.matrix_service import ISA, reference
        require(aggregate in ("block_medians","pooled"),"unknown aggregate")
        groups=defaultdict(list)
        runs=defaultdict(list)
        for (panel,block,rep,wgp),obs in self.groups.items():
            tg,wave,simd,times=zip(*obs)
            require(len(obs)==len(set(wave))==self.waves and len(set(tg))==1
                    and len(set(simd))==min(self.waves, SIMDS),
                    "incomplete TG")
            groups[wgp].append(max(times))
            runs[panel,block,rep].append((tg[0],max(times)))
        require(self.grid <= len(groups) <= WGPS and len(self.logical)==self.grid*self.waves,"incomplete device")
        blocks=defaultdict(list)
        dispatches=[]
        for (p,b,r),obs in sorted(runs.items()):
            require(len(obs)==len(set(t for t,_ in obs))==self.grid,"incomplete grid")
            costs=[c for _,c in obs]
            blocks[p,b].extend(costs)
            dispatches.append(dict(panel=p,block=b,rep=r,**distribution(costs,self.ideal)))
        costs=[median(v) for v in blocks.values()] if aggregate=="block_medians" else [
            c for v in blocks.values() for c in v]
        require(median(costs)==cycles, "WMMA aggregation drift")
        if att is not None:
            require(att["waves"] and all(w["wmma_count"]==len(w["events"])==self.count
                    and all(e["opcode"]==ISA for e in w["events"])
                    for w in att["waves"]), "ATT matrix work differs from geometry")
        diagnostic = None
        if self.waves in (1, 2, 4):
            ref = reference(ISA, self.waves)
            observed = self.count * ref["service"]
            diagnostic = dict(**ref, equivalent_sclk=observed, percent=100*observed/cycles)
        return dict(schema="gemm-wmma/1", shape=self.shape, aggregate=aggregate,
                    metric="equivalent_throughput", per_cycle_busy=None,
                    count_per_wave=self.count, att_waves=len(att["waves"]) if att else 0,
                    ideal_sclk=self.ideal, service_sclk=self.ideal/self.count,
                    excess_sclk=cycles-self.ideal, overall=distribution(costs,self.ideal),
                    diagnostic_reference=diagnostic,
                    wgp=[dict(hw=w,se=w>>18,sa=(w>>16)&1,wgp=(w>>10)&15,
                              **distribution(v,self.ideal)) for w,v in sorted(groups.items())],
                    simd=[dict(hw=w,simd=s,**distribution(v,self.ideal))
                          for (w,s),v in sorted(self.wave.items())],
                    logical_wave=[dict(tg=t,wave=w,**distribution(v,self.ideal))
                                  for (t,w),v in sorted(self.logical.items())],
                    blocks=[dict(panel=p,block=b,**distribution(v,self.ideal))
                            for (p,b),v in sorted(blocks.items())], dispatches=dispatches)


def online(root, summary, att=None):
    from S5_isaOpt.diagnostics.online_report import replay_samples
    symbol=summary["symbol"]
    final=read(root/(symbol+".final.json"))
    require(final["winner"]==summary["winner"],"wrong confirmation")
    j=final["ids"].index(summary["winner"])
    cfg=read(root/"checkpoint.json")["context"]["config"]
    trace=read(root/"winner.att.json") if (root/"winner.att.json").exists() else None
    require((trace is None)==(att is None),"missing ATT evidence")
    if trace:
        require(trace["code_object_sha256"]==att["att_code_object_sha256"] and
                len(att["waves"])==trace["att"]["complete_waves"],"ATT identity mismatch")
        require(trace["symbol"]==symbol and trace["kernel_symbol"]==summary["kernel"],
                "ATT kernel mismatch")
    # The problem comes from the winner's verified measurement entry, even without ATT.
    for path in sorted(root.glob("round-*.json")):
        rec=read(path)
        if rec["symbol"]==symbol:
            base=rec["base"]
            break
    else:
        raise ValueError("missing measurement geometry")
    require(base["kernel"]==summary["kernel"],"measurement kernel mismatch")
    p=Profile(base["m"],base["n"],base["k"], base.get("waves", 4))
    replay_samples(root,symbol,final["panels"],cfg,waves=p.waves,selected=j,observe=p.add)
    data=p.report(summary["cycles"],att)
    require(isclose(data["overall"]["percent"],summary["peak_percent"],rel_tol=1e-10),
            "peak metric drift")
    data.update(winner=summary["winner"],protocol=summary.get("protocol"),
                eligible=summary.get("eligible"),kernel=summary["kernel"])
    return data


def standalone(path, row, seeds, reps):
    import gzip
    p=Profile(row["m"],row["n"],row.get("k",640), row.get("waves",4), row.get("grid",WGPS))
    seen=set()
    with gzip.open(path,"rt") as f:
        next(f)
        for line in f:
            i,seed,rep,tg,wave,hw,simd,start,end,c=map(int,line.split(","))
            if i!=row["index"]:
                continue
            key=(seed,rep,tg,wave)
            require(seed in seeds and 0<=rep<reps and key not in seen and
                    ((end-start)&0xfffff)==c and c<=200000,"invalid standalone sample")
            seen.add(key)
            p.add(0,seeds.index(seed),rep,tg,wave,hw,simd,c)
    require(len(seen)==len(seeds)*reps*p.grid*p.waves,"missing standalone data")
    return dict(p.report(row["p50"],aggregate="pooled"),kernel=row["kernel"],
                protocol="rotate_abc_v2",eligible=None)


def publish(out, data):
    save(out/"wmma.json",data)
    d=data["overall"]
    ref=data["diagnostic_reference"]
    grid = data["dispatches"][0]["n"]
    waves = len(data["logical_wave"]) // grid
    diagnostic = (f"独立探针的满吞吐服务周期为 {ref['service']:.5f} SCLK/条，"
                  f"按此参考折算为 <b>{ref['percent']:.3f}%</b>。"
                  "该诊断使用 AUTO 和 STANDARD 两组布局实验，不参与排名。"
                  if ref else "该波数缺少独立的服务周期标定。")
    def table(key,title,columns):
        rows=[]
        for item in data[key]:
            label=" / ".join(str(item[k]) for k in columns)
            rows.append(f"<tr><td>{label}</td><td>{item['n']}</td><td>{item['cycles']:.2f}</td>"
                        + "".join(f"<td>{item[k]:.3f}%</td>"
                                  for k in ("minimum","p05","percent","p95","maximum"))+"</tr>")
        return (f'<details{" open" if key=="wgp" else ""}><summary>{title}</summary>'
                f'<div><table><thead><tr><th>{" / ".join(columns)}</th><th>样本</th><th>中位 SCLK</th>'
                '<th>最低</th><th>P05</th><th>中位周期折算</th><th>P95</th><th>最高</th></tr></thead>'
                '<tbody>'+''.join(rows)+'</tbody></table></div></details>')
    levels=[("wgp","物理 WGP · 每组最慢波",("se","sa","wgp")),
            ("simd","物理 SIMD · 单波",("hw","simd")),
            ("logical_wave","逻辑 wave · 按 TG 和波号",("tg","wave")),
            ("blocks","测量块 · 汇总组样本",("panel","block")),
            ("dispatches",f"派发 · 汇总 {grid} 组",("panel","block","rep"))]
    body="".join(table(*level) for level in levels)
    links='<a href="wmma.json">机器数据</a>'
    if data["att_waves"]:
        links+=' · <a href="ttrace.html">ATT 发射轨迹</a>'
    scope="每块取组样本的中位数，再跨块取中位数" if data["aggregate"]=="block_medians" else "汇总全部组样本取中位数"
    (out/"wmma.html").write_text(f"""<!doctype html><html lang="zh-CN"><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>主循环 · WMMA</title>
<style>body{{margin:3% auto;max-width:1120px;padding:0 20px;font:16px/1.6 system-ui;color:#153449}}
a,b{{color:#056957}}section{{background:#ecf7f5;padding:18px 24px;border-radius:12px}}
strong{{font-size:38px;color:#075d56}}meter{{width:100%;height:26px}}
details{{margin:20px 0}}summary{{cursor:pointer;font-weight:bold}}div{{max-height:480px;overflow:auto}}
table{{width:100%;font:14px/1.6 monospace;text-align:right;border-collapse:collapse}}
td,th{{padding:5px;white-space:nowrap}}thead{{position:sticky;top:0;color:white;background:#173548}}
tr:nth-child(even){{background:#eff4fa}}code{{overflow-wrap:anywhere}}</style>
{links}<h1>Coreloop · WMMA 等效执行占比</h1>
<code>{escape(data["kernel"])}</code> · {escape(str(data["protocol"]))}
<section><strong>{d['percent']:.3f}%</strong>　架构峰值达成率
<meter max="100" value="{d['percent']}"></meter>
每波 {data['count_per_wave']} 条 × {data['service_sclk']:g} SCLK = {data['ideal_sclk']:g} 理想周期。
实测 {d['cycles']:.2f} SCLK，额外 {data['excess_sclk']:.2f} SCLK。<br>
P05～P95　{d['p05']:.3f}%～{d['p95']:.3f}%　·　{len(data['blocks'])} 块，{len(data['dispatches'])} 次派发。
</section>
<p>{diagnostic}ATT 核对 {data['att_waves']} 条波，0 表示仅按完整矩阵几何计算。</p>
<p>每 TG 取 {waves} 波中最慢的历时，{scope}。单波与物理分组按原始样本统计。
百分位来自样本分布。该指标不表示逐周期忙闲。硬件位置按 HW_ID1 分组，物理 SIMD 表中的 hw 为 WGP 位掩码。</p>
{body}</html>""")
