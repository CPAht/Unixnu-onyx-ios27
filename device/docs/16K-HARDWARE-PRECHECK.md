# onyx 16 KiB CPU 页表：构建前真机硬件事实清单

日期: 2027-01-01。适用范围: onyx (SM8735) UniXNU 4 KiB -> 16 KiB 切换。
依据: `UniXNU/docs/zh/porting/page-tables.md`（硬件前提：所有启用 CPU 的
`ID_AA64MMFR0_EL1.TGran16` 支持 16 KiB，且 EL2 Hypervisor 允许 `TCR_EL1`
(`TG0 = 2`, `TG1 = 1`)）、`docs/zh/xnu/four-k-page-tables.md`、
`osfmk/arm64/proc_reg.h`（`TCR_TG0_GRANULE_16KB = 2<<14`、
`TCR_TG1_GRANULE_16KB = 1<<30`、`BCM2837` 4K 为 `TG0=0/TG1=2`）、
`osfmk/arm64/start.s:654-655`（`common_start` 写 `TCR_EL1_BOOT`）。

当前状态（先记一笔）: `configs/onyx_defconfig` 的
`CONFIG_XNU_ARM64_16K_PAGES=y`、`board.toml [arch] page_size = 16384` 已在
提交 120f8f0 落地，但以下真机事实尚未取回 - 在完成本节清单之前只能视为
candidate，不能作为已确认配置。

## 0. 记录方式

每项结果写入 `porting.toml`（硬件事实 finding）。探针统一走既有通道：
UEFI 探针把结果写 ramoops 保留区（PA 0xA36E0xxx，多副本 + `dc civac` 后
`scripts/read-phys.py` kprobe 回读）；内核阶段用 entry probe 的 sink 标记。

## 1. ID_AA64MMFR0_EL1：TGran16 支持判定

字段布局（ARM ARM 64-bit ID 寄存器）:

| bits | 字段 | bits | 字段 |
|---|---|---|---|
| [3:0] | PARange | [35:32] | TGran4_2 |
| [7:4] | ASIDBits | [39:36] | TGran64_2 |
| [11:8] | BigEnd | [43:40] | TGran16_2 |
| [15:12] | SNSMem | [31:28] | **TGran4** |
| [19:16] | BigEndEL0 | [27:24] | TGran64 |
| [23:20] | **TGran16** | | |

（2027-01-01 修正：上一版把 TGran16/TGran4 两栏写反了。正确位序与 ARM ARM、
XNU `proc_reg.h` 注释表、EDK2 `AArch64.h` 的 `AARCH64_MMFR0_TGRAN4_FIELD=28`
一致：**TGran4=[31:28]、TGran64=[27:24]、TGran16=[23:20]**；`_2` 组同理
TGran4_2=[35:32]、TGran64_2=[39:36]、TGran16_2=[43:40]。DarwinBoot.c 交握屏
打印的 `(Mmfr0 >> 28) & 0xF` 标 TGran4、`(Mmfr0 >> 20) & 0xF` 标 TGran16 是
对的；错的只是它的 supported 判定 —— 上游写 `(TGran16 != 0) ? supported`，
而 ARM ARM 是 field==0b0000/0b0010 为支持、0b0001/0b1111 为不支持，本地已修
（见下）。）

自检：onyx Android 以 4 KiB 页运行，所以 TGran4 必须是 `0` 或 `2`；若解出
`1`/`15` 说明位序或读数有误。

**读法（fastboot / Android 侧）**

- Android 用户态 (`EL0`) 不能 `MRS` 该寄存器（会陷入），`/proc/cpuinfo` 也
  没有；onyx 无 `/dev/mem`（CONFIG_DEVMEM=n）。所以 Android 侧只有两条路:
  (a) 回读上一步 sink；(b) 内核侧 per-CPU 探针（参考 fuxi 的
  `fuxiTgran16ProbeThread`: 每个 CPU 读 `MIDR_EL1/MPIDR_EL1/ID_AA64MMFR{0,1,2}_EL1`
  并打印 `[fuxi-tgran16] ... mmfr0=0x... tg16=... tg16_2=...`）——需要之后
  在 onyx 内核 patch 里加一次性线程。
