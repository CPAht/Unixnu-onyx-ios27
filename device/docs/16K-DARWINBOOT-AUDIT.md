# 16 KiB 切换前的 DarwinBoot 依赖审计（32 MiB 对齐 / BLOCK_SIZE）

日期: 2027-01-01。对象: onyx (SM8735) UniXNU-onyx 构建所用 DarwinBoot。
背景: 旧 DarwinBoot 把内核物理加载基址按 2 MiB 对齐；16 KiB 页下 TTBR1 的
L2 block 是 32 MiB（`ARM_TT_L2_SIZE`），内核对齐要求升为 32 MiB。上游
UniXNU/DarwinBoot 的改动在 PR #13（head `65b337aa`，分支
`fix/block-size-32mb`；提交标题 `fix(boot): align kernel physical load base
to 32 MiB for 16K L2`），已并入 main。

## 1. 如何在仓库中定位 pinned 的 DarwinBoot commit 或 vendor 副本

DarwinBoot 在这个构建里同时存在 **两份可查的"位置"**，必须都看：

| 位置 | 路径 | 作用 |
|---|---|---|
| gitlink pin | UniXNU 父仓 `drivers/DarwinBoot`（子模块） | 声明上游版本；`git submodule update` 会签出它 |
| 真正被编进 FD 的工作树 | `.work/UniXNU/drivers/DarwinBoot/DarwinBootPkg` | Mu-Silicium 根下 symlink `DarwinBootPkg -> .../UniXNU/drivers/DarwinBoot/DarwinBootPkg`（另有 `UniXNUPkg -> .../UniXNU/package/UniXNUPkg`） |

定位命令（在 `.work/UniXNU`）：

```sh
# 1) 父仓记录的 pin（gitlink）
git ls-tree HEAD drivers/DarwinBoot
#   160000 commit e27fa7b0708023282b7bc9850e2b913efe96b51c  drivers/DarwinBoot

# 2) 工作树实际 HEAD 与 pin 的差异（'+' 前缀 = 工作树与 pin 不一致）
git submodule status drivers/DarwinBoot
#   +a004d92... drivers/DarwinBoot (heads/main-3-ga004d92)

# 3) 子模块自身历史 / 上游
git -C drivers/DarwinBoot log --oneline -5
git -C drivers/DarwinBoot rev-parse HEAD origin/main
git -C drivers/DarwinBoot remote -v        # https://github.com/UniXNU/DarwinBoot.git
```

2027-01-01 审计时的实际值：

- **pin (gitlink)** = `e27fa7b0708023282b7bc9850e2b913efe96b51c`（= 上游 `main` HEAD，
  标题 `fix(arm64): clean DarwinEnter instructions to PoC before disabling
  MMU/caches (#15)`；本子模块为 shallow clone，`e27fa7b` 是可见历史里唯一上游提交）。
- **工作树 HEAD** = `a004d92`（= `e27fa7b` + 本地 onyx 叠加 3 个提交：`c765c1c`
  OnyxMark、`f05fd70` OnyxHwProbe、`a004d92` TGran predicate 修复）。父仓
  `git status --short` 显示 `M drivers/DarwinBoot`（本地叠加尚未 bump 进父仓
  gitlink；Mu-Silicium 构建经 symlink 直接编工作树文件，所以**构建用的是工作树**）。
- **上游 PR #13 head** = `65b337aa6589121f6cea8305eef38aaa5d839146`（`refs/pull/13/head`
  与 `refs/heads/fix/block-size-32mb` 同 SHA）。`git fetch origin refs/pull/13/head`
  后 `git diff origin/pr13 e27fa7b -- DarwinBootPkg/Driver/DarwinBoot.c` 为**空**
  ——即 main 的 `e27fa7b` 已与 PR #13 的 DarwinBoot.c 完全一致。

## 2. BLOCK_SIZE 审计：是否 SIZE_32MB

**结论：已经是，无需升级或手动 apply。**

