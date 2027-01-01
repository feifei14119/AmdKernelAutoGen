# S7 网页生成与验收

先读[数据契约](README.md)和[上级指导](../AGENTS.md#报告与中间产物)。这里维护三页正式 Online 报告和独立的 Offline 摘要。修改模板、生成器及测试后重新生成报告，禁止手改 out 补齐结果。既有批次执行 `python3 -B workflow.py online report`，不启动 fresh。不能根据历史胜者、特定 tile、波数、流水或批次名设置展示逻辑。

## 页面

- 用 [HTML](templates/index.html)、[样式](templates/style.css)、[Design 与共用组件](templates/design.js)、[bench](templates/bench.js)、[result](templates/result.js) 作为可执行模板。内嵌 CSS、JS、转义后的 JSON，保留本地 file 打开和相对链接。顶部深色标题、批号、三项导航、硬件栏。主区最大 1480 px，白色圆角卡片，桌面左右列比例 1.5 比 1，850 px 及以下改为单列卡片、两列指标。保持长路径可换行和复制。
- **01 Design** 默认显示胜者，按 validation_order 切换全部入队 ID。选择器显示序号、wave、输入布局、TG、K、缓冲层数、ID 和胜者星标。切换后同步更新问题与任务划分、预取、片段深度、LDS 配对、独立确认、资源用量和余量、对应 Pipeline 内嵌图及独立打开链接。区分设计估算、Flat 编译回执和最终 ISA 元数据。
- **02 result** 锁定同批胜者并隐藏选择器。旧锚点 #isa_opt、#asm、#preschedule 转到 result。禁止增加独立的 ASM 或预排布页。基准胜出时明确标注回退。保留任务和资源卡片，不展示候选对照表、周期差距、周期预排布或 Pipeline。
- 绿色摘要分四行，不能合并主循环和整核计时。第一行依次为 Coreloop WMMA 等效占比、Coreloop TFLOPS、硬件算力占比、设计达成率。第二行为整体 Kernel 时间、整体 TFLOPS、硬件算力占比。第三行为有效数据带宽、硬件带宽占比。第四行为真机搜索个数、搜索时间。缺失显示破折号并注明原因。指标定义见[数据契约](README.md#指标口径)。
- 最终交付只按顺序列 HIP、结构化 ASM、Flat ASM、预排布 Flat ASM、最终 ASM、独立 Host 目录、TTrace 目录。完整交付应有七个可打开的链接和对应路径。旧批次缺预排布或启动参数时明确标注，不伪造链接。禁止跨批次拼接。不得重复保存最终汇编和轨迹文件。 TTrace 链接指向 ttrace/，须完整复制同批 winner-att-* 目录内容，保留子目录及所有配套文件，禁止只挑选 .att 或展平路径。

## 验收

从 GEMM 根目录执行 [README 的验收命令](README.md#验收命令)。检查所有候选图、三页切换、七个目标、TTrace 子页返回路径、单一胜者和脚本权限。报告复制到新位置后应能脱离工程浏览。改动 Host 或 ASM 导出时，在可用的 gfx1100 上独立复制目录执行 run.sh，核对全量数值及 padding。它只验证正确性，不作为性能结果。禁止自动锁频、长预热、重启搜索或重写冻结证据。

## PyTorch 对照

在 03 bench 单独列出同批最终 ASM 和 S0 PyTorch 的整核时间与有效带宽，仅比较这两项。按同一逻辑字节数计算，记录设备、版本、布局、验证与计时协议，使用 AUTO 短预热、等价轮换、GPU 外钟和预分配输出，排除准备开销。缺失或不兼容时显示原因。可独立补测和重新生成既有报告，不改冻结证据、不重启搜索。

发布时将完整独立 Host 目录复制到 `gfx1100/kernel_gen/gemm/out/` 下，保留内部文件名和执行权限。归档目录命名为 `gemm_<输入类型><输出类型>_<M>Mx<N>Nx<K>K_<A布局B布局D布局>[_ASF][_BSF][_DSF]`。布局按连续下标标记，行主序为 C，列主序为 R。只追加实际重排的操作数，按 A、B、D 排列。内部 LDS 转排不算 DSF。网页内目录与 Host 布局参数保持原规则。该副本纳入 Git，重新发布只更新同名程序，禁止清空其他程序。S7_report/out 仅用于本地网页，不入库。

## 外部 GEMM 对照

03 bench 在 PyTorch 配对表之后独立列出同批最终 ASM、llama.cpp / Ollama 的 hipBLAS GemmEx 调用复现和 rocWMMA 自编示例核。逐组显示整核时间、逻辑有效带宽、设备、版本、协议和校验状态。核对 [外部记录](../S6_bench/external/comparison.py) 和 [补测说明](README.md#外部-gemm-对照)。任一组缺测或不匹配只影响本组，禁止跨组混用 ASM 样本或硬编码历史成绩。离线渲染检查两组独立显示。
