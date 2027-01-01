# 临时 STANDARD 档

在 gfx1100 下用 `python3 -m clock_control --pci 0000:03:00.0` 查询。核对本机 BDF，独占空闲卡后才可使用
`python3 -m clock_control --pci 0000:03:00.0 --mhz 1904 --seconds 30 -- COMMAND`。
命令需自行选择同一张卡并以前台方式运行。仅支持驱动报告的 STANDARD 值，影响整张卡，包括显存等时钟。目标值不能替代窗口实测。没有使用 OverDrive、PEAK 或持久配置。

要求初始 auto、无活动档、温度低于各自临界值至少 10°C。
父进程持有 DRM 上下文，每约 200 ms 检查温度、上下文异常标志、档位和期限。
正常退出、异常和可处理的中断均请求 NONE 并核对 auto。
若进程被强杀、内核挂起或发生复位，软件无法保证恢复。停止后续测试，重新只读查询状态、温度和内核日志。

## 一键操作

普通用户在宿主机终端执行，脚本会按需调用 sudo。以下三个命令分别用于启动、只读查询和主动停止，不要连续执行。

```bash
/home/feifei/repo/ff-rocm-play/gfx1100/clock_control/clock.sh lock
/home/feifei/repo/ff-rocm-play/gfx1100/clock_control/clock.sh status
/home/feifei/repo/ff-rocm-play/gfx1100/clock_control/clock.sh restore
```

不带参数等价于 lock，默认请求 500、1249、2301 MHz，可通过 `lock GCLK MCLK FCLK` 指定其他受支持的组合。默认 PCI 为 0000:03:00.0，可设置 GPU_PCI 和 GPU_LOCK_SECONDS。默认组合用于低核心频率的周期效率实验，必须通过实际负载核验。

status 不会消耗一次性连接。manager 为 null 表示没有登记的会话，waiting 表示等待连接，checking 表示正在验收，locked 表示已通过带载准入。异常中止可能留下旧登记，最终以实时连接、读回和全程审计为准。正常结束自动恢复。提前 restore 会中止当前试验并等待管理端释放锁，回读 auto 后才报告成功。若异常退出，脚本只尝试恢复本账户、同设备且有本工具调频记录的 manual 状态。禁止借此覆盖其他调频工具的设置。

## 三域锁频管理端

用于 RX 7900 XTX 的一次性 Online 测试。先按 hw_prob 说明探测设备。只读检查也可运行以下命令。

```bash
cd /home/feifei/repo/ff-rocm-play/gfx1100
/usr/bin/python3 -I -S clock_control/lock_server.py --pci 0000:03:00.0 --probe
```

每个域输出可请求的编号到 MHz 映射，以及星号所在的当前读数。Linux 7.0 的 [SMU 13 驱动](https://github.com/torvalds/linux/blob/v7.0/drivers/gpu/drm/amd/pm/swsmu/smu13/smu_v13_0_0_ppt.c) 在 smu_v13_0_0_force_clk_levels 中将细粒度的 GFX DPM 映射为最低和最高两档。展示用的中间频率和编号可能变化。禁止把瞬时读数写成目标。本机目前公开的两端是 500 和 2482 MHz。无法通过该掩码单独指定 1904 或 2300 MHz。MCLK 和 FCLK 使用各自的离散编号。请求是否同时可用，需经负载验收。

先确认卡空闲、没有其他调频工具，初始策略为 auto。在宿主机终端以与工作流相同的普通账户启动以下命令，保持终端开启。示例请求低核心与最高显存、互联档，用于固定条件下的周期效率研究。该组合尚需本机验收。不能用它声称最高绝对吞吐，也不能与其他工作点直接比较。

```bash
sudo /usr/bin/python3 -I -S /home/feifei/repo/ff-rocm-play/gfx1100/clock_control/lock_server.py \
    --pci 0000:03:00.0 --sclk 500 --mclk 1249 --fclk 2301 --seconds 14400
```

只运行已审阅的管理端脚本。不要为可写的仓库文件配置无密码 sudo。管理端只使用标准库，按固定 sysfs 路径写入策略和档位，不执行来自客户端的工作流、文件或命令。每次仅接受发起 sudo 的用户一次连接。等待连接最多 15 分钟，这期间不改变时钟。握手后在另一个普通用户进程中做 HIP BDF 核对和通用内存负载检查。GEMM Online 会自动连接。

- 请求期限 15～21600 秒。约每 200 ms 读取 manual 状态、忙碌度、三个域和温度。12 秒内必须连续五次忙碌度至少 50%，所有域读数均在目标 ±2% 内。任一传感器距离临界温度不足或等于 10°C 时停止。
- 验收后始终检查 MCLK、FCLK 和 manual 策略。Linux SMU 13.0.0 在 GPU 忙碌度不超过 15% 时返回含深度休眠的平均 GCLK。协议 dpm-three-domain-v2 从同一 gpu_metrics v1.3 快照读取活动率与 GCLK，标记这类读数并仅在高于 15% 时检查 GCLK。实际计时块始终另查双时钟。异步采样无法排除两个样本之间的瞬态。保留独立的双时钟和配对检验。不能从 DPM 写入成功推断实际频率。
- 管理端失联、采样停滞、失锁、超时或异常时客户端中止负载进程组，禁止发布。正常结束、客户端断开、TERM、INT 或 HUP 都尝试恢复 auto 并回读。必须看到 restored auto。SIGKILL、驱动挂起、复位和断电不保证软件清理。若恢复失败，先停止工作流，在宿主机检查内核日志、温度和策略，必要时由管理员手动恢复 auto 并复查。
- 普通用户侧在运行目录旁的同名 .clocks 目录逐行保存请求、驱动、固件、读回、采样和恢复事件。若存在 incomplete 标记，保留现场并新建批次，禁止删除标记拼接成绩。工作流正式比较仅限同一设备和同一三域目标。

## STANDARD 三域预设

用户明确选择 DRM STANDARD 组合时，可以在普通用户的 Online 命令前指定 `GFX1100_STANDARD_MHZ=1904,1249,601`。三个数分别为 GCLK、MCLK、FCLK。该路径不需要 sudo 或另开 clock.sh。不能与手动管理端并用，也不能在手动管理端缺失时自动切换。驱动 STANDARD 绑定同一个上下文，SMU 13.0.0 选择基准核心频率、最高显存频率和最低 FCLK。必须同时符合请求值、驱动回读、持续监控和带载验收。结束时释放 DRM 状态并确认 auto。组合不符即停止，不接受 AUTO 成绩。
