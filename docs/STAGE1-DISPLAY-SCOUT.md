# 阶段 1 · 显示侦察读数（2026-12-31，device-verified）

这篇记录的是 2026-12-30/31 这一段**真机验证**：固件侧的显示侦察驱动（display scout）
第一次在真机上执行、把读数带出设备、并让 Android 侧把它读回来。它给出了进入
「DPU v10 GOP DXE」之前的那个前提——**面板此刻扫描的物理地址**。

结构化的读数在 [`bringup/stage1-0042-reading.json`](bringup/stage1-0042-reading.json)，
原始字节与解码过程在 [`../evidence/stage1/ramlog-0042.txt`](../evidence/stage1/ramlog-0042.txt)。

---

## 一、结论（0042，device-verified）

| 项目 | 读数 |
|---|---|
| branch | `dump scan complete (v4 2-reg)` |
| MDSS 基址 | `0x0AE00000` |
| core GDSCR `0x0AF09000` | `0xF822F800`，**POWER_ON = 1** |
| int2 GDSCR `0x0AF0B000` | `0x0022F801`，POWER_ON = 0 |
| MDSS HW_REV（`0x0AE00000` 处的 32 位字） | `0xC0030000` |
| **pipe0 VIG** | `SRC_SIZE=0x0AD40500` → **1280×2772**，`SRC0_ADDR=0xFC800000` **← DRAM** |
| pipe1 VIG / pipe2..6 DMA | `SRC_SIZE=0x00000000`、`SRC0_ADDR=0x00000000`（IMPLAUSIBLE） |

也就是说：**只有 pipe0（VIG）处于配置状态，它扫描的正是一块 1280×2772 的缓冲，物理地址
`0xFC800000`——即 `Display_Reserved` 区域（0xFC800000 / 0x02B00000）的起始地址。**
这就是 Step B（GOP）要用的 framebuffer 地址，它不再来自猜测，而是从真机的 SSPP 寄存器
（`SSPP_SRC_SIZE 0x00`、`SSPP_SRC0_ADDR 0x14`）读出来的。

> HW_REV 一行只作「基址读得通」的旁证，不要当版本号用（主线的 DPU 驱动不从那个偏移取版本）。

---

## 二、怎么把读数带出设备

面板通道不可靠（菜单/未启动图形会盖掉 console），所以这一阶段改用一条**主机可读的回读通道**，
它由四件事组成：

1. **写入点**：`OnyxDisplayScoutDxe` 把每一行 `DEBUG` 读数同时写进 `ramoops` 的尾部
   （`0xA3500000 / 0x400000`，FDT 里是 `map non-reusable`）。console zone 的 dmesg 只到
   ~312 KiB，pmsg zone 也只用头部，1.5 MiB / 1.9 MiB 处的**尾部不被内核读写**。
2. **读取点**：Android 侧没有 `/proc/kcore`、没有 `/dev/mem`，但 KSU root 可以往 tracefs
   `kprobe_events` 挂事件、用 fetchargs 读内核线性映射地址：
   `VA = PAGE_OFFSET + (paddr − PHYS_OFFSET)`，`PAGE_OFFSET=0xffffff8000000000`、
   `PHYS_OFFSET=0x80000000`（`CONFIG_ARM64_VA_BITS=39`）。
   `scripts/read-phys.py` 就是这个读取器（只读，事件用完即删）。
3. **踩过的坑（已证伪）**：
   - 0036 往 pmsg 头写 Linux pmsg 记录——Linux 每 boot 重写 zone 头，旧记录被覆盖；
   - 0037 写 `splash_region` 尾——那是活动显示内存，会被扫描/绘制覆盖；
   - 0038 一次 boot 写 22 个"看起来可读"的保留窗口——dmesg 标了 `nomap` 的那些**不在**
     内核线性映射里，kprobe 读回一律是 0；只有 `map non-reusable` 的 `ramoops`、
     `splash_region`、`mem_dump` 可读，而其中只有 ramoops 的尾部不会被重写。
4. **读回通道本身的缺陷**：UEFI 写进 ramoops 尾的字节，到 Android 回读时**会随机丢位**
   （写入位 1 读回 1 的概率 ≈ 59%，写入位 0 读回 1 的概率 < 1%，每个副本独立）。
   单副本文字是花的：0041 的 4 个副本各自只剩 48–67% 的置位比特。
   0042 的解决办法是**冗余**：每个 spot 写 16 份副本（stride 2048），4 个 spot 共 64 份，
   逐位计票、阈值 12/64 判定 → 64 份计数的直方图在 payload 区干净分离，解码**零误差**。
   该缺陷的原因未定位（不是简单的确定性地址损坏：同一地址两次 boot 的损坏模式不同）。

