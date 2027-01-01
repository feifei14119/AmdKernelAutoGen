# knowledge：wmma_issue 专属资料

本目录直接保存 gfx1100 WMMA 研究的配置和资料使用记录，不再嵌套 `gfx1100/`。
公共手册位于 [gfx1100/knowledge](../../knowledge/README.md)。

| 文件 | 职责 |
|---|---|
| [priors.json](priors.json) | 本 prob 的探针配置与待核对先验 |
| [SOURCES.md](SOURCES.md) | 本研究采用的资料及 skill 分发标记 |
| [rdna3-sources.md](rdna3-sources.md) | WMMA 研究使用的文章、工具接口与环境记录 |
| [manual-review.md](manual-review.md) | 本研究对编程手册的页码约定与更正索引 |

## 查找与分发

配置 `priors.json` 和研究用 `SOURCES.md` 固定从本目录读取。
SOURCES 与 claims 中引用的文件先查本目录，再查公共 `../../knowledge/`；
同一相对路径两处都有时，专属资料优先。
`SELFSTUDY_KNOWLEDGE` 和 `SELFSTUDY_ARCH_KNOWLEDGE` 分别覆盖这两个目录。

生成 skill 时只按本目录 SOURCES 的分发标记复制资料；公共 SOURCES 只是资源登记，
两张登记表不自动合并。编程手册仍标为 `no`，不随 skill 分发。
`theory extract` 扫描两处 PDF，输出到项目的 `theory/sources/`。

公共目录同时保存 RDNA3 ISA 参考手册（606 页）和 GFX11 编程手册（303 页）。
现有 claims 引用后者，沿用原文件名 `manual/GFX11_Shader_Programming.pdf` 与物理页码；
两份文档不能互相替换页码引用。

本次整理保留原有 priors 数值、研究记录和测量；未运行项目。
格式和工作流见下文、[AGENTS.md](../AGENTS.md)与[新架构流程](../design_doc/11-new-arch-workflow.md)。
下文 JSON 数值仅展示通用格式，不表示 gfx1100 的实测结论。

## priors.json（schema `wmma-priors/1`，全部键可选）

```json
{
 "schema": "wmma-priors/1",
 "target": {"lds_bytes": 65536},
 "reference_wmma": "wmma_f32_16x16x32_f16",
 "classes": [{"name": "s_sleep_0", "family": "nop", "text": "s_sleep 0", "counter": ""}],
 "window_x": ["v_sin_f32"],
 "facts": [
  {"kind": "wmma_interval",   "wmma": "wmma_f32_16x16x32_f16", "value": 8},
  {"kind": "wmma_valu_slots", "wmma": "wmma_f32_16x16x32_*",   "value": [2, 3, 6, 7]},
  {"kind": "wmma_valu_free",  "wmma": "...", "value": 9},
  {"kind": "wmma_latency",    "wmma": "...", "value": 28},
  {"kind": "no_coissue",      "wmma": "*",   "x": "v_fma_f64"},
  {"kind": "coissue",         "wmma": "...", "x": "ds_load_b128", "min": 2},
  {"kind": "switch_gap",      "a": "...", "b": "...", "value": 7},
  {"kind": "hazard",          "wmma": "...", "test": "d_valu0", "valu": 4},
  {"kind": "param",           "name": "dep.fwd.core", "value": 5},
  {"kind": "illegal",         "opcode": "v_swmmac_f16_16x16x32_f16"},
  {"kind": "note",            "text": "原样写进 skill"}
 ],
 "notes": ["原样写进 skill"]
}
```

| 键 | 含义 |
|---|---|
| `target` | 汇编器探测不到的目标参数，目前只有 `lds_bytes`：每个 workgroup 分配的 LDS，用来保证一个 CU 上只有一个 workgroup |
| `reference_wmma` | 通用实验族（单条、流、SGPR、依赖…）使用的 WMMA 类；默认自动选 16x16x32 f16 / bf16 或 16x16x16 |
| `classes` | 新增指令类。字段：`name` 类名；`family` 取 valu / salu / smem / lds / vmem / async / tdm / msb / wait / nop / barrier 之一；`text` 一行汇编；`counter` 它递增的计数器。加入后所有实验族都会测它，也会进入窗口实验 |
| `window_x` | 额外放进 WMMA 窗口实验的已有类 |
| `facts` | 待核对的结论，可选字段 `note`（来源说明）。`wmma` / `a` / `b` 可写类名、窗口组名或通配符 |
| `notes` | 说明文字 |

facts 的 kind（理论阶段 claims 中的 `fact` 用同一套）：

| kind | 字段 | 与实测的比较 |
|---|---|---|
| `wmma_interval` / `wmma_valu_slots` / `wmma_valu_free` / `wmma_latency` | `wmma`, `value` | 每个匹配类的间隔 / VALU 槽 / valu_free / 延迟 |
| `no_coissue` | `wmma`, `x` | X 在该组窗口的容量为 0 |
| `coissue` | `wmma`, `x`, `min` | 容量 ≥ min（默认 1） |
| `switch_gap` | `a`, `b`, `value` | 组 a → 组 b 的 WMMA 间隔 |
| `hazard` | `wmma`, `test`, `valu` 或 `max` | 依赖安全距离等于 valu，或不超过 max（max 为手册上限）。test 见 wmma-patterns 第 6 节，如 d_valu0、da、dc、vc |
| `param` | `name`, `value`（+`tol`）或 `min` / `max` | 学到的模型参数（`results/knowledge.json`，路径用点分隔，如 `dep.fwd.core`） |
| `illegal` | `opcode` | 硬件执行检查判为非法 |

结论分三种：

- confirmed：与实测一致；
- contradicted：与实测不一致，按实测排布，并复查来源；
- unverified：没有对应的测量。

核对结果写进 `wmma-patterns.md` 第 7 节和 skill 的 SKILL.md。单独查看：`python3 -m selfstudy.priors --check`。
