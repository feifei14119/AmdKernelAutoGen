"""Controlled probes for the experimental RDNA3 shared execution queue.

New family: preserve all historical timing records. Even address slots are
training controls; odd slots and irregular windows are validation cases.
"""
from . import catalog, kernel


def cases():
    out = []
    for w in (catalog.REF_WMMA, 'wmma_i32_16x16x16_iu4'):
        for head in range(0, 64, 4):
            for k in (0, 1, 4, 8):
                out.append(kernel.Case(
                    f'qv3_{w}_h{head}_v{k}', [['v_add_f32'] * k for _ in range(16)],
                    wmma=w, align=head,
                    meta={'kind': 'queue_alignment', 'head': head, 'valu_count': k,
                          'split': 'validation' if head % 8 else 'training'}))
    for warm in (0, 1, 4, 8):
        for counts in ((0, 8, 1, 4), (7, 2, 0, 11)):
            tag = '_'.join(map(str, counts))
            out.append(kernel.Case(f'qv3_irregular_warm{warm}_{tag}',
                [['v_add_f32'] * k for k in counts * 4], warmup=warm, align=0,
                meta={'kind': 'queue_history', 'split': 'validation'}))
    return out


def evidence():
    import hashlib
    from . import analyze, paths
    families = ('wmma', 'wmma_steady', 'wmma_convergence_v2', 'wmma_queue_v3')
    return {
        'status': 'experimental observable model; physical queue size is not identified',
        'parameters': {
            'capacity/ingress': 'Joint WMMA/v_add_f32 transient stalls, short and long training loops',
            'service/transition': 'wmma_convergence_v2 tails: bare + VALU count + one mixed cycle',
            'branch': 'Historical loop PCs plus even 4-byte slots of queue_alignment controls',
            'accumulator_delay': 'Adjacent D-to-C chains: 18 versus 17 ATT cycles for F16',
        },
        'alignment_training_cases': [n for n, r in analyze.load('wmma_queue_v3').items()
                                     if r['meta']['split'] == 'training'],
        'raw_sha256': {f: hashlib.sha256(open(paths.raw_path(f), 'rb').read()).hexdigest()
                       for f in families if analyze.load(f)},
        'validation': 'Odd address slots and all irregular windows; random never used for selection',
        'limitations': ['IU4 entrance phase remains inaccurate',
                        'Memory, waits, dependent VALU and other opcodes use the legacy engine',
                        'Batch-launch conditions; no claim of isolated-wave performance'],
    }


def report(params=None):
    from collections import defaultdict
    from . import analyze, model
    counts = defaultdict(lambda: {'cases': 0, 'rows': 0, 'exact': 0, 'exact_cases': 0})
    rows = []
    for n, r in analyze.load('wmma_queue_v3').items():
        score = model.score_case(r, params)
        kind = 'iu4' if 'iu4' in r['wmma'] else 'f16'
        partition = r['meta']['split'] + '/' + kind
        for key in ('all', partition, r['meta']['kind'] + '/' + kind):
            c = counts[key]
            c['cases'] += 1
            c['rows'] += score['n']
            c['exact'] += score['exact']
            c['exact_cases'] += score['exact'] == score['n']
        rows.append({'case': n, 'partition': partition, 'jitter': r.get('jitter'), **score})
    return {'schema': 'wmma-queue-validation/3', 'evidence': evidence(),
            'counts': dict(counts), 'cases': rows}


if __name__ == '__main__':
    import os
    from . import paths
    result = report()
    paths.atomic_json(os.path.join(paths.RESULTS, 'wmma_queue_v3.json'), result)
    print(result['counts'])
