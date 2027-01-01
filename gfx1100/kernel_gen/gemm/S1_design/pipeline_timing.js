// A finite example, independent of ranking. Times stay in GFX cycles.
// The IR already identifies all producers, including loop-carried releases.
function scheduleExample(execution, batch, coreSteps) {
    const free=new Map(), busy=[], math=op=>op==="wmma" || op==="fma";
    const available=k=>free.get(k) || 0;
    const launch=new Set(["发射","计算","同步"]);
    let floor=0, lastDS=0;
    for (const band of execution.bands) {
        band.start=floor;
        // Like the finite bound, keep per-TileK issue boundaries. An asynchronous
        // transfer can remain outstanding across any number of these boundaries.
        const chunks=new Map();
        for (const e of band.members) {
            const part=e.phase==="coreloop" ? Math.floor(e.index*batch/coreSteps) : 0;
            if (!chunks.has(part)) chunks.set(part,[]);
            chunks.get(part).push(e);
        }
        for (const chunk of chunks.values()) {
            const pending=new Set(chunk);
            let end=floor;
            while (pending.size) {
                // Greedy list scheduling, breaking ties by the reference IR index.
                let best=null;
                for (const e of pending) {
                    if (e.deps.some(p=>!p.time)) continue;
                    const services=e.cost.services;
                    let dep=0, lastIssue=0;
                    for (const p of e.deps) {
                        const t=p.time;
                        const required=e.release.has(p) ? t.start+(p.cost.source_issue_end ?? p.cost.span) :
                            math(p.step.op) && math(e.step.op) ? t.start+p.cost.acc_reuse : t.ready;
                        dep=Math.max(dep,required);
                        lastIssue=Math.max(lastIssue,t.issueEnd);
                    }
                    if (e.step.max_outstanding===0) dep=Math.max(dep,lastDS);
                    let resource=floor;
                    for (const k of launch) if (services[k]) resource=Math.max(resource,available(k));
                    const start=Math.max(resource,dep);
                    if (!best || start<best.start) best={e,start,dep,resource,lastIssue};
                }
                if (!best) throw Error("时间轴缺少可调度的前驱");
                const {e,start,dep,resource,lastIssue}=best;
                pending.delete(e);
                const issueEnd=start+e.cost.span;
                let ready=start+e.cost.ready_after;
                for (const [name,work] of Object.entries(e.cost.services)) {
                    if (!work) continue;
                    // Reserve aggregate shared issue / compute / barrier demand at
                    // launch. Model asynchronous channels as parallel FIFO servers.
                    const channel=name==="显存读" || name==="显存写" ? "显存读写" : name;
                    const finish=Math.max(available(channel),start)+work;
                    free.set(channel,finish);
                    if (!launch.has(channel)) ready=Math.max(ready,finish);
                }
                if (e.step.op==="ds_read" || e.step.op==="ds_write") lastDS=Math.max(lastDS,ready);
                e.time={start,issueEnd,ready,dep,resource,
                    wait:Math.max(0,dep-Math.max(floor,lastIssue)),
                    blocked:Math.max(0,dep-resource)};
                if (issueEnd>start) busy.push([start,issueEnd]);
                end=Math.max(end,issueEnd);
            }
            floor=end;
        }
        band.end=floor;
    }
    // Merge issue/compute spans before measuring the overlap of each latency
    // tail. Intersecting tails can share covered time, so never sum per-step gaps.
    const union=[];
    for (const [a,b] of busy.sort((x,y)=>x[0]-y[0])) {
        const prev=union.at(-1);
        if (prev && a<=prev[1]) prev[1]=Math.max(prev[1],b);
        else union.push([a,b]);
    }
    let finish=floor;
    for (const e of execution.nodes) {
        const t=e.time;
        finish=Math.max(finish,t.ready);
        let covered=0, cursor=t.issueEnd;
        t.gaps=[];
        if (t.ready>t.issueEnd) {
            let lo=0,hi=union.length;
            while (lo<hi) {
                const i=(lo+hi)>>1;
                if (union[i][1]<=t.issueEnd) lo=i+1; else hi=i;
            }
            for (let i=lo;i<union.length && union[i][0]<t.ready;i++) {
                const [a,b]=union[i];
                if (cursor<a) t.gaps.push([cursor,a]);
                covered+=Math.min(b,t.ready)-Math.max(a,t.issueEnd);
                cursor=b;
            }
            if (cursor<t.ready) t.gaps.push([cursor,t.ready]);
        }
        t.covered=covered;
        t.exposed=Math.max(0,t.ready-t.issueEnd-covered);
    }
    execution.bands.at(-1).end=finish;
    execution.finish=finish;
}

