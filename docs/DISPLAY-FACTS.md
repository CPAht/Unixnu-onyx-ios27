# 显示管线的实测常数：这次不猜

固件里那段侦察驱动（`patches/uefi/0030..0033`）要先知道三件事才能读一个寄存器：MDP/DPU 在哪、
DPU 到底例化了哪几个 source pipe、DISP_CC 里哪两个寄存器是显示 GDSC。这三件事都在手机自己的
device tree 里，而前两版把它们从别的 SM8 平台上抄过来了。这份文档记的是"设备说的"和"上游寄存器表说的"，
以及两者都还没覆盖的那一小块。

数据来源：`scripts/collect-device-facts.sh` 从真机只读拉回的 `/proc/device-tree`（2026-12-23，
Android 15 / `onyx:15/OS4.0.3.1.XOLCN`），由 `scripts/read-display-facts.py` 转成
`docs/inputs/display-facts.json`。每个数字都能用这条命令重算。

## 一、设备自己的数字

| 项目 | 值 | 来源属性 |
| --- | --- | --- |
| MDP / SDE 基址 | `0x0AE00000`，`0x93800` 字节 | `qcom,mdss_mdp@ae00000/reg` → `mdp_phys` |
| SDE 核心偏移 | `+0x1000` | `qcom,sde-off` |
| source pipe | **7 个**：`0x5000 0x7000 0x25000 0x27000 0x29000 0x2B000 0x2D000` | `qcom,sde-sspp-off` |
| pipe 类型 | `vig vig dma dma dma dma dma` | `qcom,sde-sspp-type` |
| pipe 寄存器块 | `0x344` 字节 | `qcom,sde-sspp-src-size` |
| CTL | `0x16000 0x17000 0x18000 0x19000` | `qcom,sde-ctl-off` |
| mixer | `0x45000 0x46000 0x47000 0x48000`（+4 个 `0xF0F` 掩码项） | `qcom,sde-mixer-off` |
| INTF | `0x35000 0x36000 0x37000 0x38000` | `qcom,sde-intf-off` |
| DSPP / top | `0x55000 0x57000 0x59000` / `0x1300` | `qcom,sde-dspp-off`, `qcom,sde-dspp-top-off` |
| WB / DSC / VBIF | `0x65000 0x66000` / `0x81000 0x81000 0x82000` / `0x0` | `qcom,sde-wb-off`, `qcom,sde-dsc-off`, `qcom,sde-vbif-off` |
| DSI0 / PHY / PLL | `0x0AE94000` / `0x0AE95000` / `0x0AE95500` | `mdss_dsi_ctrl0@ae94000`, `mdss_dsi_phy0@ae95500` |
| MDP INTF（DSI0 视角） | `0x0AE36000`，`0x300` 字节 | `mdss_dsi_ctrl0@ae94000/reg` → `mdp_intf_base` |
| 显示 GDSC（core） | `0x0AF09000`，`disp_cc_mdss_core_gdsc`，`qcom,retain-regs` 在 | `qcom,gdsc@af09000` |
| 显示 GDSC（core_int2） | `0x0AF0B000`，`disp_cc_mdss_core_int2_gdsc` | `qcom,gdsc@af0b000` |
| 面板 | `o10u_42_02_0a_dsc_vid`，1280×2772，120 Hz，DSC 10bpc/8bpp，video mode | `qcom,mdss_dsi_panel_o10u_42_02_0a_dsc_vid` |

**0030 错在哪**（保留记录，因为它是本仓库唯一一条"抄来的地址"）：

- 它写 `MDSS = 0x0AE00000 + 0x134000`。基址对，但 `0x0AE00000` 是 **MDP**，`0x134000` 是别的平台的
  wrapper 跨度；这台设备 MDP 只有 `0x93800`，再往外是 DSI/PHY/INTF，不属于同一个块。
- 它写"6 个 pipe，0x400 步长，从 core+0x5000 起"。设备是 **7 个 pipe、非均匀步长**。
- 它读每个 pipe 的 `0x80..0x94`。那是从别的平台搬来的窗口，不是取图地址所在的位置。

0031 把 pipe 几何换成了设备自己的七个偏移，并把 MDSS 映射收成 `0x100000`、另开 `DISP_CC` 区，
GDSC 地址按 `gdsc@af09000/af0b000` 取；0033 换掉了寄存器窗口。**基址、pipe、GDSC 三件事现在是设备的，不是猜的。**

## 二、source pipe 的寄存器表（上游引脚）

DPU 寄存器偏移不在 device tree 里，任何设备文件都不会写它。所以这张表钉在
`scripts/selfcheck.py` 的 `display-scout` 一项里，出处是 Linux 主线
`drivers/gpu/drm/msm/disp/dpu1/dpu_hw_sspp.c`：

