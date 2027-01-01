"""Scoped RDNA3 steady throughput model, separate from transient issue prediction.

python3 -m selfstudy.gfx1100.throughput wmma_f32_16x16x16_f16 --valu 6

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
    a=ap.parse_args(argv)
    parameters=derive() if a.report else load_parameters()
    if a.report:
        report={'parameters':parameters,'holdout':holdout(parameters),
                'scope':__doc__, 'status':'experimental; batch launch, isolated-wave contention not excluded'}
        paths.atomic_json(os.path.join(paths.RESULTS,'steady_throughput.json'),report)
        print('held-out WMMA/VALU counts:',report['holdout']['exact'],'/',report['holdout']['scored'],
              '(total',report['holdout']['cases'],')')
    if a.wmma:
        print('steady gap:',predict(a.wmma,a.valu,parameters),'ATT cycles; batch-launch calibration scope')
    return 0


if __name__=='__main__':
    main()
