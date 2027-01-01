"""Write a reproducible port-status report; distinguish execution from model acceptance."""
import json
import os
from . import acceptance, catalog, evaluate, paths, target, theory


def build():
    validation = acceptance.assess()
    per, cases = evaluate.evaluate()
    total = [sum(v[i] for v in per.values()) for i in range(5)]
    exact = total[3] / max(total[2], 1)
    def load(name):
        path = os.path.join(paths.RESULTS, name)
        return json.load(open(path)) if os.path.exists(path) else {}
    raw = {fam: paths.load_raw(fam) for fam in paths.raw_families()}
    errors = [(fam, name, r['error']) for fam, data in raw.items() for name, r in data.items() if r.get('error')]
    hazard = load('wmma_hazard.json').get('launch', {})
    htests = [r for ts in hazard.values() for r in ts.values()]
    data = {
        'target': paths.TARGET, 'features': target.features(),
        'calibration': load('calibration_v2.json'), 'steady_throughput': load('steady_throughput.json'),
        'issue_queue_validation': load('wmma_queue_v3.json').get('counts', {}),
        'status': validation['status'], 'acceptance': validation,
        'model_acceptance': {'required_row_exact': .90, 'row_exact': exact, 'passed': validation['passed']},
        'timing': {'cases': total[0], 'rows': total[2], 'exact_cases': total[1], 'exact_rows': total[3],
                   'families': len(per), 'errors': errors,
                   'per_family': {f: {'cases': v[0], 'rows': v[2], 'row_exact': v[3]/max(v[2],1)} for f,v in per.items()}},
        'hardware': load('wmma_hw.json'), 'arithmetic_smoke': load('smoke.json'),
        'hazards': {'classes':len(hazard), 'tests':len(htests), 'sensitive':sum(bool(r.get('sensitive')) for r in htests),
                    'unstable_references':sum(not r.get('ref_stable',True) for r in htests)},
        'theory': theory.summary(theory.verify({})),
        'limitations': [
            'The gfx1100 timing model has not passed the 90% row-exact gate; do not use it to claim an optimal schedule.',
            'Steady tails are detected and checked across 16/32 windows and two repetitions; this does not identify transient issue offsets.',
            'Shared-queue transients are checked separately on new address/history probes; IU4 entry and general mixed instructions remain inaccurate.',
            'Independent calibration probes separate wait-release observations from hardware mechanisms; unidentified parameters remain explicit.',
            'The single-workgroup ATT control failed to capture a wave twice; the user chose to retain batch-launch results with contention unresolved. Wave64, arbitrary WMMA modifiers and cold-cache workloads remain outside scope.',
        ],
    }
    os.makedirs(paths.RESULTS, exist_ok=True)
    with open(os.path.join(paths.RESULTS, 'port_status.json'), 'w') as f:
        json.dump(data, f, indent=1)
    lines = ['# gfx1100 本机移植验收', '',
             f'状态：**{data["status"]}**。采集链已运行，模型验收 {"通过" if exact >= .90 else "未通过"}。', '',
             f'- {total[0]} 个有效计时用例，{total[2]} 条指令，{len(per)} 个有数据的实验族。',
             f'- 逐拍一致率：**{100*exact:.1f}%**；要求 ≥ 90%。',
             f'- 硬件执行检查：{sum(v=="ok" for v in data["hardware"].values())}/{len(data["hardware"])}。',
             f'- 独立 WMMA 数值检查：{sum(v["ok"] for v in data["arithmetic_smoke"].values())}/{len(data["arithmetic_smoke"])}。',
             f'- hazard：{len(hazard)} 类、{len(htests)} 项依赖测试，其中 {data["hazards"]["sensitive"]} 项对照敏感。',
             f'- 原始计时采集错误：{len(errors)}。', '',
             '模型不能可靠预测任意混排。应使用 analyze 读取原始记录，或 replay 实测候选；query/sim/optimize 目前仅用于模型开发。', '',
             '| 实验族 | 用例 | 指令 | 逐拍一致率 |', '|---|---:|---:|---:|']
    for fam, v in sorted(per.items()):
        lines.append(f'| {fam} | {v[0]} | {v[2]} | {100*v[3]/max(v[2],1):.1f}% |')
    with open(os.path.join(paths.RESULTS, 'port_status.md'), 'w') as f:
        f.write('\n'.join(lines)+'\n')
    print(f'gfx1100: {total[0]} cases; row exact {100*exact:.1f}%; model {data["status"]}')
    return data


if __name__ == '__main__':
    build()
