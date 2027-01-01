# GPR bank、收集与缓存

依据：§1.4.1，PDF pp.31–32（正文 pp.22–23）；§5.4.2，PDF pp.217–218（正文 pp.208–209）。

VGPR 按寄存器编号 modulo 4 分到四个 RAM bank；每个 bank 每拍可以读一个每-lane DWORD。SGPR 有八个 bank，每两个连续 SGPR 属于同一 bank。多个不同源落在同一 bank 会增加读取工作，但单看编号不能直接换算每条指令的 stall。

仲裁后的指令先进入读取 FIFO，operand gathering 可以跨多个待执行指令安排各 bank 的读取；最老指令收齐源后执行。VALU 还有每-bank source cache 与 forwarding，近期相同 VGPR 的读取可以复用。同一指令的表面 bank 冲突因此受前序流影响。

源缓存失效与重新分配、写命中、pipeflush、SALU 改 EXEC 有关；手册给出源缓存深度与端口组织，但不应将它们直接等同于 ATT 发射队列深度。

本工程 A/B 固定、累加器轮转、v_add 输入固定而输出轮转，会形成特定缓存和读取历史。验证 bank 假说时，应成对改变寄存器 bank、重复源/独立源和前序缓存状态；避免同时改 opcode、依赖和 wave 数量。
