# onyx 真机证据（2026-12-30 22:00 GMT+8）

采集方式：`adb shell`（KSU `uid=0`，`context=u:r:ksu:s0`），全程只读。
设备：`8b882c23`，`product:onyx / model:25053RT47C`，
Fingerprint：`Redmi/onyx/onyx:17/CP2A.260605.016/OS4.0.4.0.XOLCNXM:user/release-keys`。
工具：`platform-tools 37.0.3-16887417`（下载到 `.tools/platform-tools/`）。

## 关键实测结论

1. **屏幕是 video mode，不是 command mode**（修正 0031/0032 的过期假设）
   - `/proc/cmdline`：`msm_drm.dsi_display0=qcom,mdss_dsi_o10u_42_02_0a_dsc_vid:`
   - panel 节点：`/proc/device-tree/soc/qcom,mdss_mdp@ae00000/qcom,mdss_dsi_o10u_42_02_0a_dsc_vid`
   - `1280×2772 @120Hz`，DSC 10bpc/8bpp，`qcom,mdss-dsi-bl-pmic-control-type = bl_ctrl_dcs`

2. **MDSS / SSPP 与 CPAht 文档完全一致**
   - `qcom,mdss_mdp@ae00000/reg = 0ae00000/0x93800`（另有 `aeb00000/0x20080`、`af800000/0x70000`、`af500000/0x140`）
   - `qcom,sde-off = 0x1000`
   - `qcom,sde-sspp-off`（7 个，非均匀）：`0x5000 0x7000 0x25000 0x27000 0x29000 0x2B000 0x2D000`
   - `qcom,sde-sspp-type`：`vig vig dma dma dma dma dma`
   - `qcom,sde-intf-off`：`0x35000 0x36000 0x37000 0x38000`
   - `qcom,sde-ctl-off`：`0x16000 0x17000 0x18000 0x19000`
   - DSI0 `qcom,mdss_dsi_ctrl0@ae94000/reg = ae94000/0x10000, af0f0000/0x40, ae360000/0x300`

3. **DISP_CC GDSC**
   - `qcom,gdsc@af09000`：`reg = 0af09000/4`，`regulator-name = disp_cc_mdss_core_gdsc`，
     带 `qcom,retain-regs`、`qcom,support-cfg-gdscr`、`qcom,support-hw-trigger`，live FDT 中 `status = disabled`
   - `qcom,gdsc@af0b000`：`disp_cc_mdss_core_int2_gdsc`
   - **限制**：Android 无 `/dev/mem`，`devmem` 不可用，因此 GDSCR 实际寄存器值必须在 UEFI 探针里读取，不能在 live Android 上读。

4. **GPT（4096 字节扇区，读自 `sgdisk --print`）**
   - `/dev/block/sda`：257780736 sectors / 983.4 GiB，64 entries
   - `userdata` = #34 `3124736..190671866`（715.4 GiB）
   - `ios` = #35 `190671872..257780728`（256.0 GiB，type `AF0A`）
   - `boot_a -> sde14`，`boot_b -> sde47`（独立 LUN）

5. **内存映射**（`/proc/iomem`，摘要）
   - 高位 DRAM：`8c0000000-bffffefff` System RAM（含 `bea6e7000..bfc4f7fff` reserved）
   - 低位 DRAM 含 `a7000000-b7ffffff` System RAM、`b81c0000-d7ffffff` System RAM（`bf000000-d7ffffff` reserved）、`fb800000-ff7fffff` System RAM（大部分 reserved）

## 文件清单

所有文件 SHA-256 见 `SHA256SUMS.txt`。主要文件：
`fdt.dtb`、`cmdline.txt`、`iomem.txt`、`display-props.txt`、`panel.txt`、`gdsc.txt`、`soc-nodes.txt`、`gpt-sda.txt`、`gpt-sde.txt`。

## 2026-12-31 补充（阶段 1 回读）

- `ramlog-0038..0042.txt`：各轮 ramoops 回读报告（0038/0039/0040 为 miss；0041 为 4 副本 OR；
  0042 为 4×16 副本逐位计票的零误差解码，含每份原始 hex）。
- `firmware-acceptance-0033..0042.json`：每轮 FD 的离线验收清单（`hardware_tested: false` 是清单字段，
  真机记录见 `boot-timings.json` 与 `docs/bringup/stage1-0042-reading.json`）。
- `boot-timings.json`：0038..0042 各轮 `fastboot boot` → 回 Android 的实测计时。
- 读数结论见 `docs/STAGE1-DISPLAY-SCOUT.md`。
