# UniXNU · Redmi Turbo 4 Pro (onyx) — ios27 线（原 onyx-ios16-port）

> **2026-12-31 更名为 `Unixnu-onyx-ios27`**。下面的 iOS 16 / XNU 8796 文档、脚本、补丁
> （`docs/*-8796.md`、`patches/xnu-8796/`、`profiles/os/ios-16.5.1-20F75/`、`builds/` 等）是前一阶段
> 的历史记录，原样保留；当前推进的是 **阶段 1 · 显示侦察 → DPU v10 GOP（XNU 12377 线）**：
> `patches/uefi/0033..0043`、[`docs/STAGE1-DISPLAY-SCOUT.md`](docs/STAGE1-DISPLAY-SCOUT.md)、
> `evidence/stage1/`。

> 规范的 Format-2 设备仓库树在 [`device/`](device/)（board.toml / porting.toml / feeds.toml / configs / dts / package / patches；root 下的 patches/tests 是其历史副本）。

## 最新进展（2026-12-31，device-verified）

| 项目 | 结果 |
|---|---|
| 显示侦察读数 | **已拿到**（0042，64 副本计票解码零误差）。`pipe0 VIG SRC_SIZE=0x0AD40500` → 1280×2772，`SRC0_ADDR=0xFC800000 <- DRAM`；其余 6 条 pipe 全 0；`core GDSCR 0xF822F800 (POWER_ON=1)`、`int2 GDSCR 0x0022F801`、`MDSS HW_REV 0xC0030000` |
| 结论 | 唯一活跃扫描管道是 pipe0，面板扫描的 framebuffer 物理地址 = **`0xFC800000`**（`Display_Reserved` 起始），1280×2772 |
| 0043 补读 | `SRC_YSTRIDE0=0x1400`（**5120 B = 1280px × 4B → 32bpp**）、`SRC_XY=(0,0)`、`OUT_SIZE=1280×2772`（无缩放）、`SRC_FORMAT=0x000237FF`（原始值留证；DPU v10 的格式字段布局与 MDP5 9-bit 表不符，待 Step B 对照 sm8735 catalog） |
| 回读通道 | UEFI 写进 `ramoops` 尾部（`map non-reusable`），Android 侧用 tracefs kprobe 读线性映射地址；字节会随机丢位，0042/0043 用 4 spot × 16 副本 + 逐位计票（阈值 12/64）零误差还原（`scripts/read-phys.py --scan`） |
| 关键转折 | 派发顺序是先 APRIORI 列表、再 FV 顺序；这块板子在 APRIORI 阶段就停住，所以只列在 `DXE.inc` 的 scout 从未执行（0040 的 0/13 进度标记）。0041 把 scout 加进 `APRIORI.inc`（紧跟 `SimpleFbDxe`，第 48 位）后跑通 |
| 补丁 | `patches/uefi/0033..0043`（本仓库 2026-12-31 起改用 Firef1yfly 线的 0033 v4 两寄存器 dump；原 `0033-onyx-sspp-source-registers` 已移除） |
| GOP 验证 + 字节序（0044） | **通过**。已装 SimpleFbDxe GOP 与实测 pipe0 完全一致（fb `0xFC800000`、size `0xD89000`=1280×2772×4、ppsl 1280=5120B、`fmt=1` BGRA）；paint probe 四角色块 TL红/TR绿/BL蓝/BR白 全部正确、边框平直（照片证据）→ **BGRA 字节序 device-verified**。结论：无需新写 GOP DXE，菜单画进现有 GOP 即可见 |
| 阶段 1 验收门（显示确定性） | **通过**（0044 镜像 `922fc0c7…` 连续 3 次 boot，三次 sink 解码 payload **逐位一致**，GOP 事实与 probe 图案每次相同；面板可见性有照片证据）。QR 日志导出器尚未实现（planned），当前固件日志走 ramoops sink 通道 |
| 阶段 2：Format-2 骨架验证 | **通过**。以 Firef1yfly/UniXNU-onyx 骨架为基础：`./unixnu defconfig/fetch/status/tree` 全部通过（无冲突，unixnu.lock 已固定 xnu d8b80295/edk2 cfb93724 等源），官方 porting-record 检查器 **13 个结构化区域全部通过**；display 区域升级为 **device-verified**（0042–0044 证据入册） |
| 下一步 | 阶段 3：最小内核启动（单核 console-only → SMP/PAC），需先用运行时证据填 DTS 的 memory@0 占位 |


