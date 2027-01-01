"""Keep ATT instruction events separate from measured shader-clock throughput."""
import json
from html import escape
from math import isfinite
from statistics import median
from asm_opt.core import require, save


def describe(table, streams, reference=None):
    waves = []
    for name, rows in streams:
        events = []
        for t, duration, stall, idx in rows:
            require(0 < idx <= len(table) and t >= 0 and duration >= stall >= 0,
                    "invalid ATT event")
            line, text = table[idx - 1]
            if text.lstrip().startswith("v_wmma_"):
                events.append(dict(opcode=text.split()[0], source_line=line, issue_tick=t+stall, stall_ticks=stall,
                                   net_ticks=duration-stall))
        require(events, "missing matrix events")
        waves.append(dict(name=name, wmma_count=len(events), events=events,
                          last_issue_tick=events[-1]["issue_tick"]))
    clock = None
    if reference is not None:
        cycles, percent = reference["cycles"], reference["peak_percent"]
        require(all(isfinite(x) and x > 0 for x in (cycles, percent)), "invalid clock reference")
        clock = dict(source="independent_coreloop_measurement", cycles=cycles,
                     peak_percent=percent, ideal_equivalent_sclk=cycles*percent/100,
                     protocol=reference.get("protocol"))
    return dict(schema="gemm-att-events/1", unit="ATT tick", origin="first core entry attempt",
                issue="time + stall", end="last dynamic WMMA event", per_cycle_busy=None,
                clock_reference=clock, waves=waves)


def windows(table, rows):
    """Use repeated core-entry PCs, excluding the incomplete tail."""
    starts = [j for j, row in enumerate(rows) if row[3] == rows[0][3]]
    result = []
    for a, b in zip(starts, starts[1:]):
        span = rows[b][0] - rows[a][0]
        require(span > 0, "nonpositive ATT period")
        waits = []
        issues = []
        for t, d, stall, i in rows[a:b]:
            line, text = table[i-1]
            op = text.strip().split()[0]
            if op.startswith("s_wait") or op == "s_barrier":
                waits.append(dict(line=line, op=op, attempt=t, decoded_stall=stall))
            if op.startswith("v_wmma_"):
                issues.append(t+stall)
        result.append(dict(begin=a, end=b, span_ticks=span, waits=waits, issues=issues))
    return result


def diagnostics(table, rows, axis, item, model):
    """One wave, half-open entry window. Uncovered waits are not causal costs."""
    from .att_service import coverage
    times = axis["estimated_rows"]
    first, stop = item["begin"], item["end"]
    a, b = times[first][0], times[stop][0]
    require(b > a, "nonpositive corrected period")
    events = model["events"] if model and model["display"] else None
    issues, waits = [], []
    for j in range(first, stop):
        attempt, issue = times[j]
        line, text = table[rows[j][-1]-1]
        op = text.split()[0]
        if op.startswith("v_wmma_"):
            issues.append(issue)
        if op.startswith("s_wait") or op == "s_barrier":
            end = min(issue, b)
            wait = end - attempt
            uncovered = wait - coverage(events, attempt, end) if events else None
            waits.append(dict(line=line, instruction=text.strip(), attempt=attempt,
                              issue=issue, stall=wait, outside_service=uncovered))
    gaps = [y-x for x,y in zip(issues, issues[1:])]
    item["estimated_sclk"] = dict(span=b-a, wmma_count=len(issues), issues=issues,
        max_issue_gap=max(gaps, default=None), waits=waits,
        wait_stall=sum(x["stall"] for x in waits),
        wait_outside_service=sum(x["outside_service"] for x in waits) if events else None)
    if events:
        item["estimated_service_sclk"] = coverage(events, a, b)


