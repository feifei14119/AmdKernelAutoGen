"""Reconstruct sweep coverage from measured rounds without rerunning a search."""

from collections import Counter, defaultdict
from asm_opt.core import require


def coverage(rounds):
    result = []
    for rec in rounds:
        stats = rec["stats"]
        rows = {x["id"]: x for x in rec["rows"]}
        counts = Counter()
        groups = []
        for t in stats.get("cuts", []):
            attempted = {a["width"]: a for a in t["attempts"]}
            require(
                len(attempted) == len(t["attempts"])
                and set(attempted) <= set(t["widths"]) <= set(range(1, t["size"] + 1)),
                "invalid cut trace",
            )
            by = defaultdict(list)
            tested = []
            for w in range(1, t["size"] + 1):
                trial = attempted.get(w, {})
                state = trial.get(
                    "status", "truncated" if w in t["widths"] else "coarse"
                )
                by[state].append(w)
                counts[state] += 1
                if state == "measured":
                    row = rows.get(trial["id"])
                    require(row is not None, "measurement missing")
                    tested.append(
                        dict(
                            width=w,
                            id=row["id"],
                            cycles=row["cycles"],
                            rate=row["rate"],
                            confirmed=row["confirmed"],
                            origin=row["origin"],
                        )
                    )
            best = min(tested, key=lambda x: x["cycles"], default=None)
            groups.append(
                dict(
                    **t,
                    by_status=dict(by),
                    observed=tested,
                    best=best,
                    endpoint=best is not None and best["width"] in (1, t["size"]),
                    sampled_edge=best is not None
                    and best["width"] in (min(by["measured"]), max(by["measured"])),
                )
            )
        result.append(
            dict(
                symbol=rec["symbol"],
                round=rec["round"],
                counts=dict(counts),
                groups=groups,
                reservations=stats.get("reservations", []),
                measured_by_origin=dict(
                    Counter(r.get("origin", "unknown") for r in rows.values())
                ),
            )
        )
    return dict(schema="isa-cut-coverage/1", rounds=result)