- `DarwinBootPkg/Driver/DarwinBoot.c:26-28`（工作树与 pin `e27fa7b` 相同）:
  ```c
  // Align the physical kernel load base to 32 MiB (ARM_TT_L2_SIZE for 16 KiB pages,
  // a multiple of 2 MiB for 4 KiB pages) so TTBR1 L2 block mappings match gVirtBase.
  #define BLOCK_SIZE   SIZE_32MB
  ```
- 使用点（工作树行号）：`596` `ALIGN_VALUE(PhysicalStart, BLOCK_SIZE) + (Kernel.Base &
  (BLOCK_SIZE-1))`；`646` `DarwinWindowStart(..., BLOCK_SIZE, ...)`；`1249/1265`
  `PlaceImage(BLOCK_SIZE + (Kernel.Base & (BLOCK_SIZE-1)), ...)` / window check
  `1286`。`SIZE_2MB` 只剩 `206`（WINDOW_SIZE 余量）与 `1341/1448`（固件 FDT /
  视频数据按 2 MiB 对齐，刻意保留，不要动）。
- 边界对齐：`663-684` 处 `Layout->Args/Tree/Ramdisk/TrustCache/Addon/Policy` 用
  `SIZE_16KB` 对齐（16K 页下正确，4K 也兼容）。
- 二进制核对：重建的 `DarwinBoot.efi` 反汇编里 `0x1ffffff`（32MiB-1）掩码 /
  `0x2000000` 常量共 8 处（如 `and x11,x11,#0x1ffffff`、`mov w0,#0x2000000`），
  与 `BLOCK_SIZE=SIZE_32MB` 一致。
- 若将来 pin 被回退到 `e27fa7b` 之前（或别的分支没有 PR #13）：升级办法是把
  `drivers/DarwinBoot` 切到 `e27fa7b`（main）或 `65b337aa`（PR #13 head），
  **不要只改第一处 `#define`**——`PlaceImage`/`DarwinWindowStart` 的 stride 与
  `Used > WindowSize - BLOCK_SIZE` 检查都靠同一个宏联动，手工 apply 时 596/646/
  1249/1265/1286 五处必须在同一份文件里同时生效。

附带发现（已本地修复）：`DarwinBoot.c:1459-1466` 交握大屏把 MMFR0 打出来时
`TGran16` 的判定写成 `(TGran16 != 0) ? supported : NOT` —— 反了。ARM ARM：
字段 `0b0000`（或带 LPA 的 `0b0010`）才是支持，`0b0001`/`0b1111` 不支持。本地
提交 `a004d92` 修成 `(v == 0 || v == 2)`。字段位序是对的（TGran4=[31:28]、
TGran16=[23:20]，见 `docs/16K-HARDWARE-PRECHECK.md` 修正记录）。

## 3. 16 KiB 启动失败：如何从观测区分「32 MiB 对齐缺失」与「其他 handoff 问题」

背景机制：16 KiB granule 的 L2 block = 32 MiB。XNU 16K 早启动用 32 MiB block
做 TTBR1 的 kernel 映射（`gVirtBase`/`start.s` bootstrap）。若 DarwinBoot 只按
2 MiB 对齐放下内核，`pa - va` 在 32 MiB 粒度的 block 索引上对不齐，结果在
`msr SCTLR_EL1` 打开 MMU 后**第一条取指**就同步异常（或映射错 PA）。此时
VBAR_EL1 向量本身也不在可用的映射里 → 无 panic 文本、无输出，表现为静默
停摆/复位。

### 信号 A：sink 阶段标记（kprobe 回读，不依赖屏幕）

现有标记（`0xA36E0000` 起，详见 `16K-HARDWARE-PRECHECK.md` / `HOUJI-MERGE-ANALYSIS.md`）：

| 地址 | 值 | 含义 |
|---|---|---|
| +0x00 | 0xC0FFEE21 | XNU `_start` 第一条指令已执行（entry probe stage1） |
| +0x04 | 0xC0FFEE22 | 已走到 `msr SCTLR_EL1` 之前（stage2，**MMU 即将打开**） |
| +0x08 | Video[0] | boot_args 帧缓冲基址（0=无效） |
| +0x10..+0x1C | 31/32/33/34 | DarwinBoot: Entry / `Boot()` / 即将 `DarwinEnter` / kernel 解析完 |
| +0x20.. | 51..5E | 菜单 `Boot.c` 路径（RunXnu / Locate / revision / StageKexts / 调 Boot） |

