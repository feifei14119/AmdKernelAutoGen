"""Framework contracts, independent of GPU and installed assembler behavior."""
import importlib
import io
import json
from subprocess import CompletedProcess
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest


@pytest.fixture
def arch():
    return lambda name: importlib.import_module('selfstudy.' + name)


def test_dependency_counterexamples(arch):
    opt = arch('optimize')
    samples = [
        's_mov_b64 s[8:9], s[40:41]\nglobal_load_b32 v64, v0, s[8:9]',
        'v_dual_add_f32 v128, v40, v41 :: v_dual_mul_f32 v129, v42, v43\nv_add_f32 v130, v128, v41',
        'v_mov_b32 v40, v41\nds_write_b32 v0, v40',
        's_mov_b64 exec, s[8:9]\nv_add_f32 v128, v40, v41',
        's_mov_b32 m0, s8\nds_load_b32 v64, v0',
    ]
    for src in samples:
        old, _, _ = opt.parse(src)
        assert opt.must_order(*old)
        assert opt.check(old, list(reversed(old)))
    old, _, _ = opt.parse('v_unknown_operation v0, v1\nv_add_f32 v128, v40, v41')
    assert opt.must_order(*old)
    assert opt.check(old, list(reversed(old)))


def test_evaluator_keeps_failed_rows_and_family_identity(arch):
    ev = arch('evaluate')
    records = {'same_name': {'rows': [{'issue': 0, 'role': 'item'}] * 10}}
    with patch.object(ev.A, 'load', return_value=records), patch.object(ev.M, 'score_case', side_effect=[
        {'n': 10, 'abs': 0, 'exact': 10, 'first_bad': None}, RuntimeError('failure')
    ]):
        per, cases = ev.evaluate(['good', 'bad'])
    assert sum(v[2] for v in per.values()) == 20
    assert sum(v[3] for v in per.values()) == 10
    assert len(cases) == 2
    assert cases[0][-1]['first_bad'][0] == 'exception'


def test_measured_instruction_needs_prediction(arch):
    model = arch('model')
    with patch.object(model, 'predict_case', return_value=([None], [3], [{'role': 'item', 'text': 'v_add'}])):
        with pytest.raises(ValueError, match='no prediction'):
            model.score_case({})


def test_assembler_rejections_and_fatal_errors(arch):
    asm, isa, target = arch('assembler'), arch('isa'), arch('target')
    rejected = CompletedProcess([], 1, '', '<stdin>:2:1: error: invalid instruction\n')
    assert asm.rejected_lines(rejected, 2) == {1}
    for rc, err in [(1, 'LLVM ERROR: backend failure'), (-11, ''), (0, 'unknown target CPU')]:
        with patch.object(isa.subprocess, 'run', return_value=CompletedProcess([], rc, '', err)):
            with pytest.raises(RuntimeError, match='llvm-mc failed'):
                isa._mc(['bad'], 'gfx1100')
            with pytest.raises(RuntimeError, match='llvm-mc failed'):
                target.bad_lines(['bad'])
            with pytest.raises(RuntimeError, match='llvm-mc failed'):
                target.assembles(['bad'])


def trace_result(capture, missing):
    lines = [NS(role='W', case='sample', text='v_wmma'), NS(role='item', case='sample', text='v_add'),
             NS(role='branch', case='sample', text='s_branch')]
    kernel = NS(lines=lines, cases=[NS(name='sample')])
    code = [[None, None, i, None, None, 100 + i * 4] for i in range(3)]
    inst = []
    for it in range(7):
        inst.append([it * 10, 0, 0, 1, 0])
        if it not in missing:
            inst.append([it * 10 + 3, 0, 0, 1, 1])
        inst.append([it * 10 + 8, 0, 0, 1, 2])
    with patch('builtins.open', return_value=io.StringIO(json.dumps({'code': code}))), \
         patch.object(capture, 'objdump', return_value=[(0, 'W'), (4, 'item'), (8, 'branch')]), \
         patch.object(capture, '_waves', return_value=[('wave0', {'instructions': inst})]):
        return capture.timelines(kernel, '', '', drop_head=0, drop_tail=0)['sample']


