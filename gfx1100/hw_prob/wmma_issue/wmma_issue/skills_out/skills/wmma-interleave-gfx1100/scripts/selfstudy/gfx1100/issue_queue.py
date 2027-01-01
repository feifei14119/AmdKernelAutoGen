"""Experimental ATT issue predictor with a shared WMMA/VALU execution queue.

These are observable-model parameters, not asserted physical FIFO dimensions.
Scope is deliberately checked from instructions and register dataflow, never
from case names, family names, measured timestamps or measured iteration time.
Memory, waits and dependent VALU retain the legacy experimental predictor.
IU4 uses its measured service interval; its entrance phase remains inaccurate.
"""
import re
from . import catalog


def parameters():
    return {'enabled': True, 'capacity': 8, 'ingress': 7, 'idle_wmma': 1,
            'valu_to_wmma': 1, 'branch_base': 17, 'branch_halfline': 1,
            'branch_split_wmma': 1, 'iterations': 9,
            'independent_salu': True, 'accumulator_reuse': True,
            'accumulator_delay': 1, 'iu4': True,
            'valu_service': {'v_add_f32': 1}}


def prepare(seq, p, norm, vregs):
    if not p.get('enabled'):
        return None
    ops, ws, wd, vd, sources = [], set(), set(), set(), set()
    last_dst = None
    counts = {}
    scalar_writes, scalar_reads = set(), set()
    for x in seq:
        a = norm(x)
        text = (x.get('text', '') if isinstance(x, dict) else
                x[1:] if x.startswith('!') else '')
        if not text and a['cls'] in catalog.C:
            count = counts.get(a['cls'], 0)
            text = catalog.get(a['cls']).render(count % 8 if a['unit'] == 'wmma' else count)
            counts[a['cls']] = count + 1
        mn = text.split()[0] if text else ''
        dst, src = vregs(text)
        acc = []
        if a['unit'] == 'wmma':
            if ('iu4' in a['cls'] and not p.get('iu4')) or (not p.get('accumulator_reuse') and
                                    last_dst is not None and set(dst) & last_dst):
                return None
            ws.add(a['cls'])
            wd.update(dst)
            # WMMA C is allowed to accumulate; A/B must be independent.
            operands = text.split(',')
            sources.update(vregs('v_dummy v255, ' + ','.join(operands[1:3]))[1])
            acc = vregs('v_dummy v255, ' + ','.join(operands[3:]))[1]
            last_dst = set(dst)
        elif a['unit'] == 'valu' and mn in p['valu_service']:
            if re.search(r'\bs(?:\d+|\[)', text):
                return None
            vd.update(dst)
            sources.update(src)
        elif a['unit'] == 'branch':
            if mn != 's_cbranch_scc1':
                return None
        elif a['unit'] == 'salu':
            if not (text.startswith('s_add_i32 s32, s32, 1') or text.startswith('s_cmp_lt_u32 s32,')):
                match = re.fullmatch(r's_add_u32 s(\d+), s(\d+), s(\d+)', text)
                if not p.get('independent_salu') or not match:
                    return None
                scalar_writes.add(int(match[1]))
                scalar_reads.update((int(match[2]), int(match[3])))
        else:
            return None
        ops.append((a, x, mn, dst, acc))
    if (len(ws) != 1 or sources & (wd | vd) or wd & vd or
            scalar_reads & scalar_writes or 32 in scalar_writes):
        return None
    return ops


def run(ops, p, params, state):
    out, reasons = [], []
    pending = []
    end, previous = -10**6, ''
    head = None
    at_head = True
    for a, x, mn, dst, acc in ops:
        addr = x.get('addr') if isinstance(x, dict) else None
        if at_head:
            head = addr
            at_head = False
        t = state.t + 1
        pending = [c for c in pending if c > t]
        why = ''
        if len(pending) >= p['capacity']:
            t = max(t, pending[len(pending) - p['capacity']])
            pending = [c for c in pending if c > t]
            why = 'shared WMMA/VALU queue full'
        issue = t
        if a['unit'] in ('wmma', 'valu'):
            w = a['unit'] == 'wmma'
            ready = end + (p['valu_to_wmma'] if previous.startswith('v_') and w else 0)
            start = max(t + p['ingress'], ready)
            if w and ready < t + p['ingress']:
                start += p['idle_wmma']
            if w and p.get('accumulator_reuse'):
                start = max([start] + [state.ready.get(r, -10**6) + p.get('accumulator_delay', 1) for r in acc])
            cost = params['wmma'][a['cls']]['interval'] if w else p['valu_service'][mn]
            end = start + cost
            pending.append(end)
            previous = 'wmma' if w else mn
            state.be_last = start
            state.alu.append(end)
            for r in dst:
                state.ready[r] = end
            if w:
                state.last_w = (t, a['cls'])
                state.be_w = (start, a['cls'])
        elif a['unit'] == 'branch':
            # Address affects loop re-entry, not the ATT time of the branch.
            # With no static PC use the first-half aligned assumption explicitly.
            h = (head or 0) % 64
            t += p['branch_base'] + p['branch_halfline'] * (h // 32)
            t += p['branch_split_wmma'] * (h % 16 == 12)
            why = 'loop re-entry phase' + (' (PC unknown: assumed aligned)' if head is None else '')
            head = None
            at_head = True
        state.t = t
        state.prev, state.prev_t = a, issue
        out.append(issue)
        reasons.append(why)
    state.queue_engine = 'gfx1100-shared-v3'
    state.queue_pending = pending
    return out, reasons, state