判读矩阵：

| 观测 | 结论 |
|---|---|
| 33 有、21 无 | DarwinEnter/跳转失败或进不到 `_start`（EL 层、entry 地址、cache）→ **handoff/入口问题，不是对齐** |
| 21 有、22 无 | 死在 `_start` → `SCTLR` 之间（典型：`msr TCR_EL1` 被 EL2 `HCR_EL2.TVM` 陷入，或 stub 自身异常）→ **TCR/EL2 问题，不是对齐** |
| **21、22 都有，之后无任何进展** | 恰好停在 MMU 打开边界：对齐缺失 / TGran16 不支持 / stage-2 拒绝 / 页表错误 —— **对齐是第一嫌疑**，用信号 B/C 定案 |
| 22 有且出现 post-MMU 标记（若后续加 `0xC0FFEE23` @ `arm_init`） | MMU 已健康开启 → 后续失败与对齐无关 |
| 31/32 有、33 无 | 卡在 EBS（DarwinBoot 屏上有 `EBS FAIL(...)` 大字）→ 与内核无关 |

关键点：**stage2 标记是在 `msr SCTLR_EL1` 之前写的**，所以「22 在、21 也在、
之后全无」是把故障钉在 MMU 开后的第一条指令/首个翻译上的必要且强信号；对齐
问题必然落在这个边界。

### 信号 B：DarwinBoot 交握屏/日志的数值算术（整数判据）

`DarwinBoot.c:1435-1466` 在 EBS 前用大字号（FrameBufferSerialPortLib）打印
交握参数，其中：
- `kernel va 0x…  pa 0x…`（`Kernel.Base` 与 `Address`）
- `args pa 0x…`、`entry pa 0x…`、`entry words …`（验证 macho 入口字读出）
- `ID_AA64MMFR0_EL1 0x… (PARange, TGran4, TGran16)`、`CurrentEL / SCTLR_EL1 / TCR_EL1`

对齐判据（直接来自 `596` 行代码 `Candidate = ALIGN_VALUE(PhysicalStart,
BLOCK_SIZE) + (Kernel.Base & (BLOCK_SIZE-1))`）：

```
16K 正确:  (kernel_pa - kernel_va) % 0x2000000 == 0
           即 kernel_pa & 0x1FFFFFF == kernel_va & 0x1FFFFFF
旧 2 MiB:  只满足 % 0x200000 == 0，通常不满足 % 0x2000000
```

- 屏上 `kernel pa` 与 `kernel va` 取低 25 位比较即可当场判定。**不相等 → 32 MiB
  对齐缺失是确定的**；相等且 21/22 后停摆 → 对齐不背锅，转查 TTBR/TGran16/EL2。
- `entry words` 读出的是内核入口前 16 字节机器码（正当应为 meaningful 指令），
  顺带证明 `PlaceImage`/读文件没问题（排除"压根没加载"）。
- 同时读屏上的 `TGran16` 一栏（注意上游 supported 判定是反的，本地 0064 后
  才修正；或直接读 sink `0xA36E4000` 原值自己解析）：若 TGran16∈{1,15}，则
  "16K 强制运行在仅 4K 支持的核上"也会产生「21+22 后停摆」，此时不是对齐问题
  而是硬件不支持——这是第三类，必须用原值区分。

### 信号 C：同 FD 的 4K vs 16K 对照（单变量）

用同一个 FD/容器只把 payload 换回 4 KiB 内核（4K 只要求 2 MiB 对齐，32 MiB 的
BLOCK_SIZE 是它的整数倍，因此 4K 在两种 BLOCK_SIZE 下都满足）：

- 4K 能过 22 并继续（有 post-MMU 进展/控制台/panic 文本）而 16K 在 22 后静默
  → 是 **16K 页粒度相关**（对齐/TGran16/TCR）而非 DarwinBoot handoff；
- 4K 同样停在 21 前 → handoff/loader 共性问题，与 16K 无关。

### 为什么「UEFI handoff 后立刻黑屏、无串口输出」指向对齐问题而不是显示/GPU