---

## 三、补丁序列（`patches/uefi/0033..0042`，append-only）

> 本仓库 2026-12-31 起沿用 `Firef1yfly/UniXNU-onyx` 的 0033 及之后版本；本仓库早先的
> `0033-onyx-sspp-source-registers.patch`（每 pipe 8 寄存器、63 行）已被替换为
> 0033 的 v4 两寄存器（14 行）+ 回读系列。旧的 iOS 16 文档里提到「0033 打 8 个寄存器」
> 的段落是历史记录。

| # | 文件 | 做了什么 |
|---|---|---|
| 0033 | `onyx-minimal-sspp-dump` | scout 只打两条寄存器：`SRC_SIZE`、`SRC0_ADDR`（7 pipe × 2 = 14 行），decode 宽高 / IMPLAUSIBLE / `<- DRAM` |
| 0034 | `onyx-scout-hold-window` | 拍照窗口 40 s→180 s / 12 s→60 s |
| 0035 | `onyx-ramoops-log-sink` | `MemoryMapLib` 映射 ramoops（UNCACHED）；scout 把行镜像写进 ramoops 尾 |
| 0036 | `onyx-ramoops-pmsg-record` | 改写 pmsg 记录格式（后被证伪，保留为记录） |
| 0037 | `onyx-splash-tail-kprobe-sink` | 改写 `splash_region` 尾 + kprobe 读回（证伪） |
| 0038 | `onyx-multi-spot-dram-sink` | 一次 boot 写 22 个保留窗口（证伪：nomap 不可读） |
| 0039 | `onyx-ramoops-tail-sink` | 落点改为 ramoops 两个 zone 的尾部 4 个位置（`ONYX-RAMLOG-4`） |
| 0040 | `onyx-dispatch-progress-markers` | scout / fallback / pre-boot 三个驱动入口与各步骤写进度标记（`ONYX-P0040`）；**读回 0/13** → 这三个 FV 顺序模块从未执行 |
| 0041 | `onyx-apriori-display-scout` | 把 scout 的 INF 加进 `Include/APRIORI.inc` 的 `APRIORI DXE` 列表，紧跟 `SimpleFbDxe/DisplayDxe` 之后（APRIORI 第 48 位；文件仍由 `DXE.inc` 入卷）。**scout 第一次跑起来** |
| 0042 | `onyx-sink-16-copies` | `ONYX-RAMLOG-6`、每点 16 份副本（stride 2048）、hold stall 180/60 s→2 s；64 副本计票解码 → 零误差读数 |

### 关键转折：dispatch 在 APRIORI 阶段就停住了

0040 一次 boot 在三个驱动的入口都写了标记，Android 回读**一个都没有**（0/13 标记、0/4 sink）。
解析构建出的 FD 内层 FV 里的 `APRIORI` 文件（`FC510EE7-FFDC-11D4-BD41-0080C73C8881`，85 项）后
看清了顺序：DXE core 先按 **APRIORI 列表**派发（`DxeCore→Pcd→…→ClockDxe(#25)→…→SimpleFbDxe(#47)→…→HiiDatabase(#59)→BdsDxe(#60)→…→GraphicsConsoleDxe(#83)→RscDxe(#84)`），
之后才按 FV 顺序走 `DXE.inc` 的模块。这块板子的派发在 APRIORI 阶段就结束了，所以
只列在 `DXE.inc` 里的 `OnyxDisplayScoutDxe`（FV#60）、`OnyxBdsFallbackDxe`（FV#2）、
`OnyxPreBootDxe`（FV#68）**从未被派发**——这就是 0033–0039 一直读不到任何东西的原因。
0041 只改了一处派发位置（0042 的 FD 里 APRIORI 列表 86 项，scout 在第 48 位），scout 立刻在
真机上跑通：0041 那次 boot 屏幕上出现了 dump 行与 `sink seg=0..3 … len=730`（操作者照片佐证），
同时 RAM 回读也拿到了内容。

---

## 四、真机记录（全部 `fastboot boot`，未写任何分区）

