# onyx 最小显示闭合诊断（提示词 4：从 0xFC800000 到面板可见）

2027-01-01。参考 melvincarroz/ios-hyper 的 loader fb-base 识别机制设计。
原则：不写 GOP 驱动，只给最小诊断序列与判定标准；所有寄存器偏移要么已在本仓
device-verified，要么标注"待 pin 来源"（沿用 scout 的不猜硬件规则）。

## 0. 前提校正（重要：提示词里的两条假设已过时）

提示词说「GOP DXE 尚未落地」。**0044 已在真机证伪这一点**（证据
`evidence/ramlog-0044.txt` 第 91-94 行，ONYX-RAMLOG-8 sink）：

```
gop fb=0xFC800000 size=0xD89000 1280x2772 ppsl=1280 fmt=1 maxmode=1
fb probe painted TL=red TR=green BL=blue BR=white frame=white bytes=[B,G,R,X]
```

- GOP **已存在**：SiliciumPkg `SimpleFbDxe` 在 APRIORI 列表里紧排在
  OnyxDisplayScoutDxe 之前，报告的 Mode 与显示侦察完全一致（基址 0xFC800000、
  1280x2772、PixelsPerScanLine 1280、fmt=1 = PixelBlueGreenRedReserved8BitPerColor）。
- 扫描链**已经在工作**：面板能看到 DEBUG 文本、跑马、色条序列和菜单（0062-0064
  多轮照片）。这条扫描配置来自 ABL/Android 交接时留下的 DPU 状态——我们从未
  写过 MDSS 寄存器，SimpleFbDxe 只是把同一个缓冲声明成 GOP。菜单文本可读本身
  就隐式证明了字节序和 stride 正确（错序会显示颜色反转的乱色块）。
- 菜单出现前的整屏蓝/红/白是 OnyxPreBootDxe 的 blink 序列（541 行注释：
  前 6 秒 blink Display_Reserved，3-5 秒 blink Display_Demura），不是显示失败。
  0060 的 BlinkRegion 封顶已把其中一次失控填充修掉。

因此「显示闭合」剩余的不是"让 GOP 把地址画到面板上"（已闭合），而是四件
收尾事：字节序探针的照片级确认、SRC_FORMAT 解码口径、显示寄存器在整个 boot
期间是否被中途改写、以及把上述事实固化成门禁。下文按提示词 ①②③ 逐一给出。

## 1. ① loader 对应组件与打印现状

### 对应关系

| ios-hyper | onyx 当前引导链 |
|---|---|
| loader（打印 `display W x H at ADDRESS`） | **SimpleFbDxe**（GOP 安装者，APRIORI 槽位）+ **OnyxDisplayScoutDxe**（事实打印者） |
| `loader { fb-base = <...>; }`（board.dts） | `onyxPkg/Library/MemoryMapLib/MemoryMapLib.c` 的 `Display_Reserved 0xFC800000/0x02B00000` + SimpleFbDxe PCD（同值） |
| loader 靠 fb 地址识别板子 | 不适用——我们单板编译，无识别问题；等价物是 scout 用 SSPP `SRC0_ADDR` 反向**验证** fb 基址 |

### 是否已经打印过 framebuffer 地址：**是，三处**

1. scout SSPP 侧（0042，`ramlog-0042.txt:82`）：
   `pipe0 VIG SRC_SIZE=0x0AD40500 (1280x2772) SRC0_ADDR=0xFC800000 <- DRAM`
2. scout GOP 侧（0044，`ramlog-0044.txt:91`）：
   `gop fb=0xFC800000 size=0xD89000 1280x2772 ppsl=1280 fmt=1 maxmode=1`
   （写点：`OnyxDisplayScoutDxe.c` LocateProtocol 成功分支，约 765-830 行）
3. DarwinBoot 交握大屏（FrameBufferSerialPortLib 通道）也带 `video base`。

两条通道（硬件侧 SRC0_ADDR 与协议侧 GOP FrameBufferBase）互相独立地指向同一
地址——这就是我们版本的「display W x H at ADDRESS」，且已经 device-verified。

### 如需与 ios-hyper 格式字面对齐

最小改动：在 scout LocateProtocol 成功分支的 `SinkAppend("gop fb=...")` 之后
加一行别名（一处、零风险，只进 sink 不进屏）：