function expandPipeline(data,rounds) {
    const batch=data.tiles_per_round, bk=data.block_mnk[2], slices=bk/data.sub_k;
    const signature=ref=>ref.join("/");
    const k=Math.min(data.problem.k,rounds*batch*bk);
    const tiles=Math.ceil(k/bk), nodes=[], bands=[], issued=new Map();
    for (let g=-1;g<=rounds;g++) {
        const phase=g<0 ? "prologue" : g===rounds ? "epilogue" : "coreloop";
        // The frozen epilogue references the last real TileK, even for a partial final batch.
        const base=g===rounds ? (data.rounds-1)*batch + tiles-data.tiles : Math.max(0,g)*batch;
        const members=[];
        for (const [index,step] of data.phases[phase].entries()) {
            const [name,offset,sub]=step.id, q=base+offset;
            if (q>=tiles) continue;
            const deps=[], release=new Set();
            // Shortening a partial launch can change the final partition.
            // Recompute store consumers from the last displayed sub-K.
            const after=step.op==="global_store" && data.rings && tiles!==data.tiles
                ? nodes.filter(e=>e.q===tiles-1 && e.sub===slices-1 && e.step.acc_indices)
                    .map(e=>[e.ref[0],e.q-base,e.sub])
                : step.after;
            for (const [tag,delta,s] of after) {
                let ref=[tag,base+delta,s];
                if ((step.op==="wmma" || step.op==="fma") && tag.startsWith("acc") && ref[1]<0) ref=["zero",0,0];
                if (ref[1]<0 || ref[1]>=tiles) continue;
                const target=issued.get(signature(ref));
                if (!target) throw Error("缺少生产步骤 "+signature(ref));
                deps.push(target);
                if (step.after_issue?.some(x=>x[0]===tag && x[1]===delta && x[2]===s)) release.add(target);
            }
            const depth=data.fragment_depths?.[step.operand]?.[step.fragment] ?? data.fragment_sets;
            const ring=data.rings?.[step.operand];
            const slots={copy:q%Math.max(1,ring?.copy ?? data.copy_slots),
                lds:q%Math.max(1,ring?.lds ?? data.lds_slots),frag:(q*slices+sub)%depth};
            const operand=text=>text.replace(/\{(copy|lds|frag)\}/g,(_,key)=>slots[key]);
            const sources=text=>{
                const match=/^Vfrag_([AB])\[slot\]/.exec(text);
                if (!match) return [operand(text)];
                const side=match[1];
                const n=data.wave_repeat_mn[1];
                return data.fragment_depths[side].flatMap((d,i)=>{
                    if (step.acc_indices && !step.acc_indices.some(k=>(side==="A"?Math.floor(k/n):k%n)===i)) return [];
                    return [`Vfrag_${side}[${(q*slices+sub)%d}][${i}]`];
                });
            };
            const ref=[name,q,sub], key=signature(ref);
            const e={g,phase,index,release,cost:data.model_timing?.phases[phase][index],step,ref,key,q,sub,seq:members.length+1,deps,src:step.src.flatMap(sources),dst:step.dst.map(operand)};
            members.push(e); nodes.push(e); issued.set(key,e);
        }
        bands.push({g,members});
    }
    // Reverse adjacency: every consumer that waits on this step.
    for (const e of nodes) e.users=[];
    for (const e of nodes) for (const target of e.deps) target.users.push(e);
    let ldsLive=0;
    for (const e of nodes) {
        e.ldsBefore=ldsLive;
        ldsLive+=e.step.usage?.lds_live_delta_B ?? 0;
        e.ldsAfter=ldsLive;
    }
    const result={rounds,k,tiles,bands,nodes,issued};
    if (data.model_timing) scheduleExample(result,batch,data.phases.coreloop.length);
    return result;
}