def test_iteration_span_uses_original_adjacency(arch):
    capture = arch('capture')
    result = trace_result(capture, {3})
    assert result['iter_cycles'] == 10
    assert result['quality']['valid']
    assert result['quality']['discarded'] == [{'iteration': 3, 'reason': 'instruction shape mismatch'}]
    result = trace_result(capture, {1, 3, 5})
    assert result['iter_cycles'] is None
    assert not result['quality']['valid']
    assert result['error']


def test_iteration_shape_does_not_trust_first_iteration(arch):
    result = trace_result(arch('capture'), {0})
    assert result['iters'] == 6
    assert len(result['positions']) == 2
    assert result['iter_cycles'] == 10


def test_atomic_write_preserves_old_document_on_failure(arch, tmp_path):
    paths = arch('paths')
    dest = str(tmp_path/'result.json.gz')
    paths.atomic_json(dest, {'old': 1})
    before = (tmp_path/'result.json.gz').read_bytes()
    with pytest.raises(TypeError):
        paths.atomic_json(dest, {'bad': object()})
    assert (tmp_path/'result.json.gz').read_bytes() == before
    assert not list(tmp_path.glob('.writing-*'))


def test_storage_merges_stale_writers_and_protects_alias_paths(arch, tmp_path, monkeypatch):
    paths = arch('paths')
    raw = tmp_path/'raw'
    monkeypatch.setattr(paths, 'RESULTS', str(tmp_path))
    monkeypatch.setattr(paths, 'RAW', str(raw))
    paths.save_raw('f', {'first': {'rows': [1]}})
    paths.save_raw('f', {'second': {'rows': [2]}})
    assert set(paths.load_raw('f')) == {'first', 'second'}
    monkeypatch.setattr(paths, 'BUNDLED', str(tmp_path))
    monkeypatch.setattr(paths, 'RESULTS', str(tmp_path/'raw'/'..'))
    monkeypatch.delenv('SELFSTUDY_OVERWRITE', raising=False)
    with pytest.raises(SystemExit, match='append-only'):
        paths.save_raw('f', {'first': {'rows': [9]}})
    with pytest.raises(SystemExit, match='append-only'):
        paths.guard_overwrite('alias', ['a'])
    assert paths.load_raw('f')['first']['rows'] == [1]


def test_measurement_store_keeps_raw_but_updates_judgment(arch, tmp_path, monkeypatch):
    paths = arch('paths')
    monkeypatch.setattr(paths, 'RESULTS', str(tmp_path))
    monkeypatch.setattr(paths, 'BUNDLED', str(tmp_path))
    monkeypatch.delenv('SELFSTUDY_OVERWRITE', raising=False)
    dest = str(tmp_path/'claims.json')
    paths.save_measurements(dest, {'raw': {'a': [1]}, 'claims': {'a': 'unknown'}}, raw_key='raw')
    paths.save_measurements(dest, {'raw': {'b': [2]}, 'claims': {'a': 'confirmed'}}, raw_key='raw')
    data = json.loads((tmp_path/'claims.json').read_text())
    assert data['raw'] == {'a': [1], 'b': [2]}
    assert data['claims']['a'] == 'confirmed'
    with pytest.raises(SystemExit):
        paths.save_measurements(dest, {'raw': {'a': [3]}}, raw_key='raw')


def test_resume_state_ignores_bundled_measurements(arch, tmp_path, monkeypatch):
    bundled, fresh = tmp_path/'bundled', tmp_path/'fresh'
    bundled.mkdir(); fresh.mkdir()
    for name in ('wmma_hw.json', 'wmma_hazard.json', 'claim_tests.json'):
        (bundled/name).write_text(json.dumps({'c': 'ok', 'raw': {'x/y': 1}, 'old': 'ok'}))
    paths = arch('paths')
    monkeypatch.setattr(paths, 'BUNDLED', str(bundled))
    for mod, attr, name, empty in (('hwcheck', 'HW', 'wmma_hw.json', {}),
                                   ('hazard', 'OUT', 'wmma_hazard.json', {}),
                                   ('claimtest', 'OUT', 'claim_tests.json', {'raw': {}, 'claims': {}})):
        m = arch(mod)
        monkeypatch.setattr(m, attr, str(fresh/name))
        assert m.load()['old'] == 'ok'
        assert m.load(own=True) == empty
    hw = arch('hwcheck')
    monkeypatch.setattr(hw, 'classes', lambda: ['c'])
    monkeypatch.setattr(paths, 'save_measurements', lambda p, d, **k: None)
    calls = []
    monkeypatch.setattr(hw, 'probe', lambda n: calls.append(n) or 'ok')
    hw.main([])
    assert calls == ['c']


