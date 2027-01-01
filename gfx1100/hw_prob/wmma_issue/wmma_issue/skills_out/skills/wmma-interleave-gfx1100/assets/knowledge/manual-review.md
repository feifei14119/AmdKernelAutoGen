# GFX11 手册接入登记（2026-10-13）

新增资料：`manual/GFX11_Shader_Programming.pdf`，303 个 PDF 物理页。正文从 PDF 第 10 页开始，即 PDF 页码 = 正文页码 + 9。claims 的 `page` 一律使用 PDF 物理页码；theory 同时给出正文页码和章节。

手册标有 DO NOT DISTRIBUTE / AMD INTERNAL USE ONLY，登记为 `distribute: no`。原 PDF 与抽取全文仅留在本地、受 `.gitignore` 排除；theory 只写自行归纳的结论与出处，skill 不包含 PDF 或全文。

`rdna3-sources.md` 中“旧 PDF 未取得”和 `priors.json` 中“无 WAVE_SCHED_MODE”是此前的历史记录。手册 §3.4、§3.4.8 给出了编号 26 的 SCHED_MODE；LLVM 不接受 `HW_REG_WAVE_SCHED_MODE` 名称，不代表硬件寄存器不存在。旧结论保留在 claims 中并标为 contradicted，更正见 `theory/gfx1100/execution.md`。

手册也涉及 GFX11.5、Medusa1-B0，不能将后续型号的布局和速率应用到 Navi31 / gfx1100。§4.6.9 明确区分了范围。