def write(out, table, streams, reference, co_sha, sensitivity=None, axes=None):
    data = describe(table, streams, reference)
    data["att_code_object_sha256"] = co_sha
    periods = [windows(table, rows) for _, rows in streams]
    for wave, items in zip(data["waves"], periods):
        wave["entry_periods"] = items
    data["sensitivity"] = sensitivity
    if axes:
        from .att_service import estimate
        for axis, (_, rows), items in zip(axes, streams, periods, strict=True):
            model = estimate(table, rows, axis) if axis.get("four_wave_scope") else None
            axis["service"] = model
            for item in items:
                diagnostics(table, rows, axis, item, model)
            spans = [item["estimated_sclk"]["span"] for item in items]
            if spans:
                axis["period_sclk"] = dict(count=len(spans), minimum=min(spans),
                                           median=median(spans), maximum=max(spans))
    data["estimated_axes"] = axes
    save(out / "ttrace.json", data)
    clock = data["clock_reference"]
    headline = "未提供独立周期测量，无法计算吞吐达成率。"
    if clock:
        headline = (('' if sensitivity else '<a href="wmma.html">WGP 和 wave 分层统计</a><br>') +
                    f'<strong>{clock["peak_percent"]:.2f}%</strong>　WMMA 理想吞吐达成率'
                    f'<br>理想等效 {clock["ideal_equivalent_sclk"]:.2f} / 实测 '
                    f'{clock["cycles"]:.2f} SCLK　·　{escape(clock["protocol"] or "独立计时")}')
    payload = json.dumps([table, streams], separators=(",", ":")).replace("<", r"\u003c")
    nav = ('<a href="sensitivity.json">配对测量 JSON</a>' if sensitivity else
           '<a href="index.html">返回结果</a>')
    if not reference and not sensitivity:
        nav = ""
    extra = json.dumps([periods, sensitivity, axes], separators=(",", ":")).replace("<", r"\u003c")
    (out / "ttrace.html").write_text("""<!doctype html><html lang=zh-CN><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>WMMA · 主循环追踪</title>
<style>body{margin:3% 5%;font:16px/1.6 system-ui;color:#183447}a{color:#06675e;margin-right:1em}
section{border-left:5px solid #08776d;padding:12px 18px;background:#edf7f5}strong{font-size:30px;color:#075d56}
select{padding:6px}label{margin-left:14px}table{font:14px monospace;border-collapse:collapse;width:100%}
td,th{padding:5px 10px;text-align:right}td:last-child{text-align:left}tr:nth-child(even){background:#eff4fa}
thead{position:sticky;top:0;background:#173548;color:white}canvas{width:100%;height:100px;background:#edf2f7}
small{color:#465e72}</style>
"""+nav+"""<a href="ttrace.json">WMMA 事件 JSON</a>
<h1>主循环 · WMMA 与指令轨迹</h1><section>""" + headline + """<br>
独立计时包含末次计算排空。该比例衡量整个主循环的吞吐，无法确定每一拍矩阵管线是否忙碌。</section>
<h2>ATT 发射事件</h2>
<p>ATT 使用单输入采集，未验证与轮换计时工作点同频。停顿只供诊断，性能结论以独立双时钟样本为准。</p>
<label id="switch" hidden><input type=checkbox id="correct">使用核验后的 SQTT 周期</label>
<select id="waves" aria-label="wave"></select>
<label>循环入口区间 <select id="period"></select></label>
<label><input type=checkbox id="matrix">仅 WMMA</label>
<label><input type=checkbox id="filter">仅有停顿</label>
<div id="counts"></div><canvas width="2000" height="100" id="strip"></canvas>
<div id="service"></div><small>蓝线为解码 WMMA 发射点，橙色为 s_wait / barrier 的解码停顿。两者可能与在途计算重叠。
循环区间按同一入口 PC 的相邻两次尝试划分，可能含多个展开步。全程止于末次 WMMA 事件，未覆盖最终排空。
仅对未修正的输入在符合条件的块边界补 17 拍。事件间距和停顿是估计值，原始 duration、净值一直用 ATT tick。净值不表示计算单元忙碌时间，未被预计服务覆盖的等待也不能直接归为性能损失。</small>
<div id="effects"></div>
<table><thead><tr><th>尝试</th><th>解码发射</th><th>停顿</th><th>原始 duration (tick)</th><th>净值 (tick)</th><th>WMMA 间距</th><th>预计服务起止</th><th>预计退休点</th><th>源码行</th><th>指令</th></tr></thead><tbody id="rows"></tbody></table>
<script>const [code,streams]=""" + payload + """;
const [periods,effects,axes]=""" + extra + """;
const el=id=>document.getElementById(id),sel=el('waves'),box=el('filter'),matrix=el('matrix'),body=el('rows');
streams.forEach(([name],i)=>sel.add(new Option(name,i)));
const period=el('period');
const correct=el('correct');
el('switch').hidden=!axes;correct.checked=!!axes;
const unit=()=>correct.checked?' 估计 SCLK':' ATT tick';
function span(p){
 const a=axes?.[sel.selectedIndex].estimated_rows;
 return correct.checked?a[p.end][0]-a[p.begin][0]:p.span_ticks;
}
function reset(){
 period.replaceChildren(new Option('全部',''));
 periods[sel.selectedIndex].forEach((p,i)=>period.add(new Option((i+1)+' · '+span(p)+unit(),i)));
 if(period.options.length>2)period.value='1';
 render();
}
if(effects){
 const panel=el('effects');
 panel.innerHTML='<h2>真机对照 · 移动等量 NOP</h2><p>每列为插入的 NOP 数。数值为后置减前置的整个主循环周期中位差（SCLK），正值表示前置更快。包含该行所有动态实例和下游影响，不能当作单条指令的延迟。悬停查看各组差值。</p>';
 const tbl=document.createElement('table'), delays=[...new Set(effects.map(e=>e.delay))];
 panel.append(tbl);
 const heading=tbl.insertRow();
 for(const v of ['源码行',...delays,'指令'])heading.insertCell().textContent=v;
 for(const line of new Set(effects.map(e=>e.line))){
  const row=tbl.insertRow();row.insertCell().textContent=line;
  for(const d of delays){
   const e=effects.find(x=>x.line===line&&x.delay===d),cell=row.insertCell();
   cell.textContent=e?e.delta_sclk:'—';
   if(e){cell.title=e.paired.join(', ');cell.style.color=e.delta_sclk>0?'#006c58':'#8b4215'}
  }
  row.insertCell().textContent=code.find(x=>x[0]===line)[1];
 }
}
function render(){
 const w=sel.selectedIndex,raw=streams[w][1],p=periods[w][period.value];
 const all=correct.checked?raw.map(([t,d,s,i],j)=>{
  const [attempt,issue]=axes[w].estimated_rows[j];
  return [attempt,d,issue-attempt,i,s];
 }):raw;
 const data=p?all.slice(p.begin,p.end):all,ctx=el('strip').getContext('2d');
 const start=data[0][0],limit=p?span(p):Math.max(1,...data.map(([t,d,s,i,orig=s])=>t+s+d-orig-start)),x=t=>(t-start)*1998/limit;
 ctx.clearRect(0,0,2000,100);body.replaceChildren();
 const model=correct.checked?axes[w].service:null,marks=new Map();
 el('service').textContent='';
 if(model?.display){
  for(const [n,e] of model.events.entries()){
   marks.set(e.index,e);
   ctx.fillStyle=n%2?'#16877d':'#126a67';
   ctx.fillRect(x(e.start),36,x(e.end)-x(e.start),22);
  }
  el('service').textContent='绿色为单 Wave 队列模型估计的 WMMA 服务区间，每条 '+model.stride+' 拍。'+
   (p?'本区间覆盖 '+p.estimated_service_sclk+' / '+limit+' 拍（'+(100*p.estimated_service_sclk/limit).toFixed(2)+'%）。':'选择完整循环区间查看覆盖率。')+
   '全波 '+model.checks.length+' 个 VA 等待点中，'+model.informative+' 个预测等待超过 2 拍，全部检查最大偏差 '+model.max_error+' 拍。模型未直接观测矩阵单元忙闲。';
 }else if(correct.checked)el('service').textContent='当前布局、驻留或等待证据不足，不显示服务估计。';
 const checks=new Map(model?.checks.map(c=>[c.index,c]));
 let prev=null,count=0,waits=0,j=p?p.begin:0;
 for(const [t,d,s,i,orig=s] of data){
  const [line,ins]=code[i-1],wm=ins.trimStart().startsWith('v_wmma_'),issue=t+s;
  const check=checks.get(j),e=marks.get(j++);
  let gap='—';
  if(wm){
   if(prev!==null)gap=issue-prev;
   prev=issue;count++;
   ctx.fillStyle='#106393';ctx.fillRect(x(issue),5,2,25);
  }
  if(/^s_(wait|barrier)/.test(ins.trimStart())){
   waits++;
   if(s){ctx.fillStyle='#c66815';ctx.fillRect(x(t),65,x(t+s)-x(t),25)}
  }
  if((box.checked&&!s)||(matrix.checked&&!wm))continue;
  const row=body.insertRow();
  if(check){
   row.title='VA 预计放行 '+check.predicted+' · 修正轨迹 '+check.observed+' · 偏差 '+check.error;
   row.style.background='#fff1df';
  }
  for(const v of [t,issue,s,d,d-orig,gap,e?e.start+"–"+e.end:"—",e?e.release:"—",line,ins])row.insertCell().textContent=v;
 }
 el('counts').textContent=count+' 条 WMMA · '+waits+' 条等待或屏障 · '+start+' ～ '+(start+limit)+unit()+' · 发射 = 尝试 + 停顿';
 if(correct.checked){
  const axis=axes[w],stats=axis.period_sclk,q=p?.estimated_sclk;
  el('counts').textContent+=axis.clock_source==='decoder_corrected'?' · 解码器已修正':' · 原始 token 核验';
  if(stats)el('counts').textContent+=' · 完整区间 '+stats.count+' 个，最短/中位/最长 '+[stats.minimum,stats.median,stats.maximum].join('/')+' 拍';
  if(q)el('counts').textContent+=' · 区间内最大 WMMA 发射间距 '+(q.max_issue_gap??'—')+' · 等待及屏障停顿 '+q.wait_stall+' · 预计服务未覆盖 '+(q.wait_outside_service??'未知');
 }
 if(p&&count)el('counts').textContent+=' · 区间平均每条 WMMA '+(limit/count).toFixed(2)+unit()+'（含混排与等待）';
}
correct.onchange=()=>{const v=period.value;reset();period.value=v;render()};sel.onchange=reset;period.onchange=box.onchange=matrix.onchange=render;reset()</script></html>""")


def time_axes(paths, streams, source=""):
    """Attach only to an exact contiguous slice of the decoded wave."""
    from hw_prob.gpu_sim_prob.att_raw import audit, mapped
    axes = []
    for path, (name, rows) in zip(paths, streams, strict=True):
        require(path.stem == name, "ATT wave mismatch")
        full = json.loads(path.read_text())["wave"]["instructions"]
        matches = []
        for j, (origin, _, _, _, pc) in enumerate(full):
            if pc == rows[0][-1] and rows == [
                [t-origin, d, s, i] for t, _, s, d, i in full[j:j+len(rows)]
            ]:
                matches.append(origin)
        require(len(matches) == 1, "ATT window mismatch")
        origin, = matches
        info = audit(path)
        gaps = info.pop("gaps")
        zero = mapped(origin, gaps)

        def project(tick):
            return mapped(origin+tick, gaps)-zero

        info["four_wave_scope"] = (".reqd_workgroup_size: [128, 1, 1]" in source
                                   and ".wavefront_size: 32" in source and len(streams)==6)
        info["model"] = "gfx11-padded-block-v1"
        info["estimated_rows"] = [[project(t), project(t+s)] for t, _, s, _ in rows]
        axes.append(info)
    return axes
