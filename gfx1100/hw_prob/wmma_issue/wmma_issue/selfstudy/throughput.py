"""Scoped RDNA3 steady throughput model, separate from transient issue prediction.

python3 -m selfstudy.throughput wmma_f32_16x16x16_f16 --valu 6

The historical predict() result is an ATT issue gap. For shader cycles use
predict_shader() or --unit sclk within the separate four-wave scope.

Scope: repeated identical WMMA + independent v_add_f32 instructions, Wave32,
with the register layout and batch-launch conditions of calibration_v2.
No prediction of individual issue offsets, dependent ALU work, or isolated-wave performance.
"""
import argparse
import json
import statistics
from . import analyze, calibration, paths, steady
import os


def derive(report=None):
    report = calibration.derive() if report is None else report
    out = {}
    for w, observations in report['wmma'].items():
        required = [observations.get(str(k), {}) for k in (0,1,2,4,8)]
        if not all(e.get('identified') for e in required):
            out[w] = {'identified':False, 'reason':'convergence checks incomplete'}
            continue
        gaps = {k: observations[str(k)]['value'] for k in (0,1,2,4,8)}
        slopes = [(gaps[b]-gaps[a])/(b-a) for a,b in ((1,2),(2,4),(4,8))]
        slope = statistics.median(slopes)
        penalty = gaps[1]-gaps[0]-slope
        if min(slopes)!=max(slopes) or slope < 0 or penalty < 0:
            out[w] = {'identified':False,'reason':'shared-throughput equation contradicted'}
            continue
        out[w] = {'identified':True,'bare':gaps[0],'valu_service':slope,'mixed_overhead':penalty,
                  'training_counts':[0,1,2,4,8], 'source_family':'wmma_convergence_v2'}
    return out


def predict(wmma, valu_count, parameters=None):
    if not isinstance(valu_count,int) or not 0 <= valu_count <= 16:
        raise ValueError('valu_count must be an integer in the measured range 0..16')
    parameters = load_parameters() if parameters is None else parameters
    p = parameters.get(wmma,{})
    if not p.get('identified'):
        raise ValueError('steady throughput is unidentified for '+wmma)
    return p['bare'] + valu_count*p['valu_service'] + (p['mixed_overhead'] if valu_count else 0)


def predict_shader(wmma, valu_count=0, *, grid=48, threads=128, wave_size=32, lds_bytes=49152):
    """Amortized SHADER_CYCLES per repeated group, not an issue timestamp.

    Only the 48-TG fixture with rotating accumulators, fixed matrix inputs,
    and the same independent v_add_f32 sequence as clock_probe is supported.
    """
    from .clock_model import shader_parameters
    data = shader_parameters()
    if (grid, threads, wave_size, lds_bytes) != (48, 128, 32, 49152):
        raise ValueError('unmeasured shader clock launch')
    if wmma not in data['matrix'] or type(valu_count) is not int:
        raise ValueError('unsupported WMMA form or count')
    cost = data['matrix'][wmma]['shader_cycles']
    if not valu_count:
        return cost
    mix = data['mixed']
    if wmma != mix['op'] or valu_count not in mix['counts']:
        raise ValueError('unmeasured mixed shader service')
    return cost + mix['transition'] + valu_count * mix['service']


def load_parameters():
    filename = os.path.join(paths.RESULTS, 'steady_throughput.json')
    if os.path.exists(filename):
        return json.load(open(filename))['parameters']
    return derive()


def holdout(parameters):
    rows = []
    for name,r in analyze.load('wmma_steady').items():
        m = r.get('meta', {})
        # Historical v3/5/6/7/10/12/16 were not used to derive the equation.
        import re
        match = re.search(r'_v(\d+)_steady16$',name)
        if not match or int(match[1]) in (0,1,2,4,8):
            continue
        result = steady.window(r)
        w = r['wmma']
        if not result.get('stable') or not parameters.get(w,{}).get('identified'):
            rows.append({'case':name,'scored':False,'reason':'unstable or unidentified'})
            continue
        prediction = predict(w,int(match[1]),parameters)
        rows.append({'case':name,'scored':True,'prediction':prediction,'measured':result['value'],
                     'exact':prediction==result['value']})
    return {'cases':len(rows),'scored':sum(r['scored'] for r in rows),
            'exact':sum(r.get('exact',False) for r in rows),'rows':rows}


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('wmma', nargs='?')
    ap.add_argument('--valu',type=int,default=0)
    ap.add_argument('--report',action='store_true')
    ap.add_argument('--unit', choices=('att','sclk'), default='att')
    a=ap.parse_args(argv)
    if a.unit == 'sclk':
        if not a.wmma or a.report:
            ap.error('--unit sclk requires a WMMA class without --report')
        print('steady group:', predict_shader(a.wmma,a.valu), 'sclk; gfx1100 wave32, 48 TG x 128 threads')
        return 0
    parameters=derive() if a.report else load_parameters()
    if a.report:
        report={'parameters':parameters,'holdout':holdout(parameters),
                'scope':__doc__, 'status':'experimental; batch launch, isolated-wave contention not excluded'}
        paths.atomic_json(os.path.join(paths.RESULTS,'steady_throughput.json'),report)
        print('held-out WMMA/VALU counts:',report['holdout']['exact'],'/',report['holdout']['scored'],
              '(total',report['holdout']['cases'],')')
    if a.wmma:
        print('steady gap:',predict(a.wmma,a.valu,parameters),'ATT ticks; predicted issue spacing only, not shader cycles')
    return 0


if __name__=='__main__':
    main()
