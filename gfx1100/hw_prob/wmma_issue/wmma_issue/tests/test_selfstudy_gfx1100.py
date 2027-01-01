"""CPU regression checks for RDNA3 port boundaries and data-flow correctness."""
import copy
import json
import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path

from selfstudy import catalog, encoding, experiments, kernel, model, optimize, paths, query, sim


class TestRDNA3Port(unittest.TestCase):
    def test_native_probe_assembly(self):
        # Probe current assembler capabilities in isolation. Never refresh an archived profile.
        from selfstudy import target
        with tempfile.TemporaryDirectory() as tmp, patch.object(target, 'OUT', str(Path(tmp)/'target.json')), patch.object(target, '_cache', {}):
            text = kernel.build('test', [kernel.Case('case', [['ds_load_b128', 's_add_u32']])]).text()
        for forbidden in ('s_set_vgpr_msb', 's_wait_idle', 's_wait_kmcnt', 's_add_co_', 'global_store_b32'):
            self.assertNotIn(forbidden, text)
        for native in ('ds_read_b128', 's_load_dwordx2', 'global_store_dword', 's_waitcnt lgkmcnt(0x0)'):
            self.assertIn(native, text)

    def test_native_shared_counters(self):
        self.assertEqual(model.attrs('s_load_b32')['counter'], 'lgkmcnt')
        self.assertEqual(model.attrs('ds_load_b32')['counter'], 'lgkmcnt')
        self.assertEqual(model.attrs('', 's_waitcnt vmcnt(0) lgkmcnt(2)')['waits'], [('vmcnt', 0), ('lgkmcnt', 2)])
        self.assertEqual(model.attrs('', 's_waitcnt_vscnt null, 0')['wait'], ('vscnt', 0))

    def test_depctr_visible_in_trace_model(self):
        p = copy.deepcopy(model.PARAMS)
        out = model.simulate(['!s_waitcnt_depctr depctr_va_vdst(0)', 'v_add_f32'], p)
        self.assertEqual(out, [0, 1])

    def test_ds_and_vopd_register_dependencies(self):
        ds = model.vregs('ds_write_b128 v2, v[40:43]')
        self.assertEqual(ds, ([], [2, 40, 41, 42, 43]))
        self.assertEqual(model.vregs('ds_read_b128 v[64:67], v2'), ([64, 65, 66, 67], [2]))
        self.assertEqual(model.vregs('v_dual_add_f32 v128, v40, v41 :: v_dual_mul_f32 v129, v42, v43'),
                         ([128, 129], [40, 41, 42, 43]))

    def test_reorder_cannot_break_sgpr_range_or_lds_dependencies(self):
        source = 's_mov_b64 s[8:9], s[40:41]\nglobal_load_dword v64, v0, s[8:9]'
        old, _, _ = optimize.parse(source)
        self.assertTrue(optimize.must_order(*old))
        self.assertTrue(optimize.check(old, list(reversed(old))))
        old, e, x = optimize.parse('v_mov_b32 v40, v41\nds_write_b32 v0, v40')
        self.assertTrue(optimize.check(old, list(reversed(old))))
        self.assertNotIn('s_set_vgpr_msb', '\n'.join(optimize.emit(old, e, x)))

    def test_no_foreign_architecture_fallback(self):
        self.assertEqual(query.parse_wmma('f16'), ['wmma_f32_16x16x16_f16'])
        with self.assertRaises(ValueError):
            sim.classify('v_wmma_f32_16x16x32_f16 v[64:71], v[8:15], v[24:31], v[64:71]')
        with self.assertRaises(ValueError):
            optimize.parse('s_set_vgpr_msb 0')
        p = model.load_params()
        self.assertTrue(p['wmma'])
        self.assertTrue(all('16x16x16' in n for n in p['wmma']))
        self.assertFalse(model.PARAMS['wmma'])
        self.assertFalse(model.PARAMS['dep']['on'])

    def test_random_holdout_uses_available_classes(self):
        cases = experiments.FAMILIES['random']()
        self.assertEqual(len(cases), 120)
        self.assertTrue(all(x in catalog.C for c in cases for g in c.groups for x in g))

    def test_steady_family_keeps_pilot_names_distinct(self):
        pilots = {c.name for c in experiments.FAMILIES['wmma']()}
        long = experiments.FAMILIES['wmma_steady']()
        self.assertFalse(pilots & {c.name for c in long})
        self.assertTrue(all(len(c.groups) == 16 and c.meta['steady_group'] == 12 for c in long))

    def test_all_recorded_measurements_have_real_traces(self):
        total = 0
        for family in paths.raw_families():
            for name, r in paths.load_raw(family).items():
                self.assertFalse(r.get('error'), (family, name, r.get('error')))
                self.assertTrue(r.get('rows'), (family, name))
                total += 1
        self.assertGreater(total, 1000)

    def test_native_model_classification(self):
        for text, cls in [('ds_write_b128 v0, v[40:43]', 'ds_store_b128'),
                          ('global_load_dwordx4 v[64:67], v0, s[8:9]', 'global_load_b128'),
                          ('s_load_dwordx4 s[80:83], s[8:9], 0', 's_load_b128')]:
            self.assertEqual(sim.classify(text), (cls, True))


