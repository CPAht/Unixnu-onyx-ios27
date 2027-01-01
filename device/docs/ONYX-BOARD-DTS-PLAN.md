# onyx board.dts / soc.dtsi 建模分步方案（ios-hyper device package 模型）

日期: 2027-01-01。模型参照 `melvincarroz/ios-hyper`：设备数据严格分为
`NAME/board.dts`（`loader { }` 节，每板一份）与 `soc.dtsi`（`platform { }` 等
SoC 级节，同 SoC 共享）；构建期 `tools/boards.py gen` 生成 `platforms.h`，
loader 按固件报告的 framebuffer 地址识别板子，内核按 darwin-board 表查自己
的行。SoC = SM8735（Qualcomm 内部名 **Tuna**；vendor FDT compatible 实测为
`qcom,tuna-gcc` / `qcom,tuna-dispcc` / `qcom,tuna-modem-pas`，即树名就是 tuna）。

## ① 从 live FDT 提取 soc_* 值的命令

```sh
# 1) 取 live FDT（onyx 已验证可用；或者从 vendor_boot.img + dtbo.img 重建，见 ③）
adb shell su -c 'cat /sys/firmware/fdt' > evidence/fdt.dtb

# 2) 反编译并定位节点（本地 /usr/local/bin/dtc 已验证）
dtc -O dts -o /tmp/fdt-onyx.dts evidence/fdt.dtb
grep -nE "ipa@|ipcc@|rsc@|cmd_db|smem_region|mpss_region|remoteproc-mss|clock-controller@" /tmp/fdt-onyx.dts
```

ios-hyper 的 `boards.py` 没有 `soc.args` 这个机制；对应的语义键写进
soc.dtsi 的 `[ipc]` / `[rpmh]` / `[platform]` 节（`ipc: ipcc/smem`、
`rpmh: cmd-db/rsc/tcs-offset`、`platform: io-base/gic-*/ufs/mpidr`）。
内存 carveout（mpss_mem/smem_mem）不进 schema，由 loader/DTB 的
reserved-memory 承担。

## ② metroid 地址表 vs onyx live FDT 实测（2027-01-01 实测于 evidence/fdt.dtb）

| metroid soc.args | metroid 值 | onyx FDT 节点 | onyx 实测 reg | 判定 |
|---|---|---|---|---|
| soc_ipa_base | 0x3e40000 | `ipa_hw: qcom,ipa@3e00000`（父节点 /soc） | `<0x3e00000 0x84000 0x3e04000 0xfc000>`（reg-names=ipa-base，两段：IPA 本体 + GSI） | **不同**（onyx IPA 在 0x3e00000） |
| soc_gsi_base | 0x3e04000 | 同上 IPA 节点第二 reg 段 | `0x3e04000`（长度 0xfc000） | **一致**（GSI 区间就挂在 IPA 节点里） |
| soc_ipcc | 0x406000 | `ipcc_mproc: qcom,ipcc@406000`（compatible qcom,ipcc） | `<0x406000 0x1000>` | **一致** |
| soc_rsc | 0x17a20000 | `apps_rsc: rsc@17a00000`（compatible qcom,rpmh-rsc，三段 reg） | `<0x17a00000 0x10000 0x17a10000 0x10000 0x17a20000 0x10000>` | **一致**（第三段 = 0x17a20000，即 metroid 的 rsc 值；tcs-offset 需另从 vendor 内核 rpmh 驱动核对，popsicle 用 0xd00 不可直接照搬） |
| soc_cmd_db | 0x81c60000 | `aop_cmd_db_mem: aop_cmd_db_region@81c60000`（qcom,cmd-db） | `<0x00 0x81c60000 0x00 0x20000>` | **一致** |
| soc_mpss_mem | 0x88100000 | `mpss_mem: mpss_region@88100000` | `<0x00 0x88100000 0x00 0xcd00000>`（≈205 MB） | 基址一致；**大小不同 → 用 onyx 的 0xcd00000** |
| soc_smem | 0x81d00000 | `smem_mem: smem_region@81d00000` | 基址一致（size 从节点取 onyx 值） | **一致** |
| soc_pas_mpss | metroid 缺失 | `modem_pas: remoteproc-mss@04080000`（compatible **qcom,tuna-modem-pas**） | `<0x4080000 0x10000>` | **metroid 缺、onyx 有** → 按 onyx 写 |