def test_acceptance_tests_do_not_inherit_results_dir(arch, monkeypatch):
    a = arch('acceptance')
    seen = {}
    monkeypatch.setenv('SELFSTUDY_RESULTS', '/elsewhere')
    monkeypatch.setattr(a.subprocess, 'call', lambda cmd, cwd, env: seen.update(env) or 0)
    monkeypatch.setattr(a.paths, 'atomic_json', lambda *x, **k: None)
    monkeypatch.setattr(a, 'assess', lambda: {'status': 'experimental', 'row_exact': 0, 'reasons': [], 'passed': False})
    a.main(['--run-tests', '--experimental'])
    assert seen and not any(k.startswith('SELFSTUDY_') for k in seen)


def test_evaluation_gate_rejects_empty_or_failed_capture(arch):
    ev = arch('evaluate')
    with patch.object(ev.A, 'families', return_value=['f']), patch.object(ev.A, 'load', return_value={}):
        assert ev.main(['--check', '--worst', '0']) == 1
    with patch.object(ev.A, 'families', return_value=['f']), patch.object(ev.A, 'load', return_value={'bad': {'error': 'lost'}}):
        assert ev.main(['--check', '--worst', '0']) == 1


def test_acceptance_requires_coverage_provenance_and_correctness(arch, monkeypatch):
    a = arch('acceptance')
    record = {'rows': [{'issue': 0}], 'quality': {'valid': True},
              'provenance': {'schema': a.provenance.SCHEMA, 'case_signature': 'case', 'environment_hash': 'env'}}
    store = {'wmma_hw.json': {'w': 'ok'}, 'smoke.json': {'w': {'ok': True}},
             'wmma_hazard.json': {'launch': {'w': {'dep': {'sensitive': True, 'ref_stable': True}}},
                                  'mode2': {'w': {'dep': {'sensitive': True, 'ref_stable': True}}}},
             'test_receipt.json': {'passed': True, 'signature': 'test'}}
    monkeypatch.setattr(a, 'load', lambda n: store.get(n, {}))
    monkeypatch.setattr(a, 'test_signature', lambda: 'test')
    monkeypatch.setattr(a.evaluate, 'evaluate', lambda: ({'f': [1, 1, 10, 10, 0]}, []))
    monkeypatch.setattr(a.experiments, 'FAMILIES', {'f': None})
    monkeypatch.setattr(a.experiments, 'plan', lambda f: ([NS(name='c')], {'planned': 1, 'eligible': 1, 'excluded': []}))
    monkeypatch.setattr(a.paths, 'load_raw', lambda f: {'c': record})
    monkeypatch.setattr(a.paths, 'raw_families', lambda: ['f'])
    monkeypatch.setattr(a.catalog, 'names', lambda f: ['w'])
    monkeypatch.setattr(a.provenance, 'case_signature', lambda c: 'case')
    monkeypatch.setattr(a.provenance, 'environment', lambda: {})
    monkeypatch.setattr(a.provenance, 'digest', lambda v: 'env')
    assert a.assess()['passed']
    record.pop('provenance')
    assert not a.assess()['passed']
    assert '1 legacy timing records' in a.assess()['reasons']
    record['provenance'] = {'schema': a.provenance.SCHEMA, 'case_signature': 'case', 'environment_hash': 'env'}
    store['wmma_hazard.json']['launch']['w']['dep']['sensitive'] = False
    store['wmma_hazard.json']['mode2']['w']['dep']['sensitive'] = False
    assert not a.assess()['passed']
    store['wmma_hazard.json']['launch']['w']['dep']['sensitive'] = True
    store['wmma_hazard.json']['mode2']['w']['dep']['sensitive'] = True
    store['test_receipt.json']['signature'] = 'stale'
    assert not a.assess()['passed']


