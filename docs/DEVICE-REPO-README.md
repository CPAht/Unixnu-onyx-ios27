# UniXNU-onyx-ios16

在 UniXNU 框架下为 **Redmi Turbo 4 Pro（onyx / SM8735）** 建的设备仓库，目标 OS 是 **iOS 16.5.1（20F75，Darwin 22 / XNU 8796）**。

基线来自社区仓库 `Firef1yfly/UniXNU-onyx`（BSD-2-Clause-Patent，见 `NOTICE`）——它已经把 onyx 的 Mu-Silicium 固件推到了"DXE 派发、应用被启动、菜单在跑但屏幕不可见"的位置。本仓库在这套工作之上**只做一件结构性的事**：把目标 OS 换成 iOS 16，并把该 profile 能从你本机 IPSW 实测出来的输入全部填成真值。

> 现状一句话：**没有任何镜像在这块板子上引导进过菜单或系统**。本仓库不宣称任何 boot，只把 iOS 16 这条路需要的输入、缺口和下一步写清楚。

## 为什么 iOS 16 不是改一个字段

上游 `profiles/os/` 只有 iPadOS 17.7.11 / 26.5.2 / 27.0.1 与 macOS 27.3，全部是 XNU 10063 / 12377。iOS 16 是 **XNU 8796**，意味着：

- arch 层 **56 条** XNU 补丁、`patches/xnu/` **59 个**补丁、OS 层 2 条 prelink 补丁都要 rebase 到 8796；
- kext ABI（`IOHIDFamily-*` 等）要按 16.5.1 的 kernelcache 重取；
- prelink（slide、`early_security_init`、roots）要重跑。

详见 [`docs/IOS16-PROFILE.md`](docs/IOS16-PROFILE.md)。

## 本仓库做了什么

| 文件 | 内容 |
|---|---|
| `board.toml` | format 2；`os_profile = "ios-16.5.1-20F75"`、`defconfig = onyx_ios16_defconfig`、`chip_id = 32789` |
| `configs/onyx_ios16_defconfig` | 与 `onyx_defconfig` 一致（差异在 profile，不在这一层） |
| `profiles/os/ios-16.5.1-20F75/` | **新增 OS profile**：XNU 8796 骨架，IPSW 实测真值已填，11 个 `REQUIRED_` 明确留空 |
| `scripts/install-os-profile.py` | 把 profile 装进 UniXNU checkout（UniXNU 只从自己的 `profiles/` 读） |
| `scripts/read-ipsw-inputs.py` | 从 16.5.1 IPSW 读出 device class / chip id / kernelcache / trust cache 的真实 sha256 |
| `scripts/im4p.py` | 解 IPSW 里的 IM4P 容器与 LZFSE 载荷（macOS `libcompression` 或 `lzfse` 模块） |
| `scripts/read-xnu-facts.py` | 从 kernelcache 读出内核 banner（`xnu-8796.122.5`）与 753 个 prelinked kext 的 ABI 版本 |
| `scripts/collect-device-facts.sh` | 手机上只读采集（adb）：身份、DRAM、mdss/dsi、UFS、i2c、分区表 |
| `scripts/dt2dts.py` | 把拉回的 `/proc/device-tree` 还原成 DTS（手机上没有 dtc） |
| `scripts/read-device-facts.py` | 解成 `facts.json`，按父节点 `#address-cells`/`#size-cells` 解析 reg |
| `scripts/try-series.sh` | 把补丁序列按上游方式（严格 `git apply`、顺序）落到一棵真内核树上，逐条记录成败 |
| `scripts/series-report.py` | 单条补丁对干净树的分类：clean / fuzz / partial / missing |
| `scripts/selfcheck.py` | 离线模拟检验：把仓库 pin 的每个数字重算一遍，输出 `docs/SELFCHECK.md` 对应的机器可读报告 |
| `scripts/inspect-stock-images.py` | 从出厂包读出 boot 头、内核载荷类型、dtbo 布局（`text_offset` 相关） |
| `scripts/emit-prelink-onyx.py` | 把 20F75 的 kext 闭包 prelink 进自编内核，产出候选镜像与可复算报告 |
| `scripts/audit-prelink-onyx.py` | 重建候选镜像的十项结构主张（不信任报告，全从字节重算） |
| `scripts/read-display-facts.py` | 从拉回的 device tree 里读出显示管线的常数（MDP/pipe/GDSC/DSI）写成 `docs/inputs/display-facts.json` |
| `scripts/find-early-security-init.py` | 从 kernelcache 的 stub 岛与调用图反推某个组件（默认 AMFI）的策略注册例程入口 |
| `scripts/adt_handoff.py` | 在主机上生成 payload 的 ADT（`unixnu.devicetree.generate` 同一份 DTS/board.toml），再把 `/chosen` 每个值从字节里搜回来校验 |
| `docs/STOCK-IMAGE-FACTS.md` | 上两个脚本的实测结果 |
| `docs/DEVICE-FACTS.md` | 实机读回的每个数字，以及它推翻的三条旧结论 |
| `docs/REBASE-8796.md` | 56 条补丁落到 8796 上的两轮实测：先 44 严格 / 11 要动手，再逐条修到 56 / 56 |
| `docs/DISPLAY-FACTS.md` | 显示管线的每个常数：哪条 device-tree 属性给的、哪张上游寄存器表钉的、以及哪三件事仍然没被读回来 |
| `docs/BOOT-WINDOW.md` | 22 段实测 DRAM 为什么只能写一段进 DTS：ADT 的单段约束、选中的 8 GiB 窗口与两个备选、DarwinBoot 窗口怎么定 |
| `docs/PRELINK-8796.md` | prelink：20F75 的 30 个 kext 组件 + 自编 8796 内核 → `builds/xnu-prelink/onyx-candidate-02.macho`，九项结构审计的实测数字，以及仍未被证明的那几件事（含一次「交付内核与 prelink 消费内核错位」的纠正） |
| `docs/BUILD-8796.md` | 构建：从「CLT 缺 `migcom`/`iig`、一行都编不了」到 `make all` 返回 0，12 层工具链障碍 + 3 条源码补丁，以及这个产物到开机还差什么 |
| `builds/RELEASE_ARM64_BCM2837/` | 真编出来的内核：`mach.release.bcm2837`（9,035,328 B）+ `MANIFEST.txt`（段基址、sha256、边界）+ `SHA256SUMS` |
| `patches/xnu-8796/` | 10 条上游 arch 补丁在 8796 上的替代版本（同名替换），附每条的修改理由 |
| `docs/PORT-PLAN.md` | 八步移植计划在 onyx 上的当前状态与下一步 |
| `docs/SELFCHECK.md` | 离线检验做了什么、最近一次结果、它故意不覆盖什么 |
| `inputs/`、`docs/inputs/` | 上述脚本的机器可读输出，可复算 |

