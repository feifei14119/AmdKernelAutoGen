function comparison(c){
 const t=D.comparison;
 const header='<section class="comparison"><div class="row"><h2>整核对比 · 最终 ASM 与 PyTorch</h2><small>'+mn(c.problem)+' · '+escape(c.layout.toUpperCase())+'</small></div>';
 if(t.error) return header+'<p class="note">'+escape(t.error)+'</p></section>';
 const row=(label,m)=>'<tr><th scope="row">'+label+'</th><td>'+fmt(m.ns/1000)+' μs</td><td>'+fmt(m.bandwidth)+' GB/s</td></tr>';
 return header+`<table><thead><tr><th>实现</th><th>整核时间</th><th>有效带宽</th></tr></thead><tbody>
 ${row('最终 ASM',t.asm)}${row('PyTorch',t.torch)}</tbody></table>
 <p class="note">独立配对实测，使用未插桩的最终 ASM，与 result 页插桩确认的时间口径不同。两侧均用 HIP Event 测量完整 HIP Graph 输入环，取每次 GEMM 均摊时间的跨批中位数。带宽按相同逻辑字节数折算。<br>
 ${escape(t.device)} · PyTorch ${escape(t.torch_version)} · HIP ${escape(t.hip_version)} · LD ${escape(t.ld.join(' / '))} · 数值校验通过${c.packed?' · ASM 预洗牌不计时，PyTorch 使用原布局':''}<br>
 AUTO 自动调频可能影响结果。每批等待 5 ms，预热 ${fmt(t.warm)} 次，每环 ${fmt(t.ring)} 组输入，交错测量各 ${t.asm.samples.length} 批。不计输入准备、输出分配和图捕获。</p></section>`;
}

function externalComparison(){
 const t=D.external;
 const header='<section class="comparison"><div class="row"><h2>外部 GEMM 对照 · llama.cpp、Ollama 与 rocWMMA</h2></div>';
 if(t.error) return header+'<p class="note">'+escape(t.error)+'</p></section>';
 const v=t.versions;
 const labels=['最终 ASM','llama.cpp / Ollama · hipBLAS GemmEx 调用复现','rocWMMA · 自编 16×16×16 示例核'];
 const rows=t.arms.map((a,i)=>`<tr><th scope="row">${labels[i]}</th><td>${fmt(a.us)} μs</td><td>${fmt(a.bandwidth)} GB/s</td></tr>`).join('');
 return header+`<table><thead><tr><th>实现</th><th>整核时间</th><th>有效带宽</th></tr></thead><tbody>${rows}</tbody></table>
 <p class="note">此组单独测量，请使用本表的最终 ASM 作对照。复现两个框架共用的单批次 hipBLAS 调用，未运行框架调度或模型。rocWMMA 使用 32×32 线程组输出块。<br>
 ${escape(v.device)} · ${t.ring} 组输入，预热 ${t.warm} 次，HIP Graph 与 HIP Event 交错测量 12 轮，取每次 GEMM 耗时中位数。首尾输出数值校验通过。有效带宽按 A、B、C 逻辑字节数计算。<br>
 llama.cpp ${escape(v['llama.cpp'])} · Ollama ${escape(v.ollama)}（指定 llama.cpp ${escape(v.pin)}） · rocWMMA ${escape(v.rocWMMA)}</p></section>`;
}