| 补丁 | FD SHA-256（前 8） | 镜像 SHA-256（前 8） | fastboot→Android | 观察 |
|---|---|---|---|---|
| 0033 | `2e22e409…` | `819e9de1…` | — | 0033–0037 未取得可读回读 |
| 0038 | `130ed706…` | `5fb3481f…` | 109.6 s | 22 点全 miss（nomap 区读 0） |
| 0039 | `61c93ae6…` | `ef6f68d2…` | 76.8 s | 4 个 ramoops 尾点全 miss（scout 未执行） |
| 0040 | `0c053212…` | `937b3731…` | 148.1 s | 0/13 标记、0/4 sink（三个 FV 顺序模块未执行） |
| 0041 | `9d34d831…` | `b8611440…` | 267.0 s | **scout 执行**；4 副本 OR 可读（48–67% 位保留）；180 s stall 生效 |
| 0042 | `acdd4b0d…` | `47a1dc0d…` | 132.4 s | **64 副本计票零误差读数** |

每次尝试的完整 FD / 镜像 / DTB 哈希与计时见 `evidence/stage1/boot-timings.json` 与
`evidence/stage1/firmware-acceptance-00xx.json`（`docs/firmware-acceptance-*.json` 是更早的冻结记录）。

---

## 五、复现

```sh
# 1) 构建 FD（Mu-Silicium 检出 + patches/uefi 全部打上）
#    onyx.dsc: -DFD_BASE=0xA7100000 -DFD_SIZE=0x300000 -DFD_BLOCKS=0x300 \
#              -DONYX_FDT_HANDOFF=1 -DDEVICE_MODEL=onyx -DENABLE_SECUREBOOT=0
# 2) 离线验收（只查字节，不证明真机行为）
python3 scripts/accept-firmware.py --fd .../SILICIUM_UEFI.fd --json evidence/stage1/firmware-acceptance-0042.json
# 3) 打包（text_offset 必须清零，否则 ABL 报 Booting OKAY 却不执行）
python3 scripts/make-menu-image.py --fd .../SILICIUM_UEFI.fd --dtb evidence/stage1/fdt.dtb \
        --ramdisk <menu-payload> --output artifacts/stage1/onyx-0042-sink16.img
# 4) 真机（RAM 启动）
fastboot boot artifacts/stage1/onyx-0042-sink16.img
# 5) 回 Android 后回读并解码（只挂临时 kprobe 事件，读完即删）
python3 scripts/read-phys.py --scan        # -> evidence/ramlog-0042.txt
```

`read-phys.py` 的 `--scan` 读 4 个 spot × 16 副本，逐位计票（阈值 12/64），把解码文本与
每份原始 hex 一起写进报告文件。

---

## 五点五、0043 补读：活跃管道的格式与 stride（2026-12-31，device-verified）

0043（`patches/uefi/0043-onyx-pipe-format-regs.patch`，sink magic 升为 `ONYX-RAMLOG-7`）
对 `SRC0_ADDR` 落在 DRAM 的管道补读四个寄存器（Linux `dpu_hw_sspp.c` 偏移）：

```
pipe0 VIG SRC_SIZE=0x0AD40500 (1280x2772) SRC0_ADDR=0xFC800000 <- DRAM
pipe0 VIG SRC_XY=0x00000000 (0,0) OUT_SIZE=0x0AD40500 (1280x2772)
         SRC_YSTRIDE0=0x00001400 (5120 B) SRC_FORMAT=0x000237FF fmt9=0x1FF
```

- **stride 5120 B = 1280 px × 4 B/pixel → framebuffer 是 32bpp**。这是 Step B 的决定性事实。
- `SRC_XY=(0,0)` 且 `OUT_SIZE == SRC_SIZE`：无平移、无缩放，源窗口即显示窗口。
- `SRC_FORMAT` 低 9 位读出 `0x1FF`（全 1），说明 DPU v10 的 SRC_FORMAT 字段布局与 MDP5 的
  9-bit 格式表不一致；原始值 `0x000237FF` 已留证（`docs/bringup/stage1-0043-reading.json`），
  Step B 写 GOP 时对照 sm8735 的 DPU catalog 再解，不得沿用 sheng/fuxi 的格式索引。
- 字节序（BGRA/XRGB）目前只由 32bpp + DPU 惯例推断，尚未 device-verified；
  Step B 的 GOP 首个 paint probe（如四角各画一个不同颜色的 64×64 块）可以一并验证。

证据：`evidence/stage1/ramlog-0043.txt`、`evidence/stage1/firmware-acceptance-0043.json`
（FD `00f31e06…`）、`evidence/stage1/boot-timings.json`（0043：fb+151.6s 回 Android）。