把一台 **Redmi Turbo 4 Pro / POCO F7（onyx，高通 SM8735 / 骁龙 8s Gen 4，16GB+1TB，1280×2772）**
按 [UniXNU](https://github.com/UniXNU/UniXNU) 框架往 **iOS 16.5.1（20F75 / Darwin 22 / XNU 8796）** 上推的工程记录。

基线来自社区仓库 `Firef1yfly/UniXNU-onyx`（BSD-2-Clause-Patent，见 [NOTICE](NOTICE)）：它把 onyx 的
Mu-Silicium UEFI 固件推到了「DXE 派发、OnyxPreBootDxe 启动 UniXNU.efi、菜单在跑但屏幕不可见」的位置，
目标 OS 是 iPadOS 17.7.11。本仓库在这套工作之上把目标换成 **iOS 16**，补齐它需要的 profile、内核构建、
prelink、payload 与 boot 镜像链，并在真机上第一次让这块面板亮了起来。

> 这是**研究记录**，不是发行版。本仓库只包含自己写的文档、脚本、补丁和配置；**不含** Apple 源码、IPSW、
> Apple 二进制（预链接内核 / 内核产物）、小米固件。复现请自备合法来源的 XNU 源码与 20F75 恢复包。
> 所有镜像只在本地生成，仓库里只留它们的 sha256 与校验描述。

---

## 当前状态（2026-12-24 冻结）

| 环节 | 状态 | 说明 / 证据 |
|---|---|---|
| 设备事实采集（adb 只读） | ✅ 完成 | DRAM 21 个非零窗口（15.235 GiB，起点 `0x81300000`，最高到 `0xB_00000000`）、MDP `0xAE00000`、DSI0 `0xAE94000`、DISP_CC `0xAF0F000`、面板 `o10u_42_02_0a_dsc_vid`（video mode 1280×2772@120，DSC）、UFS 4.1、Novatek SPI 触控、WCN7750。`docs/DEVICE-FACTS.md` |
| iOS 16.5.1（20F75）OS profile | ✅ 完成 | 上游 `profiles/os/` 只有 17.7.11 / 26.5.2 / 27.0.1 / macOS 27.3，全部是 XNU 10063/12377。本仓库新建 **XNU 8796** 骨架，IPSW 实测真值已填，11 项 `REQUIRED_` 有意留空。`docs/IOS16-PROFILE.md` |
| 8796 补丁 rebase | ✅ 完成 | arch 层 56 条补丁 **56 / 56** 落地；`patches/xnu-8796/` 10 条替代版；prelink 补丁 2 条。`docs/REBASE-8796.md` |
| 内核构建（XNU 8796.121.2 RELEASE arm64） | ✅ 完成 | 从「CLT 缺 `migcom`/`iig`，一行都编不了」到 `make all` 返回 0；12 层工具链障碍 + 3 条源码补丁；产物 `mach.release.bcm2837` 9,035,328 B（二进制不入库）。`docs/BUILD-8796.md` |
| prelink（20F75 kext 闭包 + 自编内核） | ✅ 完成 | 30 个 kext 组件 → `onyx-candidate-03.macho`（47,149,056 B，sha256 `dbaa3943…`）；`early_security_init` 接上；十项结构审计 **10 pass / 0 fail**。`docs/PRELINK-8796.md` |
| ADT 生成（主机侧） | ✅ 完成 | DRAM 收敛成一段 8 GiB 窗口（`0xA_00000000 + 0x2_00000000`，`owned_memory_size` 4 GiB），主机生成 ADT 并把 `/chosen` 每个值从字节里回搜校验。`docs/BOOT-WINDOW.md` |
| Mu-Silicium 固件（onyxPkg） | ✅ 已编出 | 27 条 UEFI 补丁；DEBUG / RELEASE FD 均 3,145,728 B（RELEASE 两次构建一致：`a534d71c…`；DEBUG 不可复现，必须钉 sha256）。`docs/BOOT-IMAGE-CHAIN.md` |
| boot.img 打包链（固件卷 + 192 MiB payload + 实测设备树） | ✅ 完成 | `boot-onyx.img` 11,194,368 B；离线回读 17 项全过；全仓 385 tests OK。`docs/BOOT-IMAGE-CHAIN.md`、[docs/images/](docs/images/) |
| 定位并修掉 ABL `Invalid Parameter` 根因 | ✅ 完成 | arm64 头里 kernel 偏移 `0x10` 的 `image_size` 必须覆盖**整个 kernel 字段**（shim + 固件卷 + 追加设备树 = 3,991,007 B），否则 ABL 在下载/校验阶段直接拒绝。`scripts/unixnu/bootimg.py` 已改，`verify()` 与 `scripts/check-boot-images.py` 都会断言 |
| 真机 `fastboot boot` 把固件跑起来 | ✅ 已达成的最高点 | 修好 `image_size` 的镜像 `fastboot boot` 回 `Booting OKAY`，**面板第一次亮起**（均匀白光 + 背光，见下方照片），USB 消失 10 分钟以上（被拒绝的镜像 ~20 秒就会回安卓）。`docs/BOOT-IMAGE-CHAIN.md` |
| 固件画菜单 / 在屏幕上出字 | ⛔ 未达成 | 屏幕只是均匀亮白，没有任何绘制；Mac 侧也没有任何 USB 设备出现——菜单和 USB 栈还没有起来 |
| payload → DarwinBoot → XNU 启动 | ⛔ 未达成 | 从未被执行到（固件都没走到菜单） |
| 持久部署到备用槽（双系统） | ⛔ 未达成 | 4 种镜像（full96 / in-stock / avb hash footer / stock-flipped）刷进备用槽再 `--set-active`，全部 20–30 秒回退安卓（a 槽） |
| iOS 侧驱动 / 用户态 | ⛔ 未开始 | UFS、显示（DPU/DSI）、亮度、触控/按键、GPU、Wi-Fi、BT、USB、DSP/audio、power 一个都还没有 |

**一句话**：固件、内核、prelink、payload、boot 镜像这条**离线链已经全部打通并有 385 条测试 + 17 项离线回读兜底**；
真机侧刚跨过 ABL 这一关——固件能被执行到点亮面板，但**离「屏幕上看见菜单」和「iOS 起来」还各有一大段**。

---

## 真机实测时间线（2026-12-24）

| 时刻 | 动作 | 结果 |
|---|---|---|
| 11:2x | `fastboot boot` 9cebde04（`text_offset=0xa7100000`） | `Booting FAILED … Invalid Parameter`（下载/校验阶段即拒） |
| 11:2x | `fastboot boot` 5b1d8530（`text_offset` 清零，冷重启后） | 同一句拒绝 |
| 11:3x | 刷入备用槽 a（`e231da98…`）并 `--set-active=a` | 45 秒后回 fastboot，`slot-unbootable:a` 仍 `yes` → 拒绝是镜像属性，与传输方式无关 |
| 11:5x | 判别实验 `probe-nosig.img`（去 v4 签名块） / `probe-imgsize.img`（只把 `image_size` 改成整字段） | nosig 被拒；**imgsize `Booting OKAY`，随后 10 分钟以上 USB 无设备，面板亮白** → 根因确认 |
| 12:0x | 重新打包 `boot-onyx.img`（`c926ff41…`）、`boot-probe.img`（`c598e93f…`） | 离线 17 项校验全过；`fastboot boot` 同样是白屏执行 |
| 12:3x–12:4x | 4 版持久镜像刷备用槽：`boot-onyx-full96.img`（`2e45b8c4…`）、`boot-onyx-in-stock.img`（`51b42384…`）、`boot-onyx-avb.img`（`8b4d1c4a…`，带 `avbtool add_hash_footer`）、`stock-flipped.img`（`0cc04eeb…`） | 全部写 OK，但 `--set-active` 重启后 **20–30 秒回退安卓** |

补充事实：安卓实机 `ro.boot.slot_suffix=_a` —— **安卓在 a 槽**。仓库早期文档 `docs/ACTIVE-PARTITIONS.md`
按 11 月的采集把 `_b` 记成了现役槽，这一点以 12-24 实测为准（快照文档保留原记录，可对照 `docs/bringup/dual-boot-*.json`）。

---

## 图片

`docs/images/onyx-white-screen-20261224.webp` —— 修好 `image_size` 之后面板第一次亮起的现场照片。

---

## 已经做出来的（按可信度分级）

**A. 离线可复算、每次自检重跑（`scripts/selfcheck.py`：15 pass / 0 fail / 0 skip / 2 info，需要 `.venv` 里的解码器）**

- iOS 16.5.1 OS profile、`board.toml`、`configs/onyx_ios16_defconfig`、`dts/onyx-bringup.dts`
- 8796 补丁序列（56 条 arch + 59 条 `patches/xnu` + 2 条 prelink）
- 设备事实 → `facts.json` → 板级 DTS → dtc 真编译
- ADT 字节级回读、payload/镜像几何、`image_size` 断言
- `docs/bringup/*.json`：每一步真机操作的原始记录（含 fastboot 输出、槽位状态、判定）

**B. 已编出、被真机跑过一次**

- Mu-Silicium onyxPkg 固件（DEBUG/RELEASE）
- `boot-onyx.img` / `boot-probe.img`（含 192 MiB 分块压缩 payload）
- 真机现象：`Booting OKAY` → 面板亮白 → USB 消失 >10 分钟；无菜单、无字、无 USB 设备

**C. 只到设计 / 源码级，未在真机验证**

- 显示 scout（补丁 0031–0033：从匿名窗口改读 8 个具名 SSPP 寄存器 + GDSC 解塌陷 + `SRC_SIZE` 解码）——只在 `docs/DISPLAY-FACTS.md` 做过常数对账
- `scripts/device-deploy.py` 的部署/回滚流程（只在备用槽执行过，`boot_b` 拒绝写入）

---

## 没做出来 / 卡在哪

1. **固件画不出东西**：面板被点亮但没有绘制，Mac 上也没有 USB 设备。说明固件还没走到「有可用的日志/显示通道」。
   现有显示 scout 的输出没有通道送出来（面板文字节流，或写 raw 分区再用安卓 `dd` 取回，后者是本项目目前唯一可靠的日志通道）。
2. **拿不到 scanout 缓冲地址**：没它就不能把菜单 framebuffer 指过去，显示器这步就停住了。
3. **payload / DarwinBoot / XNU 没跑到**：固件没出菜单，镜像里的 payload 原封未动。
4. **持久双系统没成**：刷入备用槽的 4 版镜像都被 ABL 在启动阶段回退安卓（20–30 秒）；`fastboot boot` 能跑但只在内存里，重启就没了。
   下一步要对照一个已知能在同机型备用槽持久启动的第三方镜像（iOS 26.6.2 hackios 那套的 b 槽镜像格式：HKUB ramdisk + avbtool hash footer）逐项比头字段。
5. **iOS 侧驱动一个都没有**：UFS（storage 是第一道硬门槛，没它就没有 userdata）、显示、触控、GPU（Adreno 8xx）、Wi-Fi/BT（WCN7750）、USB、DSP、power。
6. **`unixnu fetch` 走不通**：`xnu_version = 8796.122.5` 这个 tag 苹果没发（只有 8796.101.5 / .121.2 / .141.3），构建靠 `local.toml` 把 xnu 指到本地 8796.121.2 树。
7. **sm8735 SoC 层是本地草稿**：`soc/` 还没拆成可 pin 的仓库，`feeds.toml` 里是 `local = "soc"`。

---

## 下一步（按顺序）

1. **拿到固件的输出通道**（最高优先级）：scout 寄存器值写 raw 分区 → 安卓 `dd` 取回；或者面板可见的文字节流。没有它后面每一步都是盲飞。
2. **让固件在屏幕上出字/画菜单**：按读回的值定出 scanout 缓冲地址，把菜单 framebuffer 指过去。
3. **查清备用槽为什么起不来**：拿能在 b 槽持久启动的第三方镜像，逐个对比 boot 头字段、ramdisk 容器、AVB footer、`--set-active` 后的槽位标志。
4. **UFS 驱动**（iOS 16 的第一道硬门槛）与 8796 驱动适配。
5. `sm8735` SoC 仓落地 → `unixnu fetch` 可复现。
6. 最后才是 userdata 与第一张能启动 XNU 的 iOS 16 boot 镜像。

---

## 仓库结构

```
README.md               本文件
docs/                   设计与实测文档（约 50 篇，见下）
  BOOT-IMAGE-CHAIN.md   ★ 固件卷 / payload / boot.img 全链、ABL 根因、白屏现象
  DEVICE-FACTS.md       实机读回的所有硬件数字
  PORT-PLAN.md          UniXNU 八步在 onyx 上的逐项状态
  REBASE-8796.md        56 条补丁落到 8796 的实测
  BUILD-8796.md         内核构建 12 层障碍与 3 条源码补丁
  PRELINK-8796.md       20F75 kext 闭包 prelink 与十项审计
  IOS16-PROFILE.md      iOS 16.5.1 (20F75) OS profile 说明
  BOOT-WINDOW.md        DRAM 单窗口收敛与取舍
  DISPLAY-FACTS.md      显示管线常数
  SELFCHECK.md          离线自检做了什么、结果与不覆盖范围
  images/               现场照片
  bringup/              每次真机操作的原始 JSON 记录（梯子 / 双系统部署）
  DEVICE-REPO-README.md 设备仓库原始说明（英文/中文混合）
scripts/                40 个脚本：采集、剖面、prelink、审计、打包、设备梯子、部署回滚、自检
patches/                xnu 补丁、xnu-8796 替代版、uefi 27 条
profiles/os/ios-16.5.1-20F75/   新增的 iOS 16 OS profile
configs/  dts/  soc/  inputs/   设备配置、bring-up DTS、SoC 桩、实机读回输入
builds/                 内核/prelink 的 JSON 与 MANIFEST、sha256（二进制不入库）
tests/                  29 个测试文件（全仓 385 tests OK）
porting.toml            移植记录（18 区）
```

---

## 真机操作纪律（沿用并坚持）

- **只 `fastboot boot`**，不用 `fastboot flash` 碰安卓分区；每个镜像绑定自己的 sha256。
- `scripts/device-ladder.py` 拒绝 `text_offset` 非零的镜像；判定只从「设备在场序列 / USB 消失时长」推，**一个 `Booting OKAY` 永远不算通过**。
- 每次真机操作在 `docs/bringup/` 留一份原始 JSON。
- **不动安卓现役 a 槽**；备用槽试验前后记录槽位状态，出错 `--set-active=a` 回安卓。

---

## 相关仓库

- [onyx-ios26-port](https://github.com/CPAht/onyx-ios26-port) —— 同机型另一条线：iOS 26.6.2（hackios / XNU 12377）RAM-only bring-up
- [redmi-note7-ios-port](https://github.com/CPAht/redmi-note7-ios-port) —— 红米 Note 7（lavender）iOS 16 移植工程记录