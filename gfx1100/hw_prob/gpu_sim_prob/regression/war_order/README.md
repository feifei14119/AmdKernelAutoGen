# gfx1100 Mode 2 独立后继实验

de36d31，2026-12-20，单设备独占。使用 [war_order](../../WarOrder.md) 的 --gpu --out 新目录和下列参数。各组均通过 D0、输出、EXEC、模式和反汇编检查。results.json 附每组 manifest 摘要、各波数的原始文件 SHA256、异常和灵敏度。原始计数单位为派发，重复的 lane 和轮次不能当成独立样本。

| 组 | 附加参数 | 同型 Dk 错误/派发 | 全部省略等待对照错误/派发 |
|---|---|---:|---:|
| smoke | --waves 1 --layouts 0 --ks 0 1 | 0/36 | 0/144 |
| private | --accumulate --ks 1 2 | 0/192 | 12/192 |
| shared | --accumulate --share-readonly --ks 1 2 | 0/192 | 12/192 |
| full | --ks 0 1 2 3 4 5 6 7 8 | 0/2304 | 106/7200 |
| words | --individual --ks 1 2 | 0/2304 | 234/6912 |
| shared_words | --accumulate --share-readonly --individual --ks 1 | 0/768 | 84/768 |

同型逐字且 k=1 时，矩阵读者遇到 DS 覆盖，省略等待可使 words 中 30 组、shared_words 中 28 组发生错误。普通 VALU、TRANS 与 global 同型对照没有同样的检出能力。无后继的 D1 和混合 Dk 也没有报告错误，不代表安全。该面板能否证部分错误实现，不能证明源采集次序或退休次序，更不能单凭样本授权放宽阈值。不同硬件须重新核对架构语义和对照灵敏度。
