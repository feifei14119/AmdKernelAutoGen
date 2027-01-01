# skills_out：gfx1100 自学产物

本目录只保存 gfx1100 的产物。

`docs/` 直接存放文档，不再创建 `gfx1100/` 子目录。
现有导出的 skill 保留历史代码与包结构，使用其自身 SKILL.md 中的命令。
下次生成 skill 时，包会放在 `scripts/selfstudy/`，入口为 `python3 -m selfstudy.<模块>`。

| 路径 | 内容 |
|---|---|
| `skills/wmma-interleave-gfx1100/` | 原合并工程生成的实验性 skill，完整保留 |
| `docs/` | 文档输出目录；原工程中为空，本次未生成内容 |

完整性能模型仍未通过 90% 逐行精度验收。适用范围见
[项目说明](../README.md)和[发射队列修复](../design_doc/16-gfx1100-issue-queue-fix.md)。

`tools/sync_skill.py` 默认将 `selfstudy/results/wmma_patterns.{md,json}`
同步到 `docs/`；`--install` 可将已有 skill 复制到指定项目。
本次仅迁移已有产物，没有重新生成或安装 skill。
