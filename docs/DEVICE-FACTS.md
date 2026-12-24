# onyx 设备事实（实机读取，2026-12-23）

这份文件里的每个数字都来自**这台手机**的运行时，不是固件包里推的、也不是从别人仓库抄的。

| 项 | 值 |
|---|---|
| 采集时间 | 2026-12-23T23:18:55Z（UTC） |
| 系统 | Android 15，`onyx:15/OS4.0.3.1.XOLCN:user` |
| 内核 | `6.6.118-android15-8-g0908354dac1b-ab16143355-4k` |
| 权限 | root（KernelSU，`u:r:ksu:s0`） |
| 方式 | 只读：`getprop`/`uname`/`/proc/*`/`/sys/*`/`dmesg`，没写任何分区 |
| 原始数据 | `inputs/device-facts/20261223T231855Z/` |
| 复算 | `scripts/read-device-facts.py inputs/device-facts/<ts>` |

三个脚本配合：`collect-device-facts.sh`（手机上抓）→ `dt2dts.py`（把 27696 个节点的
`/proc/device-tree` 还原成 DTS）→ `read-device-facts.py`（解出结构化 `facts.json`）。
`scripts/selfcheck.py` 的 `device-facts` 一项会用 `facts.json` 反过来校验板级 DTS 并
用 dtc 真编译一遍。

## 身份

根节点声明的是 `"Qualcomm Technologies, Inc. Onyx based on SM8735"`，`compatible` 与出厂
DTB 一致（`qcom,tuna-mtp` / `qcom,tuna` / `qcom,tunap-mtp` / `qcom,tunap` / `qcom,mtp`）。

```
qcom,msm-id   = <681 0x10000>, <655 0x10000>     # 0x2A9 / 0x28F，两套基座都在，由固件选
qcom,board-id = <8 0>                             # 0x8，与出厂 overlay 相同
hwid.hwid_value = 589824 = 0x90000                # 小米硬件版本，7 号工程
```

`sm8735.dtsi` 里按 681 写的那套假设成立；655 是同一份 DT 里的第二套基座，仍然
**没有证据**说明固件实际从哪一套启动，这一条不能因为读到了就当已解决。

## DRAM：一条节点、21 个不连续窗口

`/proc/device-tree/memory` 只有**一个** `memory` 节点，但 `reg` 里有 22 条（其中一条
`0xD8600000` 长度为 0，无意义，已剔除）。合计 **15.235 GiB**，16 GB 机型，差额是
bootloader 已经扣掉的 carveout——也就是说这是**固件自己的、扣完 carveout 后的视图**，
正是 Darwin 要拿来建 phys map 的那一份。

关键不是总容量，是形状：

- 起始是 `0x81300000`，**不是** `0x80000000`。前 19.25 MiB 不在 OS 手里。基线 DTS 里
  的 `memory@0 { reg = <0 0 0 0>; }` 占位已被真值替换。
- 最高的窗在 4 GiB 以上：`0x8_80000000 + 0x2F6FD000`、`0xA_00000000 + 0x2_00000000`
  （8 GiB）、`0x8_C0000000 + 0x1_40000000`（5 GiB）。任何"假设 32 位地址"的早期
  内存处理会直接丢掉绝大部分 RAM。
- `0xE3720000 + 0x17CE0000`（380.9 MiB）夹在 4 GiB 以下，和上面几个大块不连续，
  xnu 的 `PEState`/`bank` 结构必须按多窗口枚举，不能合并。

**这 21 段没有全写进 DTS**：上游 ADT 生成器只接受一段连续 DRAM（`ADT handoff requires one
contiguous DRAM range`），arm boot args 也只有一对 dram-base/dram-size。所以板级 DTS 只声明实测里
最大的那一段 `0xA_00000000 + 0x2_00000000`（8 GiB，1 GiB 对齐），其余 20 段留在本文与
`inputs/device-facts/*/facts.json` 里，作为日后平台专家注册 carveout 的原始记录。取舍理由、两个备选
窗口和六条负向测试在 `docs/BOOT-WINDOW.md`。

## 显示：基线的 DSI 地址是错的，错的正是 MDP 的地址

实机 `iomem` 与 DT 一致，MDP / DSI / PHY 是分开的三组寄存器：

| 块 | 基址 | 大小 | reg-names |
|---|---|---|---|
| MDP | `0xAE00000` | `0x93800` | `mdp_phys` |
| VBIF | `0xAEB0000` | `0x2008` | `vbif_phys` |
| RegDMA | `0xAF80000` | `0x7000` | `regdma_phys` |
| SW fuse | `0xAF50000` | `0x140` | `swfuse_phys` |
| **DSI0** | **`0xAE94000`** | `0x1000` | `dsi_ctrl` |
| DSI0 intf | `0xAE36000` | `0x300` | `mdp_intf_base` |
| DISP_CC | `0xAF0F000` | `0x4` | `disp_cc_base` |
| **DSI0 PHY** | **`0xAE95000`** | `0xA00` | `dsi_phy` |
| PHY PLL | `0xAE95500` | `0x400` | `pll_base` |
| DYN refresh | `0xAE94200` | `0xA0` | `dyn_refresh_base` |

