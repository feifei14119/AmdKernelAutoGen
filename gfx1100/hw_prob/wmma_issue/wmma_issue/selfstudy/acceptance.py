"""Machine-enforced release gate; execution is distinct from validation."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from . import catalog, evaluate, experiments, paths, provenance


def load(name):
    path = os.path.join(paths.RESULTS, name)
    return json.load(open(path)) if os.path.exists(path) else {}


def test_signature():
    root = Path(paths.PROJECT)
    return provenance.digest({"source": provenance.source_hash(), "environment": provenance.environment(),
        "tests": {p.name: provenance.file_hash(p) for p in sorted((root/'tests').glob('*.py'))}})


def assess(require_tests=True):
    per, cases = evaluate.evaluate()
    totals = [sum(v[i] for v in per.values()) for i in range(5)]
    ratio = totals[3] / max(1, totals[2])
    failures = [{"family": f, "case": n, "error": str(s['first_bad'])} for _, n, f, s in cases
                if s.get('first_bad') and s['first_bad'][0] == 'exception']
    coverage = {}
    for family in experiments.FAMILIES:
        eligible, plan = experiments.plan(family)
        raw = paths.load_raw(family)
        missing, invalid, legacy, stale = [], [], [], []
        for c in eligible:
            r = raw.get(c.name)
            if r is None:
                missing.append(c.name)
            elif r.get('error') or not r.get('rows') or r.get('quality', {}).get('valid') is False:
                invalid.append(c.name)
            elif not r.get('provenance'):
                legacy.append(c.name)
            elif (r['provenance'].get('schema') != provenance.SCHEMA or
                  r['provenance'].get('case_signature') != provenance.case_signature(c) or
                  r['provenance'].get('environment_hash') != provenance.digest(provenance.environment())):
                stale.append(c.name)
        coverage[family] = {**plan, 'recorded': len(raw), 'missing': missing, 'invalid': invalid,
                            'legacy': legacy, 'stale': stale}
    hardware = load('wmma_hw.json')
    classes = catalog.names('wmma')
    hardware_ok = bool(classes) and all(hardware.get(c) == 'ok' for c in classes)
    smoke = load('smoke.json')
    smoke_ok = bool(classes) and all(smoke.get(c, {}).get('ok') for c in classes)
    hazard = load('wmma_hazard.json')
    mode = 'launch' if paths.TARGET == 'gfx1100' else 'mode2'
    hazards = hazard.get(mode, {})
    hazard_ok = bool(classes) and all(hazards.get(c) and all(r.get('sensitive') and r.get('ref_stable')
                            for r in hazards[c].values()) for c in classes)
    reasons = []
    if not totals[2] or ratio < .9:
        reasons.append('row exact below 90% or no scored rows')
    if failures:
        reasons.append('model scoring exceptions')
    if load('knowledge.json').get('unvalidated_mechanisms'):
        reasons.append('unvalidated model mechanisms: ' + ', '.join(load('knowledge.json')['unvalidated_mechanisms']))
    for key in ('missing','invalid','legacy','stale'):
        count = sum(len(v[key]) for v in coverage.values())
        if count:
            reasons.append('{} {} timing records'.format(count, key))
    # Also count invalid records outside the current eligible plan.
    capture_errors = [(f, n) for f in paths.raw_families() for n, r in paths.load_raw(f).items() if r.get('error') or not r.get('rows')]
    if capture_errors:
        reasons.append('recorded capture errors')
    if not hardware_ok:
        reasons.append('hardware execution coverage incomplete or failed')
    if paths.TARGET == 'gfx1100' and not smoke_ok:
        reasons.append('independent WMMA arithmetic checks missing or failed')
    if not hazard_ok:
        reasons.append('hazard coverage missing, insensitive or unstable')
    tests = load('test_receipt.json')
    if require_tests and (not tests.get('passed') or tests.get('signature') != test_signature()):
        reasons.append('passing tests for current source/toolchain required')
    passed = not reasons
    return {'schema': 'wmma-acceptance/1', 'target': paths.TARGET,
            'status': 'validated' if passed else 'experimental', 'passed': passed, 'reasons': reasons,
            'row_exact': ratio, 'required_row_exact': .9, 'rows': totals[2], 'exact_rows': totals[3],
            'coverage': coverage, 'scoring_errors': failures, 'capture_errors': capture_errors,
            'checks': {'hardware': hardware_ok, 'arithmetic': smoke_ok, 'hazards': hazard_ok, 'tests': tests},
            'per_family': {f: {'cases': v[0], 'rows': v[2], 'row_exact': v[3]/max(1,v[2])} for f,v in per.items()}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--experimental', action='store_true', help='write an experimental report even if gate fails')
    ap.add_argument('--run-tests', action='store_true')
    a = ap.parse_args(argv)
    if a.run_tests:
        root = Path(paths.PROJECT)
        cmd = [sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
               'tests', '--run-environment-checks']
        # tests check source + toolchain against the bundled data; SELFSTUDY_RESULTS is per-arch
        env = {k: v for k, v in os.environ.items() if not k.startswith('SELFSTUDY_')}
        rc = subprocess.call(cmd, cwd=root, env=env)
        paths.atomic_json(os.path.join(paths.RESULTS, 'test_receipt.json'),
                          {'passed': rc == 0, 'signature': test_signature(), 'command': cmd})
    report = assess()
    paths.atomic_json(os.path.join(paths.RESULTS, 'acceptance.json'), report)
    print('{}: {}; row exact {:.2%}'.format(paths.TARGET, report['status'], report['row_exact']))
    for reason in report['reasons']:
        print('  ' + reason)
    return 0 if report['passed'] or a.experimental else 1


if __name__ == '__main__':
    sys.exit(main())