```c
SinkAppend ("display %u x %u at 0x%lx\n",
            Mi->HorizontalResolution, Mi->VerticalResolution,
            (UINT64)Gop->Mode->FrameBufferBase);
```

判定：这一行存在且 `at 0xFC800000` ≡ SRC0_ADDR 行 ≡ MemoryMapLib 常量，三个
来源一致即「loader 识别闭合」。若某次 boot 的 sink 里 `gop` 行缺失而
`ONYX-P0044` 打点停在 index 5（GOP 步之前），就是 ② 的假设 A。

## 2. ② 「GOP 未调度」vs「SRC_FORMAT 解码错」的第一观测信号

两个假设不再互斥地指向"面板不显示"（面板已显示），而是分别指向两类残留故障
形态。各自第一个应观测的信号：

### 假设 A：GOP DXE 未被调度（或被更早的异常打断）

**第一信号 = sink 里 `ONYX-P0044`/`ONYX-P0045` 打点序列与 `gop` 行的缺口。**
具体读法（复用现有通道，不新增硬件访问）：

- `read-onyx-sink.py` 读 ramoops 四槽（`ONYX-RAMLOG-A`，0xA3680000/0xA36F0000/
  0xA3880000/0xA38F0000）→ 解出打点行。
- 打点步序（`OnyxScoutMark`，0xA36A0000 + idx*0x100）：
  idx0-2 入口/mdss/GDSCR → idx3-4 SSPP dump → idx5 GOP locate → idx6
  `SCOUT-FB-PROBE` → idx7 内存图。
- **判定**：
  - 全序列 + `gop` 行都在 → 假设 A 排除（现状即如此）。
  - 序列停在 idx5 之前 → dispatch 链问题：查 APRIORI.inc 里 SimpleFbDxe 与
    scout 的相对位置（0041 教训：APRIORI 之外的 DXE.inc 条目在本板永不 dispatch）。
  - `gop locate failed Status=0x...` → 协议未安装：查 SimpleFbDxe 自己是否
    被调度/报错，**不是**去修 SSPP。

### 假设 B：SSPP SRC_FORMAT 在 DPU v10 上的解码不正确

**第一信号 = `SSPP_SRC_FORMAT`（pipe0 基址 0x0AE05000 + 0x30）的读回值与
ABL 基线 0x000237FF 是否漂移**（0043 device-verified：`fmt9=0x1FF`，当时
结论是"字段布局与 MDP5 9-bit 表不匹配，raw 值先行记录，格式问题归 GOP 侧"）。

- 观测点：第 3 节的前后采样（零额外代码路径）+ 现场照片。
- 判定：
  - 全 boot 期间 SRC_FORMAT 恒为 0x000237FF 且菜单/画面颜色正常（文本可读、
    灰阶不偏色）→ DPU v10 解码口径没问题，假设 B 排除；`0x000237FF` 从此
    作为 onyx 的 SSPP 格式真值存入 docs/TRUTH 类记录，格式解码工作**不需要
    做**（我们从不重配 SSPP）。
  - 读回值变了或画面偏色 → 只有在我们自己写 SSPP 之后才可能发生——先回答
    "谁写了它"（第 3 节采样能直接点名），格式编码对拍才是活任务，对拍来源
    用下游 msm-6.6 techpack/display 的 `dpu_hw_sspp.c`（DPU v10 目录），
    **不要**用 MDP5 表。
- 辅助照片判据（0044 已埋好探针，只差照片存档）：左上 64x64 块应为**红**、
  右上绿、左下蓝、右下白、四边 1px 白框。左上显示蓝 = 字节序反转（B/G 对调）；
  白框斜线 = stride 错。菜单可读已隐式覆盖两者，但照片是正式归档证据。

## 3. ③ 用 ramoops 通道在 GOP 前后采样显示寄存器

### 采样点设计（新增 ~40 行，挂在 scout 里，不新建驱动）

在 scout 的 idx4（SSPP dump 完成）与 idx7（内存图）之间插两个采样块，
各 16 副本 × 0x40（与 0064 OnyxHwProbe 同构，4/16 位阈值投票）：

| 块 | 地址 | 时机 |
|---|---|---|
| FBSample-A | PA 0xA36E7000 .. 0xA36E73FF | scout 入口、任何 GOP 访问之前（idx2.5） |
| FBSample-B | PA 0xA36E7400 .. 0xA36E77FF | scout 末尾、SinkFlush 前（idx7.5，即 SimpleFbDxe 已跑完、blink/菜单渲染已发生后） |

