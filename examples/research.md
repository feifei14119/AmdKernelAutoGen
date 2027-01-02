# 研究混合发射的模拟误差

在可信工具仓库运行，候选仓库应已提交且工作区干净。下面的实验仅需要 CPU。首次执行会创建独立的证据目录。

```bash
export HARNESS_HOME="$(mktemp -d)"
python3 -B -m harness create examples/research.json
python3 -B -m harness run research-demo research
python3 -B -m harness check research-demo
```

在 run 返回的 output 目录查看 `research.json`。用返回的实验 ID 执行 `python3 -B -m harness verify 实验ID` 可复核产物完整性。

- `rows` 保留公开训练样本的历史硬件值、原始 ISA 和各次模拟。每个样本固定波数、访存条件、指令顺序和模型参数。按正序与逆序重放基线和三种单项消融，分别移除切换成本、分派间隔、读请求交接延迟。`cpu_ns` 是实测进程 CPU 纳秒，`period` 是模型预测的每轮 sclk，两者不能直接相减。
- `analysis.observation` 选取历史硬件稳定且各次模拟均收敛的最大相对误差样本。其余样本按相同消融计算绝对相对误差的下降量。`counterexamples` 专列没有改善的对照。`negative_controls` 是该项消融未改变任何操作的样本。
- 样本和干预均从公开训练资料选择，存在选择偏差。没有新硬件测量，也没有对独立留出集合推断。历史时钟变化、缓存驻留、仲裁等因素仍可能解释误差。实验通过只说明报告可复核，不能授权修改硬件参数或晋升模型。后续硬件实验的控制项和证伪条件见 `analysis.hardware.next_test`。

验证器从可信仓库重读历史归档并重放。候选模型和参数标识均与可信版本相同时，验证器逐项核对模拟轨迹。模型或参数标识与可信回放不一致时，验收结果为 `unresolved`，保留候选报告并阻止通过。新模型需要先独立审查，再由匹配的可信版本重新回放。候选报告内部自洽无法替代独立核验。