- **fastboot 路线（可立即做）**: `fastboot boot` 一版带探针的 onyx 镜像，
  DXE 探针（沿用 Scout/PreBoot 的 sink 写通道）执行:
  `mrs x0, ID_AA64MMFR0_EL1`、`mrs x1, ID_AA64PFR0_EL1`、`mrs x2, CurrentEL`、
  `mrs x3, MIDR_EL1`、`mrs x4, MPIDR_EL1`，各写 16 份副本到 sink，
  `dc civac` 后重启回 Android，kprobe 投票解码。
- 要求的粒度是「**所有启用的 CPU 核心**」（onyx: 1x Cortex-X4 + 7xA720）。
  UEFI 探针只跑 boot CPU；其余核需 per-CPU 探针（上面的 (b)）或内核补丁里
  在 `armcpu_cpu_init_completed` 后遍历所有核心读取。异构核若个别不同，就
  不能只按 boot CPU 的读数放行。

**解析与判定**

```
tgran16 = (id_aa64mmfr0_el1 >> 20) & 0xF
tgran4  = (id_aa64mmfr0_el1 >> 28) & 0xF   # 自检：应为 0 或 2
```

| TGran16 | 含义 | 判定 |
|---|---|---|
| 0b0000 | 支持 16 KiB | 支持（进入第 2 项） |
| 0b0010 | 支持 16 KiB + 52-bit VA/PA (FEAT_LPA) | 支持（进入第 2 项） |
| 0b0001 | 不支持 16 KiB | **不支持** |
| 0b1111 | AArch64 状态不支持 16 KiB | **不支持** |

三态结论:
- **不支持** = TGran16 ∈ {1, 15} → 只能 4 KiB，不再测 EL2。
- **支持** = TGran16 ∈ {0, 2} 且第 2 项证明 `TCR_EL1` 写入放行。
- **需要 EL2 配合** = TGran16 ∈ {0, 2} 但第 2 项显示 EL2 不放行/TVM 陷入；
  在拿到 EL2 放行前不能置 `CONFIG_XNU_ARM64_16K_PAGES=y`。

同时记录（同一批读数）: PARange、ASIDBits、TGran4/TGran64、ID_AA64PFR0_EL1
的 EL0/EL1/EL2/EL3 字段与 ID_AA64MMFR1/2 原值，作为 16 KiB 下 T0SZ/T1SZ、
ASID 位宽、PAN 等假设的基线。

## 2. EL2 Hypervisor 是否允许 16 KiB TCR_EL1 (TG0=2, TG1=1)

先确认 EL2 的事实:
1. `ID_AA64PFR0_EL1.EL2` [11:8]：0 或 2 = 实现了 EL2；1 = 未实现（此时无 EL2
   限制，第 2 项自动通过，但硬件 TGran16 仍按第 1 项）。
2. 我们启动链的当前 EL：探针读 `CurrentEL`（DarwinBoot 只接受 EL1:
   `DarwinCurrentEl() == 4`；当前已验证 DarwinBoot 进入成功）。
3. Android 侧的 hypervisor 痕迹（仅作参考，不代替本 payload 路径的实测）:
   `adb shell su -c 'dmesg | grep -iE "gunyah|hyp|el2|kvm|pkvm"'`、
   `/proc/cmdline`、DT `/proc/device-tree/` 里 hypervisor 相关节点。
   fastboot boot 我们自己的 boot.img 时 XBL 是否仍起 EL2 hyp 是设备事实，
   必须从我们的启动链里实测。

**判定方法（决定性证据）**：在 16 KiB 内核的
`common_start`（`start.s:654` `MSR_TCR_EL1_X1`）前后加 sink 标记:
- `.../TCR 前` = 0xC0FFEE61，`TCR 后` = 0xC0FFEE62（写 PA sink + dsb）。
- 配合现有 entry probe 的 stage1 (0xC0FFEE21，内核入口) 与 stage2
  (0xC0FFEE22，`msr SCTLR_EL1` 前)。
