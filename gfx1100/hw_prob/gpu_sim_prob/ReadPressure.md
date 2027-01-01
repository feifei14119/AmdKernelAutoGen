# gfx1100 独立读取与等待

RX 7900 XTX，AUTO，wave32，48 TG，每组保留 64 KiB LDS。不同批次可能受自动调频影响。
[结果归档](regression/read_pressure/results.json.xz)仅用于诊断，不修改硬件档案。键名最后两位为 waves/TG 和模式。
confirm12、confirm10、final42、final40 为长串，confirm42 是独立复采，sweep12、sweep42 是 Mode 2 无 ATT 的前缀对照。

在 gfx1100 下按需串行运行，每次使用新目录。先检查 GPU 空闲。依次选择 --waves 1 或 4、--mode 0 或 2。

```bash
d=$(mktemp -d)
python3 -B -m hw_prob.gpu_sim_prob.read_pressure --gpu --waves 1 --mode 2 --out "$d/train" > "$d/train.json"
python3 -B -m hw_prob.gpu_sim_prob.read_pressure --gpu --prefix --waves 1 --mode 2 --out "$d/prefix" > "$d/prefix.json"
python3 -B -m hw_prob.gpu_sim_prob.read_pressure --replay --out "$d/train" > "$d/replay.json"
```

## 测量方式

独立目的 VGPR，连续请求中无消费者。DS 每条偏移 64 B，lane 步长见 stride。Global 的 repeat 为连续合并访问，rotate 每次切换地址页，scatter 按 lane 分隔 1024 B、同 lane 按宽度推进。未测缓存命中标签。b32/64/96 最长 63 条，b128 最长 56 条。每个工作组的寄存器、地址生成和控制流可能影响观测。

* 长串每项五轮，去除首轮，用六个 SE 各一个 SIMD0 wave 的四次重复按位置取中位数。核验原始 token、模式、时钟标记、opcode 和长度。gaps 是修正后的相邻发射差。first_break 为首次大于 1 拍的间隔之前已经发射的条数，first_over_four 改用大于 4 拍，只是分离短间隔的诊断阈值。null 表示窗口内未见。
* completion 从首条读取发射到完整等待放行。span 是两次读钟之间的估计周期。ticks 和 plain 分别为追踪派发和独立派发末轮全部 wave 的时钟中位数。单 wave/TG 的 23 个单读条件在两个模式下 span 与 plain 均相等。四 wave/TG 的单读差值最大 32 拍，采样 SIMD 与全体 wave 口径不同，不能外推单个 SIMD 的全组表现。
* 前缀测试每项五轮，只保存末轮。读钟放在最后一条读和完整等待之间，扫描 1 到 48 条及该宽度最长值。比较相邻长度的全体 wave 中位数。后续标量读钟、不同代码位置及在途请求均可能影响结果，不能用差值替代某条 load 的发射间隔。

## 单 Wave LDS 首条发射到 lgkmcnt(0) 放行，单位 cc

|lane 步长 B|b32|b64|b96|b128|
|---:|---:|---:|---:|---:|
|0 同址|31|33|36|37|
|4|31|—|—|—|
|8|32|33|—|—|
|16|34|35|36|37|
|32|38|39|40|41|
|64|46|47|48|49|
|128|62|63|64|65|

每格的硬件读钟窗口多 2 拍。128 B 为不同地址同起始 Bank，宽指令覆盖多个 Bank。这里测到完整等待可见的完成边界，不能推断内部数据总线或 VGPR 写回的精确时刻。

## 长串与前缀

基准 lane 步长分别为 4、8、16、16 B。下表为间隔前的指令数。≥ 表示窗口内未触发。

|LDS|单 Wave 首次 >1|单 Wave 步长 128 首次 >1|四 Wave 首次 >1|四 Wave 首次 >4|四 Wave 步长 128 首次 >4|
|---|---:|---:|---:|---:|---:|
|b32|≥63|32|12|24|21|
|b64|31|28|12|18|18|
|b96|26|26|12|18|18|
|b128|26|26|12|18|18|

单 Wave 前缀基准 b64 在 19→20、b96/b128 在 17→18 首次增量超过一拍，b32 未见。步长 128 时分别为 b32 23→24、b64 19→20、b96/b128 17→18。四 Wave 基准 b32/b64/b96/b128 首次增量超过 4 拍分别为 15→16、11→12、8→9、8→9。

VMEM 单 Wave 三种访问均保持逐拍至测试上限。四 Wave 三种访问均在第 12 条后首次出现短间隔，repeat 和 rotate 未见大于 4 拍的间隔。scatter 三种宽度都在 45→46 首次超过 4 拍，最大位置中位间隔 63 拍。四 Wave 前缀 scatter 在 36→37 增量 25 拍，repeat 在连续扫描范围未见大于 4 拍增量。

两个模式和四 Wave 复采在上述长串主要边界一致。多组读钟转折比长串早 9 条，但不能据此确定内部缓冲项数。未隔离取指、仲裁、队列归属及返回并发，不能将转折直接设置为模拟器 FIFO 上限。