每副本 0x40 布局（word0 magic，word1-10 寄存器读回，word11 采样时刻
`GetTime` 低 32 位，供排序）：

| 偏移 | 内容 | 来源寄存器 |
|---|---|---|
| +0 | 0xC0FFEE91（A）/ 0xC0FFEE92（B） | magic |
| +4 | core GDSCR | 0x0AF09000（0042 device-verified，POWER_ON=bit31、SW_COLLAPSE=bit0） |
| +8 | SSPP SRC_SIZE | 0x0AE05000 + 0x00 |
| +12 | SSPP SRC0_ADDR | 0x0AE05000 + 0x14 |
| +16 | SSPP SRC_YSTRIDE0 | + 0x24 |
| +20 | SSPP SRC_FORMAT | + 0x30 |
| +24 | SSPP OUT_SIZE | + 0x0C |
| +28 | SSPP SRC_XY | + 0x08 |
| +32 | pipe enable 代理（见下） | 待 pin，见下 |
| +36 | MDSS HW_REV（完整性自检，应恒 0xC0030000） | 0x0AE00000 |

所有 MMIO 访问沿用 v2 定下的安全序：先确认 core GDSCR POWER_ON=1 才读 MDSS。

### pipe enable 代理：两个候选 + 一条零猜测备胎

DPU v10 没有 SSPP 级 enable 位——使能体现在 CTL 层。候选（**偏移必须先从
onyx vendor kernel 的 `dpu_catalog`/`dpu_hw_ctl.c` 对应版本 pin 出来，禁止照
抄 MDP5 或别的 SoC**）：

1. `CTL_0.CTL_LAYER_0`（ctl0 基址候选 MDSS+0x2000）——值为 pipe0 的 SSPP id
   即表示 pipe0 挂在活动图层上。
2. `INTF_0.INTF_TIMING_ENGINE_EN`（intf0 基址候选 MDSS+0x60000）——时序引擎
   使能位，扫描在跑时应为 1。

零猜测备胎（本轮推荐先用它）：**不采 enable 位，改为采样 word+32 = SRC0_ADDR
的第二次读**。理由见判定表——我们从不写 MDSS，"enable 是否被接受"这个命题
在我们的链路里是伪命题；真正要抓的是"配置有没有被人中途改写"。

### 回读与判定标准

回读：`python3 scripts/read-onyx-sink.py`（扩一个 sample 模式）或直接
kprobe 读 0xA36E7000/0xA36E7400，16 副本按位投票（阈值 4）。

| 观测 | 判定 |
|---|---|
| A 块 magic 完好、B 块为空/旧值 | scout 在 idx2.5 后死了 → 转假设 A 排查（这是新探针的自检） |
| A=B 全部字段逐位相等（含 GDSCR/FORMAT/STRIDE） | **全 boot 无人碰 MDSS 配置** → 面板内容变化全部来自帧缓冲写入（blink/菜单），显示链路闭合成立；SRC_FORMAT 0x000237FF 定为真值 |
| A≠B：SRC0_ADDR 变 | 有人重指了扫描源 → 找写入者（新增 DXE/ABL 残留），fb 基址闭合被打破，**优先级最高** |
| A≠B：SRC_FORMAT 变 | 管线被重配 → 颜色异常归它；按 ② 假设 B 的对拍来源修 |
| A≠B：GDSCR POWER_ON 0→1 变化 | 电源域被折叠/恢复 → 检查谁动了 SW_COLLAPSE（int2 GDSCR 0x0AF0B000 常态 OFF，别误报 core） |
| A≠B：SRC_SIZE/OUT_SIZE 变 | 分辨率重配 → 与 GOP Mode 对照，GOP 报告值失效 |

### 收尾门禁（显示闭合转 hardware-verified 的条件）

1. [ ] 字节序探针照片归档（0044 已埋，四角颜色按预期）——可顺带在下一轮
   0065 boot 里拍照
2. [ ] FBSample A/B 逐位相等（或差异点被 ①②③ 定位归因）
3. [ ] `display %u x %u at 0x%lx` 别名行落 sink，与 SRC0_ADDR/gop 行三源一致
4. [ ] SRC_FORMAT=0x000237FF 等六寄存器真值写入 16K-HARDWARE-PRECHECK 同级
   的真值表（TRUTH 类）
