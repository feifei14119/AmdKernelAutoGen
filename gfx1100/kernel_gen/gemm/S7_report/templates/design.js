const $=id=>document.getElementById(id), D=JSON.parse($('data').textContent), W=D.winner;
const base=location.protocol==='file:'?decodeURIComponent(new URL('.',location.href).pathname):'';
const escape=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const mn=a=>a.join(' × '), fmt=n=>n.toLocaleString('en-US',{maximumFractionDigits:3});
const cells=rows=>'<div class="cells">'+rows.map(([label,v])=>`<div class="cell"><small>${label}</small><b>${v}</b></div>`).join('')+'</div>';
const file=(label,path)=>`<div class="file"><a target="_blank" rel="noopener" href="${path}">${label} ↗</a><code>${escape(base+path)}</code></div>`;
$('batch').textContent='ONLINE  /  '+D.batch;
$('hw').innerHTML=`<b>${escape(D.card)}</b><span>${D.wgp} WGP</span><span>硬件峰值 <b>${fmt(D.peak)} TFLOPS</b> @ ${D.clock} MHz</span>`;
$('label').textContent=`已验证设计 · ${D.candidates.length} 个，波数组 ${[...new Set(D.candidates.map(x=>x.waves))].sort((a,b)=>a-b).join(" / ")}，矩阵预洗牌 ${D.candidates.filter(x=>x.packed).length} 个，LDS 配对 ${D.candidates.filter(x=>x.pair).length} 个`;
D.candidates.forEach((c,i)=>{
 const label=`${i+1}　${c.waves} wave · ${c.packed||"原布局"} · TG ${mn(c.tg)} · K ${c.k} · ${c.buffers} 层 LDS · ${c.symbol.slice(2)}${c.symbol===W.symbol?'　★ 胜出':''}`;
 $('pick').add(new Option(label,i,false,c.symbol===W.symbol));
});
function render(){
 const page=location.hash==='#bench'?'bench':['#result','#isa_opt','#asm','#preschedule'].includes(location.hash)?'result':'design';
 document.querySelectorAll('nav a').forEach(a=>a.setAttribute('aria-current',a.hash==='#'+page?'page':'false'));
 const final=page!=='design', c=final?D.candidates.find(c=>c.symbol===W.symbol):D.candidates[$('pick').selectedIndex];
 $('panel').hidden=final;
 if(page==='bench'){ $('content').innerHTML=comparison(c)+externalComparison(); return; }
 const graph='assets/'+c.symbol+'/pipeline.html';
 const why={no_lds:'全局直读',odd_waves:'wave 数为奇数',no_even_axis:'共享侧片段数为奇数',no_operand_layout:'缺少布局标定',VGPR:'地址寄存器不足'};
 const pair=c.pair?escape(c.pair)+' 侧奇偶 wave 交换相邻片段':'未启用'+(c.pair_status?' · '+escape(why[c.pair_status]||c.pair_status):'');
 const layout=c.packed?escape(c.packed)+' 预洗牌 · [K/'+c.panel+', 行或列, '+c.panel+']，计时不含打包':'原始 '+escape(c.layout.toUpperCase());
 const m=c.measured;
 const timing=m?`<p class="note">独立确认 · ${fmt(m.cycles)} SCLK · 标称 ${fmt(m.rate)} TFLOPS · 外窗 ${fmt(m.outer_ns)} ns · ${fmt(m.effective_mhz)} MHz<br>${m.eligible?(D.band?(c.in_band?'同频段入围':'稳定但不在共同频段'):'通过稳定性检查，跨设计排名另需同频段'):'未通过稳定性检查，不参与排名'}</p>`:'';
 const supply=`<p class="note">输入 · ${layout}<br>LDS 配对 · ${pair}<br>ASM 指令预取 · ${c.distance?'前瞻 '+c.distance+' 行（每行 64 B）':'硬件默认'}<br>输出 · ${escape(c.output_path)} · ${c.store_bits} bit / lane</p>`;
 const used=final?D.registers:c.compiled;
 const bars=['SGPR / Wave','VGPR / Lane','LDS / TG'].map((name,i)=>{
  const limit=D.limits[i], n=used[i], unit=i===2?' B':'';
  return `<div class="meter"><div class="row"><b>${name}</b><small>已用 ${fmt(n)}${unit} · 剩余 ${fmt(limit-n)}${unit}</small></div><div class="bar"><i style="width:${100*n/limit}%"></i></div></div>`;
 }).join('');
 const pref=fmt(c.prefetch/c.step)+' 轮';
 $('content').innerHTML=(final?resultSummary():'')+`<div class="grid"><section>
 <div class="row"><h2>问题与任务划分</h2><small>${escape(c.dtype.toUpperCase())} · ${escape(c.layout.toUpperCase())} → ${escape(D.output.toUpperCase())}</small></div>
 ${cells([['M',c.problem[0]],['N',c.problem[1]],['K',c.problem[2]],['TG / WGP',c.groups.join('–')],['Wave / TG',c.waves+' ('+mn(c.wave_grid)+')'],['K / Coreloop',c.k],['Wave · M × N',mn(c.wave)],['TG · M × N',mn(c.tg)],['Prefetch · 搬运提前量',pref]])}
 <p class="note">共 ${c.rounds} 轮，每轮 ${c.step} 个 K 块，预取 ${c.prefetch} 块。${c.staged?escape(c.staged)+' 经 '+c.buffers+' 层 LDS。':'直接读入 VGPR。'}<br>A / B 片段深度 ${[c.depths.A,c.depths.B].map(x=>x.join(',')).join(' / ')}</p>${supply}${final?"":timing}</section>
 <section><div class="row"><h2>资源使用</h2><small>${final?'最终 ISA 元数据':'Flat ASM 编译回执'}</small></div>
 ${bars}<p class="note" style="margin-top:16px">按可寻址寄存器及单 TG 的 LDS 上限计算。设计估算使用 ${c.estimates[0]} VGPR、${fmt(c.estimates[1])} B LDS。</p></section></div>
 ${final?deliveryLinks(c):`
 <section><div class="row"><h2>Pipeline · 设计上界 ${fmt(c.rate)} TFLOPS</h2><a target="_blank" rel="noopener" href="${graph}">独立打开 ↗</a></div>
 <iframe title="Pipeline 流水线" src="${graph}"></iframe></section>`} `;
}
$('pick').onchange=render;
window.addEventListener('hashchange',render);
render();
