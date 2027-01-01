"""Read-only diagnosis of WMMA prediction errors; no fitting or GPU work.

    python3 -B -m selfstudy.gfx1100.diagnose --out /tmp/wmma-diagnosis.json

Exact rows, capture jitter and steady throughput have different denominators.
The zero-jitter partition is diagnostic only: it never replaces ALL scoring.
"""
import argparse
from collections import Counter
import hashlib
import os

from . import analyze, evaluate, model, paths, steady, throughput


FAMILIES = ('wmma', 'wmma_steady', 'wmma_convergence_v2')


def _count():
    return {'cases': 0, 'rows': 0, 'exact': 0}


def _add(count, score):
    count['cases'] += 1
    count['rows'] += score['n']
    count['exact'] += score['exact']


def _hash(filename):
    with open(filename, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def diagnose():
    params = model.load_params()
    per_family, cases = evaluate.evaluate(params=params)
    total = [sum(v[i] for v in per_family.values()) for i in range(5)]
    report = {
        'schema': 'wmma-diagnosis/1', 'target': paths.TARGET,
        'meaning': 'Exact ATT issue-row matches, not statistical confidence intervals.',
        'all': {'cases': total[0], 'exact_cases': total[1], 'rows': total[2], 'exact': total[3]},
        'scoring_exceptions': [name for _, name, _, s in cases
                               if s.get('first_bad') and s['first_bad'][0] == 'exception'],
        'capture_errors': [(f, n) for f in analyze.families() for n, r in analyze.load(f).items()
                           if r.get('error') or not r.get('rows')],
        'source_sha256': {paths.raw_path(f): _hash(paths.raw_path(f)) for f in analyze.families()},
        'families': {}, 'examples': [],
    }
    if os.path.exists(paths.KNOWLEDGE):
        report['source_sha256'][paths.KNOWLEDGE] = _hash(paths.KNOWLEDGE)
    for family in FAMILIES:
        records = analyze.load(family)
        stats = {k: _count() for k in ('all', 'zero_jitter', 'nonzero_jitter', 'unknown_jitter')}
        stats.update(stable_tails=0, scoring_errors=[], capture_errors=[])
        without_warm = _count()
        for name, record in records.items():
            if record.get('error') or not record.get('rows'):
                stats['capture_errors'].append(name)
                continue
            try:
                score = model.score_case(record, params)
                _add(without_warm, model.score_case(record, params, roles=('W', 'item', 'sentinel')))
            except Exception as e:
                # Keep measured rows in the denominator even on a scoring failure.
                score = {'n': sum(x.get('issue') is not None and x.get('role') in
                                 ('W', 'item', 'sentinel', 'warm') for x in record['rows']), 'exact': 0}
                _add(without_warm, {'n': sum(x.get('issue') is not None and x.get('role') in
                                            ('W', 'item', 'sentinel') for x in record['rows']), 'exact': 0})
                stats['scoring_errors'].append({'case': name, 'error': str(e)})
            _add(stats['all'], score)
            jitter = record.get('jitter')
            partition = 'unknown_jitter' if jitter is None else 'zero_jitter' if jitter == 0 else 'nonzero_jitter'
            _add(stats[partition], score)
            stats['stable_tails'] += steady.window(record)['stable']
        stats['excluding_warm_diagnostic_only'] = without_warm
        report['families'][family] = stats
    wmma = 'wmma_f32_16x16x16_f16'
    records = analyze.load('wmma_steady')
    for k in (0, 1, 2, 4, 8, 16):
        name = f'w_f32_16x16x16_f16_v{k}_steady16'
        record = records.get(name)
        if not record or record.get('error'):
            report['examples'].append({'case': name, 'error': 'missing or invalid capture'})
            continue
        pred, meas, rows = model.predict_case(record, params)
        wp = [p for p, row in zip(pred, rows) if row['role'] in ('W', 'sentinel')]
        groups = {str(g): [c for _, c in analyze.steady(record, g)['c']] for g in (0, 1, 4, 12)}
        report['examples'].append({
            'case': name, 'valu_count': k, 'jitter': record.get('jitter'),
            'measured_w_gaps': record['w_gaps'], 'measured_tail': steady.window(record),
            'predicted_w_gaps': [b-a for a, b in zip(wp, wp[1:])],
            'measured_item_offsets': groups, 'score': model.score_case(record, params),
            'wmma_rows': [{'group': row['group'], 'predicted': p, 'measured': m}
                          for p, m, row in zip(pred, meas, rows) if row['role'] in ('W', 'sentinel')],
        })
    report['example_parameters'] = params['wmma'][wmma]
    scoped = throughput.derive()
    holdout = throughput.holdout(scoped)
    report['steady_throughput'] = {'parameters': scoped,
                                   'holdout': {k: v for k, v in holdout.items() if k != 'rows'}}
    from . import hazard
    stored = hazard.load()
    report['historical_entry_mode'] = stored.get('entry_mode')
    report['hazards'] = {}
    for test in ('da', 'db', 'dc', 'd_valu0', 'd_valuN', 'va', 'vb', 'vc'):
        records = [ts[test] for ts in stored.get('launch', {}).values() if test in ts]
        report['hazards'][test] = {
            'cases': len(records), 'sensitive': sum(bool(r.get('sensitive')) for r in records),
            'ref_stable': sum(bool(r.get('ref_stable')) for r in records),
            'min_safe': {f: dict(Counter(str(r.get(f+'_min_safe')) for r in records))
                         for f in ('v_nop', 'v_add', 'v_exp', 's_nop')},
        }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', help='write the derived report, leaving raw measurements untouched')
    args = parser.parse_args(argv)
    report = diagnose()
    for label, count in [('ALL', report['all'])] + [
            (f'{f}/{part}', report['families'][f][part]) for f in FAMILIES for part in ('all', 'zero_jitter')]:
        print(f"{label}: {count['cases']} cases, {count['exact']}/{count['rows']} exact rows "
              f"({100*count['exact']/max(1,count['rows']):.2f}%)")
    holdout = report['steady_throughput']['holdout']
    print('Scoped steady holdout:', holdout)
    if args.out:
        paths.atomic_json(args.out, report)
        print('wrote', args.out)
    return 1 if report['capture_errors'] or report['scoring_exceptions'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
