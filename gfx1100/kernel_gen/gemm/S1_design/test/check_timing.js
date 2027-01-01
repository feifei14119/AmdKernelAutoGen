
const assert=require("node:assert/strict");
const examples=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
let overlap=false, stalled=false;
for (const data of examples) {
    for (const n of new Set([1,2,data.rounds])) {
        if (n>data.rounds) continue;
        const out=expandPipeline(data,n);
        assert.equal(out.tiles,Math.min(data.tiles,n*data.tiles_per_round));
        const store=out.nodes.at(-1);
        assert.equal(store.step.op,"global_store");
        assert.equal(store.deps[0].q,out.tiles-1);
        assert.equal(out.finish,store.time.ready);
        if (data.rings) {
            const cells=store.deps.flatMap(e=>e.step.acc_indices).sort((a,b)=>a-b);
            assert.deepEqual(cells,Array.from({length:data.wave_repeat_mn[0]*data.wave_repeat_mn[1]},(_,i)=>i));
        }
        for (const e of out.nodes) {
            const t=e.time;
            assert.ok(Number.isFinite(t.ready) && t.start>=0);
            assert.ok(t.ready>=t.start+e.cost.ready_after-1e-7);
            assert.ok(Math.abs(t.issueEnd+t.covered+t.exposed-t.ready)<1e-6);
            assert.ok(Math.abs(t.gaps.reduce((s,[a,b])=>s+b-a,0)-t.exposed)<1e-6);
            overlap ||= t.covered>0;
            stalled ||= t.blocked>0;
            for (const p of e.deps) {
                const due=e.release.has(p) ? p.time.start+(p.cost.source_issue_end ?? p.cost.span) :
                    p.cost.acc_reuse && e.cost.acc_reuse ? p.time.start+p.cost.acc_reuse : p.time.ready;
                assert.ok(t.start>=due-1e-7);
            }
        }
        for (const k of ["发射","计算","同步"]) {
            let free=0;
            for (const e of [...out.nodes].sort((a,b)=>a.time.start-b.time.start)) {
                const cost=e.cost.services[k];
                if (cost) {
                    assert.ok(e.time.start>=free-1e-7);
                    free=e.time.start+cost;
                }
            }
        }
    }
}
assert.ok(overlap && stalled);