基线原有的 `patches/uefi/`（27 条 Mu-Silicium 补丁）、`package/`、`scripts/`、`dts/`、`soc/`、`tests/` **原样保留**，没有改动。

## 快速开始

```sh
# 0) 依赖：一个 UniXNU checkout（本仓库 [package] unixnu = ../UniXNU）
git clone --depth 1 https://github.com/UniXNU/UniXNU.git ../UniXNU

# 1) 安装 iOS 16 profile（会打印还缺哪些 REQUIRED_）
python3 scripts/install-os-profile.py

# 2) 复算本次填入的真值
python3 scripts/read-ipsw-inputs.py \
  ~/Downloads/iPhone10,3,iPhone10,6_16.5.1_20F75_Restore.ipsw --device-class d22ap
python3 scripts/inspect-stock-images.py \
  ~/Downloads/onyx_images_OS4.0.4.0.XOLCNXM_17.0/images --json docs/inputs/stock-images.json

# 3) 离线模拟检验（15 pass / 0 fail / 2 info）
python3 scripts/selfcheck.py

# 4) 解析
cd ../UniXNU
./unixnu defconfig onyx_ios16_defconfig -D ../UniXNU-onyx-ios16
./unixnu status -D ../UniXNU-onyx-ios16
```

插上手机之后（Android 正常开机、开启 USB 调试）：

```sh
scripts/collect-device-facts.sh inputs/device-facts/
```

它把 MDSS 的 `reg`、`memory@*` 的 `reg`、`by-name` 分区表、i2c 设备名、面板与输入设备一次性拉下来，写进 `inputs/device-facts/<时间戳>/`，脚本里每条命令都标了是读还是可能触发 root。

## 纪律（沿用基线，不放松）

- **只 `fastboot boot`，绝不 `fastboot flash`**；每个镜像绑定自己的 sha256。
- 任何打包出的镜像，`text_offset` 必须为 0（onyx ABL 会把它加到跳转地址上）。
- 一个 `Booting OKAY` 不算通过；判定只看设备在场序列（`scripts/device-ladder.py`）。
- 屏幕状态不能单独作为证据：面板是 DSI command mode 自刷新。
- 固件不可复现构建，任何结论都要绑具体 FD 的 sha256。

## 许可

BSD-2-Clause-Patent，与 UniXNU / Mu-Silicium 一致。第三方来源（厂商固件、Apple 源码、EDK II、Mu-Silicium）各自版权见 `NOTICE`。