def markdown(report):
    lines = [
        "",
        "## 同步切点覆盖",
        "",
        "每项按结构、插入点、地址链顺序和非空前缀宽度计数。重复段联合移动计一次。原序是零移动对照。不同方案可能产生同一 ISA。每轮独立计数，不能相加当作全局穷举。",
        "",
        "|设计|轮|结构方案|宽度总数|粗扫略过|未展开|依赖拒绝|重复|评分异常|未获名额|证明拒绝|CO 重复|实测|最佳落在端点的组|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in report["rounds"]:
        c = Counter(r["counts"])
        values = [
            r["symbol"],
            r["round"],
            len(r["groups"]),
            sum(c.values()),
            c["coarse"],
            c["truncated"] + c["eligible"],
            c["dependency"],
            c["duplicate"],
            c["score_error"],
            c["budget"],
            c["proof"],
            c["binary_duplicate"],
            c["measured"],
            sum(g["endpoint"] for g in r["groups"]),
        ]
        lines.append("|" + "|".join(map(str, values)) + "|")
    lines += [
        "",
        "[逐切点记录与名额分配](coverage.json) 中的 model_rank 是提案池预测名次。未获名额可能涉及模型、方向配额和去重后的竞争。只有实测项包含硬件周期，组内初筛最佳不代表正式晋升。",
    ]
    return lines


def page(report):
    """Standalone drill-down. Keep data local when opened via file://."""
    import json

    data = json.dumps(
        report["rounds"], ensure_ascii=False, separators=(",", ":")
    ).replace("<", "\\u003c")
    return (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ISA 同步切点覆盖</title>
<style>
body{max-width:1120px;margin:2em auto;padding:0 16px;color:#14324a;background:#f6f8fa;font:16px/1.6 system-ui}
a{color:#006963}select,input,button{font:inherit}select{max-width:100%}
section{background:white;border:1px solid #ccd8dc;border-radius:10px;padding:14px;margin:16px 0}
label{display:inline-block;margin:4px 16px 4px 0}
button{min-width:36px;margin:2px;border:1px solid #ffffff;border-radius:6px;cursor:pointer;padding:3px 7px}
button:hover,button:focus{outline:2px solid #122c40}
.measured{background:#006d65;color:white}.budget{background:#baddf8}
.dependency,.proof,.score_error{background:#ffceba}.duplicate,.binary_duplicate{background:#e9ddff}
span{padding:2px 6px;border-radius:4px}small{display:block;color:#4a6174}
#detail{position:sticky;top:0;background:#19374d;color:white;padding:12px;border-radius:8px;overflow-wrap:anywhere;z-index:1}
</style>
<a href="index.html">← 实测报告</a> · <a href="coverage.json">下载覆盖数据</a>
<h1>ISA 同步切点覆盖</h1>
<p>每行是一组联合变换，数字表示提前的计算指令数。点击数字查看该宽度的证据。组内最高吞吐只用于诊断，晋升结果见实测报告。</p>
<label>设计与轮次 <select id="round"></select></label>
<label>状态 <select id="state"><option value="">全部</option></select></label>
<label><input type="checkbox" id="edge">仅看最佳落在采样边缘的组</label>
<p id="counts"></p><p id="detail" aria-live="polite">请选择一个切点。</p><div id="list"></div>
<script type="application/json" id="records">"""
        + data
        + """</script>
<script>
const byId=id=>document.getElementById(id), rows=JSON.parse(byId("records").textContent);
const names={measured:"实测",dependency:"依赖拒绝",proof:"证明拒绝",score_error:"评分异常",budget:"未获名额",duplicate:"重复",binary_duplicate:"CO 重复",coarse:"粗扫略过",truncated:"未展开",eligible:"未继续"};
const node=(tag,parent,text,cls="")=>{const e=document.createElement(tag);e.textContent=text;e.className=cls;parent.append(e);return e};
const roundBox=byId("round"),stateBox=byId("state"),detail=byId("detail");
rows.forEach((r,i)=>roundBox.add(new Option(r.symbol+" · 第 "+(r.round+1)+" 轮",i)));
Object.entries(names).forEach(([k,v])=>stateBox.add(new Option(v,k)));
function draw(){
 const r=rows[Number(roundBox.value)], list=byId("list"), counts=byId("counts");
 list.replaceChildren();counts.replaceChildren();detail.textContent="请选择一个切点。";
 if(!r){list.textContent="没有搜索轮次。";return;}
 for(const [k,v] of Object.entries(r.counts)) node("span",counts,(names[k]||k)+" "+v+" ",k);
 node("small",counts,"全部实测来源 · "+Object.entries(r.measured_by_origin).map(([k,v])=>k+" "+v).join(" · "));
 for(const g of r.groups){
  if(stateBox.value&&!g.by_status[stateBox.value]||byId("edge").checked&&!g.sampled_edge)continue;
  const s=node("section",list,""), best=g.best;
  node("strong",s,g.kind+" × "+g.size+" → "+g.site+" · "+g.copies+" 段 · "+({plain:"仅移动前缀",before:"地址链在前",after:"地址链在后"}[g.mode]));
  node("small",s,"计算起点 "+g.starts.join(", ")+" · 插入点 "+g.offsets.join(", ")+(best?" · 组内最佳 "+best.width+" 条，"+best.rate.toFixed(2)+" TFLOPS":" · 无独立实测"));
  const status={};
  for(const [k,ws] of Object.entries(g.by_status))for(const w of ws)status[w]=k;
  for(let w=1;w<=g.size;w++){
   const k=status[w], b=node("button",s,String(w),k);
   b.title=names[k]||k;
   b.onclick=()=>{
    const a=g.attempts.find(x=>x.width===w)||{},m=g.observed.find(x=>x.width===w);
    detail.textContent=[g.group,"提前 "+w+" 条",names[k]||k,a.model_rank&&"预测名次 "+a.model_rank,a.reason,
      m&&m.origin+" · "+m.cycles+" 周期 · "+m.rate.toFixed(2)+" TFLOPS · "+(m.confirmed?"初筛已复测":"仅初筛"),a.id].filter(Boolean).join(" · ");
   };
  }
 }
 if(!list.children.length)list.textContent="该筛选条件下没有记录。";
}
[roundBox,stateBox,byId("edge")].forEach(e=>e.onchange=draw);draw();
</script></html>"""
    )
