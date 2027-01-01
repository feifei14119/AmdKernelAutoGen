function resultSummary(){
 const duration=x=>x==null?'—':Math.floor(x/60)+' 分 '+(x%60).toFixed(1)+' 秒';
 const s=D.writeback;
 const graph=s?.generated==null?'':'生成 '+fmt(s.generated)+' 个排布，gpu_sim 剪枝 '+fmt(s.pruned)+' 个，';
 const cycles=s?.serial_cycles==null?'':'写回窗口中位数从 '+fmt(s.serial_cycles)+' 到 '+fmt(s.selected_cycles)+' SCLK。';
 const verdict=s?.changed?'采用优化写回。':s?.provisional&&s.provisional!=='serial'?'整核复核未通过，保留原写回。':'保留原写回。';
 const output=s?'冻结主循环后，写回阶段'+graph+'真机测试 '+fmt(s.tested)+' 个，用时 '+duration(s.seconds)+'。'+cycles+verdict:'';
 const k=D.dispatch, pct=(v,peak)=>v==null||!peak?'—':(100*v/peak).toFixed(3)+'%';
 return `<section class="hero"><h2>${W.stage==='asm'?'基准胜出 · 回退至 ASM':'胜出方案'} · ${escape(W.symbol)}</h2>
 ${cells([['Coreloop · WMMA 等效占比',D.pct.toFixed(3)+'%'],['Coreloop · TFLOPS',W.rate.toFixed(3)],['占硬件算力峰值',pct(W.rate,D.peak)],['设计达成率',W.design_percent.toFixed(3)+'%']])}
 ${cells([['整体 Kernel · 执行时间',k?fmt(k.ns/1000)+' μs':'—'],['整体 Kernel · TFLOPS',k?fmt(k.rate):'—'],['占硬件算力峰值',pct(k?.rate,D.peak)]])}
 ${cells([['有效数据带宽 · GB/s',k?fmt(k.bandwidth):'—'],['占硬件带宽峰值',pct(k?.bandwidth,k?.peak_bw)]])}
 ${cells([['真机搜索个数',fmt(D.tested)],['搜索时间',duration(D.search_seconds)]])}
 <p class="note">WMMA 等效占比按理想 ${fmt(D.ideal)} / 实测 ${fmt(W.cycles)} SCLK 计算。主循环吞吐按标称频率折算。<br>
 ${k?`整核取独立确认的 HIP Event 派发中位数，含插桩及事件开销。有效带宽按 A、B 各读一次、C 写一次折算，非实测 DRAM 流量。带宽峰值 ${fmt(k.peak_bw)} GB/s。`:'缺少整核派发计时，未用主循环外窗推算。'}
 上方搜索个数与时间仅计主循环，时间不含预排布与独立确认。<br>${output}</p></section>`;
}

function deliveryLinks(c){
 const src='baseline/'+c.kernel;
 return `<section><h2>最终交付</h2>
 ${file('HIP Kernel',src+'.hip')}${file('ASM Kernel',src+'.s')}${file('Flat ASM Kernel',src+'.flat.s')}
 ${D.prescheduled?file('预排布后的 Flat ASM Kernel',D.prescheduled):'<p>无独立预排布源码</p>'}
 ${file('最终 ASM Kernel',D.assembly)}${D.host?file('Host · 源码、最终 ASM 与一键运行脚本',D.bundle):'<p>缺少 Host 启动参数</p>'}
 ${file('最终 ASM Kernel 的 TTrace 目录','ttrace/')}</section>`;
}