class TestRDNA3SharedQueue(unittest.TestCase):
    def setUp(self):
        from selfstudy import issue_queue
        self.p = model.load_params()
        self.p['issue_queue'] = issue_queue.parameters()

    def test_recorded_delayed_stalls_and_long_window_slope(self):
        from selfstudy import analyze
        raw = analyze.load('wmma_steady')
        for k in (0, 1, 8, 16):
            r = raw[f'w_f32_16x16x16_f16_v{k}_steady16']
            score = model.score_case(r, self.p)
            self.assertEqual(score['abs'], 0, (k, score))

    def test_new_addresses_and_irregular_history(self):
        from selfstudy import analyze
        raw = analyze.load('wmma_queue_v3')
        names = [n for n in raw if n.startswith('qv3_irregular')]
        names += [f'qv3_wmma_f32_16x16x16_f16_h{h}_v{k}' for h in (4, 36) for k in (0, 1, 4, 8)]
        for n in names:
            score = model.score_case(raw[n], self.p)
            self.assertEqual(score['abs'], 0, (n, score))

    def test_predictions_do_not_read_measured_timing_or_case_metadata(self):
        from selfstudy import analyze
        r = analyze.load('wmma_steady')['w_f32_16x16x16_f16_v8_steady16']
        before = model.predict_case(r, self.p)[0]
        modified = copy.deepcopy(r)
        modified.update(iter_cycles=-12345, jitter=99999, w_gaps=[], meta={'fake': True}, name='renamed')
        for x in modified['rows']:
            if x['issue'] is not None:
                x['issue'] = 123456
            x['c'] = -999
        self.assertEqual(model.predict_case(modified, self.p)[0], before)

    def test_symbolic_sequences_use_shared_service_and_explain_backpressure(self):
        w = catalog.REF_WMMA
        seq = ([w] + ['v_add_f32'] * 8) * 32
        times, why, state = model.simulate(seq, self.p, explain=True, return_state=True)
        self.assertEqual(state.queue_engine, 'gfx1100-shared-v3')
        self.assertIn('shared WMMA/VALU queue full', why)
        self.assertEqual(times[-9] - times[-18], 26)
        self.assertEqual(times[-1] - times[-9], 25)

    def test_unsupported_dependencies_and_opcodes_keep_legacy_engine(self):
        w = catalog.REF_WMMA
        for item in ('!v_add_f32 v40, v40, v41', 'ds_load_b128', 'v_exp_f32',
                     '!s_waitcnt_depctr depctr_va_vdst(0)', '!v_add_f32 v128, s48, v41'):
            _, state = model.simulate([w, item, w], self.p, return_state=True)
            self.assertFalse(hasattr(state, 'queue_engine'), item)


if __name__ == '__main__':
    unittest.main()
