"""Controlled RDNA3 calibration, independent of the historical WMMA-window fit.

Each parameter retains its observations and identification preconditions.
Unidentified parameters are reported, never silently interpreted as zero.
"""
from collections import defaultdict
import json
import os
import statistics
from . import analyze, catalog, kernel, paths, steady

WAIT = '!s_waitcnt_depctr depctr_va_vdst(0)'


def wait_for(counter):
    if counter == 'storecnt':
        return '!s_waitcnt_vscnt null, 0'
    if counter in ('dscnt', 'kmcnt', 'lgkmcnt'):
        return '!s_waitcnt lgkmcnt(0)'
    if counter in ('loadcnt', 'vmcnt'):
        return '!s_waitcnt vmcnt(0)'
    raise ValueError('unhandled counter ' + counter)


def standalone_cases():
    out = []
    classes = [x for x,c in catalog.C.items() if c.family in ('valu','salu','smem','lds','vmem')]
    for rep in range(2):
        for wait in [WAIT, '!s_waitcnt lgkmcnt(0)', '!s_waitcnt vmcnt(0)', '!s_waitcnt_vscnt null, 0']:
            tag = ['alu','lgkm','vm','vs'][[WAIT, '!s_waitcnt lgkmcnt(0)', '!s_waitcnt vmcnt(0)', '!s_waitcnt_vscnt null, 0'].index(wait)]
            out.append(kernel.Case(f'cv2_control_{tag}_r{rep}', stream=[wait, wait],
                meta={'kind': 'wait_control', 'wait': wait, 'repeat': rep}))
        for x in classes:
            c = catalog.C[x]
            if c.family in ('valu','salu'):
                for n in (8,16,32):
                    out.append(kernel.Case(f'cv2_rate_{x}_n{n}_r{rep}', stream=[WAIT]+[x]*n+[WAIT],
                        meta={'kind':'rate','x':x,'n':n,'repeat':rep}))
            wait = wait_for(c.counter) if c.counter else WAIT
            if c.family == 'salu':
                continue  # va_vdst does not measure scalar completion.
            for n in (1,16):
                out.append(kernel.Case(f'cv2_latency_{x}_n{n}_r{rep}', stream=[wait]+[x]*n+[wait],
                    meta={'kind':'latency','x':x,'n':n,'wait':wait,'repeat':rep}))
        for x in catalog.names('wmma'):
            for n in (1,4):
                out.append(kernel.Case(f'cv2_latency_{x}_n{n}_r{rep}', stream=[WAIT]+[x]*n+[WAIT],
                    meta={'kind':'latency','x':x,'n':n,'wait':WAIT,'repeat':rep}))
        for dep in (False, True):
            for gap in (0,1,2,4,8):
                items = ['!s_mov_b64 s[16:17], s[8:9]'] + ['s_nop0']*gap
                items += ['!global_load_dword v192, v0, s[16:17]' if dep else '!global_load_dword v192, v0, s[8:9]',
                          '!s_waitcnt vmcnt(0)']
                out.append(kernel.Case(f'cv2_sgpr_dep{int(dep)}_gap{gap}_r{rep}', stream=items,
                    meta={'kind':'sgpr_control','dependent':dep,'gap':gap,'repeat':rep}))
    return out


def convergence_cases():
    return [kernel.Case(f'wc2_{w}_v{k}_g{windows}_r{rep}', [['v_add_f32']*k for _ in range(windows)], wmma=w,
                meta={'kind':'wmma_convergence','wmma':w,'valu_count':k,'windows':windows,'repeat':rep})
            for rep in range(2) for w in catalog.names('wmma') for k in (0,1,2,4,8) for windows in (8,16,32)]


def derive():
    rates, latency, controls, convergence, sgpr = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list), []
    for name,r in analyze.load('calibration_v2').items():
        m = r['meta']
        if r.get('error'):
            continue
        items = [x for x in r['rows'] if x['role']=='item']
        times = [x['issue'] for x in items]
        if not times or any(t is None for t in times):
            continue
        if m['kind']=='rate':
            ops = [x['issue'] for x in items if x['cls']==m['x']]
            estimate = steady.tail([b-a for a,b in zip(ops,ops[1:])])
            rates[m['x']].append(dict(estimate, case=name, length=m['n'], repeat=m['repeat']))
        elif m['kind']=='wait_control':
            controls[m['wait']].append(times[-1]-times[0])
        elif m['kind']=='latency':
            latency[m['x']].append({'case':name,'n':m['n'],'wait':m['wait'],
                                   'observed_span':times[-1]-times[1], 'issues':times[1:-1],
                                   'repeat':m['repeat']})
        elif m['kind']=='sgpr_control':
            sgpr.append({'case':name, **m, 'load_issue': times[-2]-times[0]})
    wm = {}
    for name,r in analyze.load('wmma_convergence_v2').items():
        m = r['meta']
        convergence[(m['wmma'],m['valu_count'])].append(dict(steady.window(r), case=name,
                                            windows=m['windows'], repeat=m['repeat']))
    for (w,k), values in convergence.items():
        # At least two lengths and independent repetitions; compare long tails.
        long = [e for e in values if e['windows'] >= 16]
        evidence = steady.agree(long, minimum=4)
        if len({e['windows'] for e in long}) < 2 or len({e['repeat'] for e in long}) < 2:
            evidence = {'identified':False,'reason':'need two lengths and repetitions','estimates':long}
        wm.setdefault(w,{})[str(k)] = evidence
    rate_results = {}
    for x, es in rates.items():
        rate_results[x] = steady.agree(es, minimum=6)
    lat_results = {}
    for x, obs in latency.items():
        singles = [o for o in obs if o['n']==1]
        estimates = []
        for o in singles:
            baseline = controls[o['wait']]
            valid = len(baseline)>=2 and max(baseline)==min(baseline)
            estimates.append({'stable':valid, 'value':o['observed_span']-statistics.median(baseline) if valid else None,
                              'case':o['case'], 'control':baseline})
        lat_results[x] = dict(steady.agree(estimates, minimum=2), observations=obs,
                              meaning='producer ATT issue to wait release minus measured idle-wait cost')
    return {'schema':'wmma-calibration/2','target':paths.TARGET,'rates':rate_results,'latencies':lat_results,
            'wmma':wm, 'sgpr_controls':sgpr,
            'limitations':['Wait-release latency is an observable, not necessarily execution latency.',
                           'Steady throughput does not determine transient dispatch or WMMA/VALU issue offsets.']}


def main():
    report=derive()
    paths.atomic_json(os.path.join(paths.RESULTS,'calibration_v2.json'), report)
    print('identified rates:',sum(v['identified'] for v in report['rates'].values()),'/',len(report['rates']))
    print('identified wait-release latencies:',sum(v['identified'] for v in report['latencies'].values()),'/',len(report['latencies']))
    print('WMMA convergence:',sum(v['identified'] for ks in report['wmma'].values() for v in ks.values()),'/',sum(len(ks) for ks in report['wmma'].values()))


if __name__=='__main__':
    main()