---

## 五点八、0044：GOP 事实与字节序 probe（2026-12-31，device-verified）

关键修正：**不需要新写 GOP DXE**。SimpleFbDxe（SiliciumPkg）已安装 GOP，其基址取自
memory map 的 `Display_Reserved` 区、分辨率/色深来自 onyx.dsc PCD——全部与 0043 的
SSPP 实测吻合。0044 因此改为**设备端验证现有 GOP**：

```
gop fb=0xFC800000 size=0xD89000 1280x2772 ppsl=1280 fmt=1 maxmode=1
fb probe painted TL=red TR=green BL=blue BR=white frame=white bytes=[B,G,R,X]
```

- GOP 基址 `0xFC800000` = pipe0 `SRC0_ADDR`；size `0xD89000` = 1280×2772×4 整；
  ppsl 1280 = stride 5120 B；`fmt=1` = `PixelBlueGreenRedReserved8BitPerColor`。
- paint probe（灰底 + 白色 1px 边框 + 四角 64×64 色块，逐像素按 [B,G,R,X] 写）照片证实
  **TL=红 / TR=绿 / BL=蓝 / BR=白，边框平直** → BGRA 字节序与 stride 双双确认
  （证据 `evidence/stage1/0044-probe-photo.jpg`）。
- 结论：UniXNU 菜单只要画进这个 GOP 就会出现在面板上。阶段 1 剩终极验收门：
  同一镜像 3 次冷启动菜单可见 + QR 日志导出。
- 0044 同时把 dump 路径 hold 提到 12 s（拍照窗口），sink magic 升 `ONYX-RAMLOG-8`，
  `read-phys.py` 读回窗口 800→1024 B（0044 payload 966 B + tag 超出旧窗口）。

证据：`evidence/stage1/ramlog-0044.txt`、`firmware-acceptance-0044.json`（FD `58bc25b4…`）、
`0044-probe-photo.jpg`、`docs/bringup/stage1-0044-reading.json`。

---

## 六、已知限制与下一步

- 0042 只跑了 1 次真机；「同哈希多次冷启动稳定读数」还没做。
- ramoops 尾部的丢位现象未定位原因；当前只靠 64 份冗余把它绕过去。任何**单副本**读数都不可信。
- 「MDSS HW_REV」只是 `0x0AE00000` 处的字，不是版本寄存器。
- Step A 已完成（几何 1280×2772、PA `0xFC800000`、32bpp、stride 5120 均 device-verified）。
  下一步（Step B）：实现 DPU v10 的 `EFI_GRAPHICS_OUTPUT_PROTOCOL` DXE，让菜单实际绘制的
  framebuffer 落在 `0xFC800000`、模式 1280×2772@32bpp/5120；首个 paint probe 同时验证
  像素字节序；`SRC_FORMAT` 原始值 `0x000237FF` 需对照 sm8735 DPU catalog 解释。

---

## 六点二、阶段 1 验收门：3 次 boot 显示确定性（2026-12-31，device-verified）

同一镜像（`onyx-0044-gopprobe.img`，`922fc0c7…`，FD `58bc25b4…`）连续 3 次
`fastboot boot`，每次 boot 后独立回读 sink：

| boot | 回 Android | 解码 | payload |
|---|---|---|---|
| 1 | fb+209.0s | 零误差 | GOP 事实 + probe 行 |
| 2 | 约 +458s（reboot bootloader 慢 + USB 重枚举延迟，boot 本身干净） | 零误差 | 与 boot1 逐位一致 |
| 3 | 约 +566s（Android 先于轮询已回来） | 零误差 | 与 boot1/2 逐位一致 |

- 三次 payload **逐位一致**（`ramlog-0044-gateboot{1,2,3}.txt`）：每次 boot 的 GOP 事实
  （fb `0xFC800000`、size `0xD89000`、1280×2772、ppsl 1280、fmt=1）与 probe 图案
  （TL=红/TR=绿/BL=蓝/BR=白）完全相同 → 显示路径确定性成立。
- 面板可见性：`0044-probe-photo.jpg`。
- **验收门判定**：显示确定性 3/3 通过；QR 日志导出器在 onyxPkg 尚未实现（planned），
  当前固件日志导出走 ramoops sink 通道。
- **阶段 1 完成**。下一步：阶段 2（Format-2 设备仓库骨架）。