- 回读判定:
  - 61 与 62 都在 -> `TCR_EL1` 写未被 EL2 拦截（且各 CPU 重复验证）。
  - 61 在、62 不在 -> `msr TCR_EL1` 当场陷入/异常 -> **EL2 不允许**。
  - 21/22 在而 61 不在 -> 没走到 TCR 写（更早的启动问题）。
  - 21、22 都在但之后无进展 -> TCR 写成功、MMU 启用后立刻 fault。

**典型失败阶段与信号**（供对照）:
- 若 EL2 设置 `HCR_EL2.TVM=1` 陷入 EL1 对 `TCR_EL1/TTBR*_EL1/SCTLR_EL1` 的
  访问：在 `common_start` 的 `msr TCR_EL1, x1` 处被陷入到 EL2
  （ESR_EL2 EC=0x18 MSR/MRS trap, ISS 指 TCR_EL1 写）。hypervisor 不模拟时
  通常回注 Undefined Instruction（ESR_EL1 EC=0x00）或直接复位/杀 VM。
  设备表现：bootstrap 页表已建、MMU 尚未开，ACPI/视频控制台都还没初始化，
  所以**屏幕无任何 panic 文本**：要么停在灰白/探针屏（挂起），要么整机
  重启回 Android/fastboot。sink 标记：21 有、61 有、62 无（22 无）。
- 若硬件 TGran16=1（不支持）却被强制配成 16K：TCR 写本身不一定陷入；
  首次用 16K 粒度做翻译时 `msr SCTLR_EL1` 之后的取指/取数发生同步异常
  （ESR_EL1 EC=0x20/0x24，DFSC = translation fault 级），ELR 落在
  `start.s` 开 MMU 后的第一条指令附近；同样无 console 输出。
  sink 标记：21、22 都在，之后无进展。
- 若 EL2 stage-2 拒绝/ipa fault：同样在开 MMU 后以 data abort 出现，
  ESR_EL1 EC=0x24；sink 标记同样是 21+22 后停摆。

## 3. 回退到 4 KiB 的配置要求

若 TGran16 支持但 EL2 不放行（或直接不支持）: **回退 4 KiB**（不要在
16 KiB 上硬扛）：

```ini
CONFIG_XNU_ARM64_16K_PAGES=n
CONFIG_XNU_NATIVE_CS_HASH_CACHE=y
```

- `CONFIG_XNU_NATIVE_CS_HASH_CACHE` **必须恢复成 `y`**（等价
  `XNU_NATIVE_CS_HASH_CACHE=1`）。原因：4 KiB 内核通过
  `native-4k-signature-hash-cache` 接受 `pageSize=14` 的 CodeDirectory 并从
  已验证的 16 KiB 块派生 4 KiB 哈希表；16 KiB 内核直接校验 16 KiB
  CodeDirectory，不需要它（框架 `scripts/unixnu/kernel.py` 在 16K 且
  defconfig 没有显式覆盖时会自动强制 `XNU_NATIVE_CS_HASH_CACHE=0`，
  `build-xnu-4k-baseline.sh:292` 同样处理）。所以回退时:
  - 确认 `configs/onyx_defconfig` 里不要残留 `CONFIG_XNU_NATIVE_CS_HASH_CACHE`
    的显式 `n`/`0` 覆盖（当前它没写，4K 下从 os profile 继承 `=y` OK）；
  - 若保留了 16K 时期显式写的 `=n`，要么删掉、要么改 `=y`；
  - 同时 `board.toml [arch] page_size` 回 4096（或删掉，用 OS profile 默认）；
  - `patches/xnu/onyx-16k-pages.patch` 在 `XNU_ARM64_16K_PAGES=n` 时被
    `#if defined(XNU_ARM64_16K_PAGES) && XNU_ARM64_16K_PAGES` 关闭，可保留；
  - `vm_compression_limit=163840` 是 peridot 的 16K 值，回 4K 时按需恢复默认。
- 构建脚本自带页模式切换清理（`.page-size-mode` / `.native-cs-hash-cache-mode`
  不一致会删 obj），切模式无需手工清 build。