结论：metroid 表 7 项里 5 项可直接采用（IPA 基址与 carveout 大小必须按 onyx
改），soc_pas_mpss 从 onyx 自己的 FDT 补。

## ③ board.dts `loader { }` 的 fb-base

- onyx 显示侦察已钉的 fb 基址 **0xFC800000**（FrameBufferSerialPortLib /
  0056-0059 根因链全程使用，DarwinBoot GOP handoff 同一地址）→ 直接填
  `fb-base = <0xFC800000>` 是安全起点。
- 但 ios-hyper 的识别机制是「loader 按固件报告的 fb 地址匹配 platforms[]，
  多板同基址时必须有不同 fb-width」。onyx 单板场景一次命中即可，仍建议首次
  loader 启动日志里的 `display W x H at ADDRESS` 行交叉确认一次（确认 W/H
  与 1220x2712 面板一致、ADDRESS=0xFC800000），之后把实测的
  `fb_base/fb_width` 一起写进 `loader { }`（BOARD_SCHEMA 支持键：
  fb_base/fb_width/log_other_cpu/uefi_charger/no_watchdog/dsu_darwin）。

## ④ soc.dtsi `clocks { }` 的 dispcc 值（boards.py check 不阻塞的占位策略）

boards.py 的 `SOC_SCHEMA['clocks']` 里只有 `gcc` 是必需键；
`gcc-disp-ahb-cbcr / dispcc / dispcc-mdss-gdscr / dispcc-mdss-ahb-cbcr` 都是
可选键，四键齐备是 `backlight type "dcs"` 与 `display-scan` feature 的前提，
缺省时 `boards.py check` 不报错。

onyx 实测值（vendor FDT，2027-01-01）：

| 键 | 值 | 依据 |
|---|---|---|
| `gcc` | `<0x100000>` | `gcc: clock-controller@100000`（compatible qcom,tuna-gcc, syscon；reg `<0x100000 0x1f4200>`） |
| `dispcc` | `<0xaf00000>` | `dispcc: clock-controller@af00000`（qcom,tuna-dispcc；reg `<0xaf00000 0x20000>`） |
| `dispcc-mdss-gdscr` | `<0x9000>` | `disp_cc_mdss_core_gdsc: qcom,gdsc@af09000`（reg `<0xaf09000 0x04>`）→ 偏移 = af09000−af00000 = 0x9000（与 popsicle 的 0x9000 巧合相同，但这是 onyx FDT 自己的证据） |
| `dispcc-mdss-ahb-cbcr` | **暂缺** | vendor FDT 无此节点（`dispcc_crm: syscon@af27800` 是另一个 CRM syscon，不是 ahb-cbcr）。必须等 onyx vendor 内核源码 `dispcc-sm8735.c`/tuna dispcc（popsicle 参照其 `dispcc-kaanapali.c` 用 0x80c4） |
| `gcc-disp-ahb-cbcr` | 暂缺 | 同上，GCC_DISP_AHB_CLK 偏移待 GCC 源码 |

占位策略（让 `boards.py check` 不阻塞）：

1. `clocks { }` 先只写 `gcc` + `dispcc` + `dispcc-mdss-gdscr = <0x9000>`
   （三项全部有 FDT 实测依据，`boards.py new` 生成的骨架即可通过 check）；
2. `dispcc-mdss-ahb-cbcr` / `gcc-disp-ahb-cbcr` **留注释**（popsicle soc.dtsi
   的先例就是注释占位），不猜值；
3. 拿到 dispcc/GCC 源码后补两键，才启用 `backlight "dcs"` / `display-scan`。

## ⑤ 落地流程

```sh
# 从 onyx live FDT 生成初始设备包骨架（boards.py new 自动从 DTS 找地址，
# 未识别的节按 popsicle 先例留注释占位）
adb shell su -c 'cat /sys/firmware/fdt' > /tmp/phone.dts   # 或已反编译的 fdt
tools/boards.py new onyx --soc sm8735 --dts /tmp/fdt-onyx.dts
tools/boards.py check
```

对照表（soc 级）用 ② 的实测值填 `ipc { } / rpmh { } / platform { }`；
platform 节的 gic/mpidr/psci（smc）/io-base（onyx 低 1 GiB MMIO 窗口起点，
从 FDT soc 节与 GetMemoryMap 交叉）按同法逐项从 FDT 取，不要从 popsicle 照抄。