| 寄存器 | 偏移 | 含义 |
| --- | --- | --- |
| `SSPP_SRC_SIZE` | `0x00` | 宽 `[15:0]`、高 `[31:16]` |
| `SSPP_SRC_XY` | `0x08` | 取图起点 |
| `SSPP_OUT_SIZE` | `0x0C` | 输出尺寸 |
| `SSPP_SRC0_ADDR` | `0x14` | **plane 0 的物理取图地址** |
| `SSPP_SRC1_ADDR` | `0x18` | plane 1（本面板不需要） |
| `SSPP_SRC2_ADDR` | `0x1C` | plane 2 |
| `SSPP_SRC_YSTRIDE0` | `0x24` | plane 0 行跨距 |
| `SSPP_SRC_FORMAT` | `0x30` | 像素格式 |

0033 每 pipe 打这 8 个寄存器（7×8=56 行）加一行尺寸解码，共 63 行；v3 是 112 行匿名数。

**为什么能说"打错也能看出来"**：`SRC_SIZE` 会按宽×高解码并打 `IMPLAUSIBLE`（宽高不在 1..8192 时），
`SRC0_ADDR` 只在落在 DRAM 区间（`>= 0x80000000` 且非 `0xFFFFFFFF`）时才标 `<- DRAM`。
基址或偏移错了，读到的是 `0` 或 `0xFFFFFFFF`，日志会明说，而不是给四个安静的零。

## 三、2026-12-31 实测补记（已从硬件读回）

下面三条是 2026-12-23 写作时的「尚未覆盖」；2026-12-31 的 0041/0042 真机尝试已经把读数
带出来了，原文保留作历史，结论以本节的读数为准（详见 [STAGE1-DISPLAY-SCOUT.md](STAGE1-DISPLAY-SCOUT.md)）：

1. **这些值已经从硬件上读回来了**。scout 通过 ramoops 尾部的回读通道（kprobe 线性映射读）
   把 14 行 dump 送到 Android 侧：`core GDSCR 0x0AF09000 = 0xF822F800 (POWER_ON=1)`、
   `int2 GDSCR 0x0AF0B000 = 0x0022F801 (POWER_ON=0)`、`MDSS HW_REV = 0xC0030000`、
   `pipe0 VIG SRC_SIZE=0x0AD40500 (1280x2772) SRC0_ADDR=0xFC800000 <- DRAM`，
   pipe1 VIG 与 pipe2..6 DMA 全 0。**唯一活跃扫描管道是 pipe0，framebuffer 物理地址
   `0xFC800000`（`Display_Reserved` 起始），1280×2772**。
2. SM8735 pipe 块 `0x344` 的头 `0x34` 沿用经典布局的假设**通过检验**：`SRC_SIZE` 解出的
   1280×2772 与面板 DT 一致，`SRC0_ADDR` 落在 `Display_Reserved` 里。
3. `0x0AE00000` 读到的 `0xC0030000` 仍只作「基址读得通」的旁证，不当版本号用。

补丁编号的沿革：本仓库 2026-12-31 起改用 `Firef1yfly/UniXNU-onyx` 线的 0033（v4，只打
`SRC_SIZE`/`SRC0_ADDR` 两寄存器）；原先的 `0033-onyx-sspp-source-registers`（8 寄存器版）
已从序列中移除，上文提到它的段落（第二节表、SELFCHECK、PORT-PLAN、PRELINK-8796）均为历史记录。

## 四、复算

```sh
# 1) 从拉回的 device-tree 重新生成机器可读事实
.venv/bin/python scripts/read-display-facts.py            # -> docs/inputs/display-facts.json

# 2) 让检查器把补丁常数和环境对一遍
.venv/bin/python scripts/selfcheck.py                     # display-scout 一项

# 3) 补丁链本身（0033 必须干净接在 0032 后面）
.venv/bin/python -m unittest tests.test_uefi_patch_series
```

`display-scout` 一条会验四组常数：七个 pipe 偏移 vs `docs/inputs/display-facts.json`、`ONYX_MDSS_BASE`
与 MDSS 映射 vs MDP 的 `reg`、两个 GDSCR 解析后的绝对地址 vs 两个 `gdsc@` 节点的 `reg`、8 个寄存器偏移 vs
上表。负向测试两条（都实测过）：把 `SRC0_ADDR` 改成 `0x80` → `FAIL display-scout: ONYX_SSPP_SRC0_ADDR = 0x80,
dpu_hw_sspp.c says 0x14`；把 facts 文件的 pipe 列表改成四个 → `FAIL ... pipe offsets [...] != device tree [...]`。

## 五、下一步

读数已拿到（见第三节）。下一步是 Step B：DPU v10 的 `EFI_GRAPHICS_OUTPUT_PROTOCOL` DXE，
framebuffer 指向 `0xFC800000`、模式 1280×2772；还需要补读 `SSPP_SRC_FORMAT 0x30`、
`SSPP_SRC_YSTRIDE0 0x24`、`SSPP_SRC_XY 0x08`、`OUT_SIZE 0x0C` 来确定像素格式与 stride。
**在拿到物理取图地址（已完成）之前不 repoint framebuffer 的规则仍然保留在记录里。**