## 4. 构建前 gate 一览

1. [ ] 每核 ID_AA64MMFR0_EL1.TGran16 ∈ {0,2}（记录原值；不等 → 停）
2. [ ] 每核 TGran4 ∈ {0,2}（自检位序）
3. [ ] ID_AA64PFR0_EL1.EL2 与当前 EL；EL2 实现时记录 hypervisor 痕迹
4. [ ] 16K 探针 sink: TCR 前/后（61/62）都出现 = EL2 放行；
       只 61 = 需 EL2 配合 -> 按第 3 节回退 4K 或在 porting.toml 登记阻塞
5. [ ] 16K 探针 sink: 21/22 出现且后续不因翻译 fault 停摆（可选加早期
       console 或更细步骤标记）
6. [ ] 结果写入 porting.toml（hardware facts / bring-up finding）

## 5. 探针落地状态（2027-01-01）

**DXE 硬件事实探针（0064）**：`OnyxHwProbe()`（DarwinBoot 本地叠加，在
`DarwinBootEntry` 内调用）读取 `ID_AA64MMFR0_EL1 / ID_AA64PFR0_EL1 /
CurrentEL / MIDR_EL1 / MPIDR_EL1 / ID_AA64MMFR1_EL1 / SCTLR_EL1`，以 16 份
副本写入 PA `0xA36E4000`（stride 0x80，每份 64B，`dc civac` 刷出），回读用
kprobe 位阈值投票：

| 偏移 | 字段 |
|---|---|
| +0 | magic `0xC0FFEE71` |
| +4 | ID_AA64MMFR0_EL1 lo/hi（TGran16=[23:20] @ bit 20..23，TGran4=[31:28]） |
| +12 | ID_AA64PFR0_EL1 lo/hi（EL2=[11:8], EL1=[7:4], EL0=[3:0]） |
| +20 | CurrentEL lo/hi（bit[3:2]=EL） |
| +28 | MIDR_EL1 |
| +36 | MPIDR_EL1（含 Affinity 字段，boot CPU 应是 CPU0） |
| +44 | ID_AA64MMFR1_EL1（VH=[19:16]） |
| +52 | SCTLR_EL1 |

同时把交握大屏输出（DarwinBoot.c:1435-1466，经 FrameBufferSerialPortLib）
落到屏上：`kernel va/pa`、`args pa`、`entry pa`、`entry words`、`video
base`、`CurrentEL/SCTLR_EL1/TCR_EL1`、`ID_AA64MMFR0_EL1 0x… (PARange …
TGran4 … TGran16 …)` —— 其中 TGran16 supported 判定本地已修为
`field==0||field==2`（上游 `!=0` 是反的）。

镜像: `artifacts/stage1/onyx-0064-stage3-16k-hwprobe.img`（基于 0063 的
菜单路径 flush 打点 + OnyxHwProbe；payload kernel 仍为 16K sink-mark 版）。
状态: **待真机 boot + kprobe 回读**（`adb reboot bootloader` → `fastboot
boot` → 设备重启回 Android → `python3 scripts/read-phys.py` 读
`0xA36E4000..0xA36E47FF`）。

**TCR 61/62 探针（下一步）**：等 DXE 探针给出 TGran16 与 EL 层数后，在
16K 内核 `start.s` `common_start` 的 `MSR_TCR_EL1_X1`（start.s:654-655）前后
插 sunk 写 `0xC0FFEE61/62`（PA `0xA36E0030/0xA36E0034`），重编内核 + 重打
payload，再按第 2 节判定矩阵读回。

**gate 状态（更新）**：
- [ ] 1. TGran16（DXE 探针 0064 待读）
- [ ] 2. TGran4 自检（同上）
- [ ] 3. PFR0.EL2 / CurrentEL（同上；boot CPU）
- [ ] 4. TCR 61/62（待 16K 内核重编）
- [ ] 5. 21/22 后无翻译 fault 停摆（0063/0064 已同时带菜单路径打点）
- [ ] 6. 写入 porting.toml 并解除 120f8f0 16K 配置的 provisional 标记