基线把显示控制器钉在 `0x0AE00000`。那是 **MDP**，不是 DSI——访问它得到的不是 DSI
寄存器，这解释了之前那次 SError。DSI1 是 `0xAE96000` / PHY1 `0xAE97000`，
`qcom,dsi-display-secondary` 是 `disabled`，单屏配置。

## 面板：video mode，不是 command mode

`cmdline` 里 `msm_drm.dsi_display0=qcom,mdss_dsi_o10u_42_02_0a_dsc_vid`，所以两块
o10u 面板里实际点起来的是 42_02_0a（36_02_0b 是另一块，未用）。它的属性：

```
panel-type        dsi_video_mode          ← 基线文档写的是 command mode 自刷新，错
traffic-mode      burst_mode
分辨率            1280 x 2772
物理尺寸          72.7 x 157.5 mm        （节点值 727 / 1575，单位 0.1 mm）
帧率              120 Hz，dfps 120/90/60/30
像素时钟          1,110,990,000 Hz
porch             hfp 42 / hbp 32 / hpw 16，vfp 56 / vbp 18 / vpw 2
DSC               10 bit/component、8 bit/pixel、slice 640x12、2 slice/pkt、v1.2
HDR               启用（peak 0x1E84800，blackness 0xC9E）
cell id           AHC551P0DAAE4
```

这条要改的不只是文档：**video mode 意味着 MDP 持续扫描输出，没有"自刷新省电"路径**，
帧缓冲带宽是常量。好处是不依赖 TE 中断就能出图；代价是不能像 command mode 那样在
静态画面时停掉 DSI。iOS 侧 `IOMobileGraphicsFamily` 走的是 continuous scanout，和
video mode 是对得上的——但这句话只是方向一致，不等于这条 DSI 已经能起来。

## 存储：UFS 4.1，而且 darwin 分区已经在了

```
ufshc      1d84000.ufshc            (drivers: ufshcd-qcom)
ufs phy    qcom,ufs-phy-qmp-v4-niobe @ 0x1D80000 +0x2000
ice        0x1D88000-0x1D9FFFF
mcq        0x1DA0000
规格版本    0x0410  → UFS 4.1
厂商       0x01AD（Samsung），LUN 6 个，queue depth 64
slot       _a
```

`/dev/block/by-name` 里已经有 `darwin`、`darwin_var`、`darwin_nvram` 三个分区
（`sda35`/`sda36`/`sda37`），其中 `darwin` 是 16 GiB，`darwin_var` 落在剩余空间上。
这不是出厂布局，是之前那次 HakiOS/UniXNU 尝试留下的痕迹——**分区表已经被改过**，
所以"原厂分区表"这个前提在本机不成立，任何回滚计划都要先承认这一点。

UFS 4.1 + MCQ 对 iOS 16 是个硬门槛：xnu 里没有 UFS 4.x 的 host driver，也没有
Apple 的 ANS 栈可复用，这条要么自己写 host 驱动，要么先用 RAM disk 走通内核启动，
把存储放到最后。**本轮没有启动过任何镜像，这里说的"走通"一步都还没发生。**

## 触摸与周边

| 器件 | 位置 | 状态 |
|---|---|---|
| 触摸 | **Novatek `novatek,NVT-ts-spi`**，QUP SE `0xA90000` 作 SPI，`status = "ok"` | 在用 |
| ST FTS | `st,fts` @ `0xA90000` 作 i2c，`status = "disable"` | 未用 |
| 音频功放 | `aw882xx` @ i2c 15-0034 / 15-0035 | — |
| 电量计 | `bq27z561` @ 11-0055 | — |
| 充电 | `sc8581` @ 11-006f | — |
| NFC | `sn-nci` @ 0-0028 | — |
| PMIC | `i2c-pmic` @ 16-0068 / 16-0069，`pmk8550` 在 SPMI 上 | — |
| WiFi/BT | **WCN7750**（`wcn7750` 驱动在跑，PCIe 挂载；`pcie_sm_regs=0x1D07000`） | — |
| GPU | **Adreno 825**（`/sys/class/kgsl/kgsl-3d0/gpu_model`） | 无开源驱动 |

触摸走 SPI 而不是 i2c 这件事很实用：写 iOS 侧触摸驱动时，得对着 Novatek 的 SPI 协议
做，而不是 i2c 那套。

## 还没被回答的

- **固件基线选 655 还是 681**，以及 CPU0 的真实 MPIDR——DT 里两套都在，运行时看不出来。
- **KASLR slide / prelink 布局**：那是 iOS 侧的事，Android 这边读不到。
- **UFS LUN 与 GPT 的完整对应**：`by-name` 有了，但 iOS 分区要落在哪个 LUN 上还没定。
- **PCIe/WCN7750 的枚举参数**：只拿到 `pcie_sm_regs` 一个提示，不是完整描述。

## 怎么复算

```sh
# 手机上（只读）
scripts/collect-device-facts.sh
# 主机上
scripts/dt2dts.py inputs/device-facts/<ts>/device-tree -o inputs/device-facts/<ts>/live-tree.dts
scripts/read-device-facts.py inputs/device-facts/<ts>
python3 scripts/selfcheck.py            # 其中 device-facts 一项会重新比对并 dtc 编译
```