def test_pipeline_invalidates_downstream_before_failure(arch, monkeypatch):
    p = arch('pipeline')
    old = {'fit': {'done': 'old', 'signature': 'old'}, 'evaluate': {'done': 'old'}, 'skill': {'done': 'old'}}
    saved = []
    monkeypatch.setattr(p, 'STEPS', [('fit', False, ['fit']), ('evaluate', False, ['evaluate']), ('skill', False, ['skill'])])
    monkeypatch.setattr(p, 'NAMES', ['fit', 'evaluate', 'skill'])
    monkeypatch.setattr(p, 'load_state', lambda: old)
    monkeypatch.setattr(p, 'save_state', lambda s: saved.append(json.loads(json.dumps(s))))
    monkeypatch.setattr(p.provenance, 'step_signature', lambda n, args: 'new')
    monkeypatch.setattr(p, 'run', lambda cmd: 1)
    assert p.main(['--only', 'fit']) == 1
    assert saved[-1]['fit']['status'] == 'failed'
    assert 'evaluate' not in saved[-1] and 'skill' not in saved[-1]


def test_steady_detection_distinguishes_repeatability_from_stationarity():
    from selfstudy import steady
    assert not steady.window({'w_gaps': [16, 19, 35, 34], 'jitter': 0})['stable']
    estimate = steady.window({'w_gaps': [16, 19, 35, 34] + [19] * 12})
    assert estimate['stable'] and estimate['start'] == 4 and estimate['value'] == 19
    assert not steady.agree([estimate, dict(estimate, value=20)])['identified']
    assert not steady.agree([estimate])['identified']


def test_steady_throughput_is_scoped_and_generalizes_counts():
    from selfstudy import throughput
    observed = {'wmma': {'w': {str(n): {'identified': True, 'value': 17 + n + bool(n)} for n in (0,1,2,4,8)}}}
    params = throughput.derive(observed)
    assert throughput.predict('w', 6, params) == 24
    assert throughput.predict('w', 0, params) == 17
    with pytest.raises(ValueError, match='unidentified'):
        throughput.predict('unknown', 6, params)
    observed['wmma']['w']['8']['value'] += 1
    assert not throughput.derive(observed)['w']['identified']


def test_standalone_rates_have_explicit_wmma_scope():
    from selfstudy import model
    import copy
    p = copy.deepcopy(model.PARAMS)
    p['standalone'] = {'rates': {'v_exp_f32': 4}}
    assert model.simulate(['v_exp_f32']*4,p) == [0,4,8,12]
    w='wmma_f32_16x16x16_f16'
    p['wmma'][w] = {'interval':17,'valu_slots':[],'valu_free':1,'latency':35}
    seq=[w,'v_exp_f32','v_exp_f32']
    with_rates=model.simulate(seq,p)
    p.pop('standalone')
    assert model.simulate(seq,p) == with_rates


def test_target_profile_can_reproduce_legacy_but_cannot_capture(arch, monkeypatch, tmp_path):
    target = arch('target')
    p = tmp_path/'target.json'
    p.write_text(json.dumps({'target': target.paths.TARGET, 'msb': False}))
    monkeypatch.setattr(target, 'OUT', str(p))
    monkeypatch.setattr(target, '_cache', {})
    with pytest.warns(UserWarning, match='offline reproduction'):
        assert target.features()['target'] == target.paths.TARGET
    with pytest.raises(RuntimeError, match='current target profile'):
        target.require_current()
    target._cache.clear()
    p.write_text(json.dumps({'target': target.paths.TARGET, 'environment_hash': 'old'}))
    with pytest.raises(RuntimeError, match='different toolchain'):
        target.features()


def test_gpu_lock_rejects_concurrent_task_without_launching(arch, monkeypatch, tmp_path):
    import fcntl
    paths = arch('paths')
    monkeypatch.setattr(paths.tempfile, 'gettempdir', lambda: str(tmp_path))
    called = []
    run = paths.serialized_gpu(lambda: called.append(True))
    with open(tmp_path/'wmma-selfstudy-gpu.lock', 'a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(RuntimeError, match='another selfstudy GPU task'):
            run()
    assert not called
    run()
    assert called == [True]