1. **发生时序**：32 MiB 对齐 fault 发生在 `common_start` 的 MMU 使能边界
   （`start.s`，内核第一条指令之后、C 代码之前）。XNU 控制台（`vcattach`）、
   IOKit、显示/GPU 驱动（IOMFB/AGX/我们的 GopFramebuffer 路线）都在数百毫秒
   甚至更晚之后，且必须先建立可用的 VA/PA 映射（MMU/VM 正常）才可能运行。
   显示/GPU 的问题不可能早于 MMU 自身失败出现——路径根本走不到那里。
2. **无输出是结构性的**：onyx 的启动链没有 XNU 串口重定向（FrameBufferSerialPortLib
   属于 DXE，handoff 后即失效）；16K 内核在 stage1/2 阶段本来就没有任何 console，
   也没有文本输出通道。因此"串口静默"本身不是区分依据，真正的依据是：
   (a) 现象**瞬时且确定**（每次 boot 都在同一处停，正是 MMU 打开后第一条指令）；
   (b) sink 21/22 在而之后无 post-MMU 标记 → 卡点就在 MMU 边界；
   (c) 交握屏 `kernel pa vs va` 的 32 MiB 同余算术；
   (d) 对照 4K 能过而 16K 不能（信号 C）。
3. **若是显示/GPU 问题**：内核应当已经跑过 MMU 边界（post-MMU 标记、后续阶段
   标记或 panic 文本会出现），设备通常仍活着（USB/心跳/日志），屏幕要么停在
   DarwinBoot 手写屏、要么黑但不复位；而如果显示从未初始化，XNU 的 panic
   screen 也可能不显字，但**不会**把 21/22 之后的进展一起抹掉。换句话说，
   "显示/GPU 坏"解释的是「有内核进展但看不到画面」，而"对齐缺失"解释的是
   「内核在画任何东西之前就死了」——两者用 sink 标记一读即分。
4. **"立刻"的区分**：对齐 fault 在 handoff 后微秒级、无任何中间画面；显示/GPU
   失败最早也要到内核驱动 probe 阶段（远晚），且之前一定经历过可观测的
   MMU 后标记/阶段。

## 4. 复核命令速查

```sh
# pin 与工作树
git -C .work/UniXNU ls-tree HEAD drivers/DarwinBoot
git -C .work/UniXNU submodule status drivers/DarwinBoot
git -C .work/UniXNU/drivers/DarwinBoot log --oneline -5
git -C .work/UniXNU/drivers/DarwinBoot fetch origin refs/pull/13/head
git -C .work/UniXNU/drivers/DarwinBoot diff origin/pr13 e27fa7b -- DarwinBootPkg/Driver/DarwinBoot.c
# BLOCK_SIZE 与 32MiB 常量
grep -n "BLOCK_SIZE\|SIZE_32MB\|SIZE_2MB" .work/UniXNU/drivers/DarwinBoot/DarwinBootPkg/Driver/DarwinBoot.c
# 二进制核对（Xcode llvm-objdump）
llvm-objdump -d .work/Mu-Silicium/Build/onyxPkg/DEBUG_CLANGPDB/AARCH64/DarwinBoot.efi | grep -E "0x1ffffff|0x2000000"
```

## 5. 本轮配套产物

- 0064 镜像：`artifacts/stage1/onyx-0064-stage3-16k-hwprobe.img`（sha256 见
  `stage3-acceptance-0064.json`）——在 0063（菜单路径 flush 打点）+ 16K sink-mark
  内核基础上，DarwinBoot 增加 `OnyxHwProbe`（MMFR0/PFR0/CurrentEL/MIDR/MPIDR/
  MMFR1/SCTLR ×16 副本写 PA `0xA36E4000`）并修正屏上 TGran 判定；交握屏照旧
  打印 kernel va/pa（信号 B 的判据来源）。
- 待真机 boot 回读后，把 `ID_AA64MMFR0_EL1`、`PFR0`、`CurrentEL` 原值写入
  `porting.toml`，并解除 `docs/16K-HARDWARE-PRECHECK.md` 第 4 节的 gate。
