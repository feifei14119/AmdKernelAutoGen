# gfx1100 硬件探针登记

自 2026-12-17 起，以下三个独立项目已停用。目录保留用于历史核查。新采集、补测、模型验证和维护统一进入 [gpu_sim_prob](gpu_sim_prob/README.md)。其他硬件探针不变。

|原项目|状态|新项目中的对应工作|
|---|---|---|
|wmma_issue|已停用|streams 的 WMMA 对照、core 同代码对象计时和 ATT。历史模型只读归档|
|lds_residency|已停用|residency 驻留和 LDS 分配粒度|
|issue_trace|已停用|streams 指令流和 calibrate 多波数标定|

[项目登记 JSON](registry.json) 仅覆盖本次迁移。原快照内同名键与来源路径用于兼容和追溯，不能据此拼接旧命令。不要删除旧目录或覆盖已有数据。
