# hakios-onyx-27.2 融合分析：可借用的驱动与内核资产

Date: 2026-12-31. Upstream pinned at
`defixoff/hakios-onyx-27.2 @ 90766d16d685174710875e314e3dc6eccda0c4ba`
(2026-12-28), shallow clone at
`.work/hakios-onyx-27.2.full` (58 MB). Licence per upstream `NOTICE.md`:
`kernel/overlay/`, `kernel/patches/` and `userland/` APSL-2.0;
`tools/`, `workbench/`, `build.config.*` MIT; `components/` per origin
(`components/metal/plugin/` is hakios-metal, MIT). Nothing from upstream is
vendored into this repository by this commit - analysis only.

## 1. What upstream is (their device-verified claims, not re-verified here)

A complete onyx port of iOS 27.2 (24B119) on real hardware: 7 CPU cores
(EPSS/cpu_gov), DPU v10 INTF_1 display at 120 Hz, Adreno 825 via
`metal2vulkan v2 + Turnip` (100.3 FPS avg, 0 panics), Novatek NT38771 touch,
Wi-Fi 7, Bluetooth, MPSS cellular (voice/SMS/USSD), camera, ADSP audio,
battery/charging, haptics, `.ipa` install, UFS dual boot. Boot chain:
ABL -> HakiOS U-Boot (`hakios-uefi @ 1c65228`) -> `xnuloader` (EFI) ->
XNU 12377.121.6 -> launchd -> SpringBoard. RAM-only `fastboot boot` is
supported; UFS dual boot writes `boot_b` and is outside this port's rules.

## 2. Kernel layer

| Item | Value | Note for this port |
|---|---|---|
| `kernel/UPSTREAM` | `xnu-12377.121.6` @ `ac9718fb1af618d5ce8678d0dc6e8a58f252216f` | **Same commit as our `ios-27.2-24B119` profile pin** |
| Local 24B119 string | `root:xnu-13432.42.3~28/RELEASE_ARM64_T8150` (verified in `kernelcache.decompressed`) | Official 24B119 kernel is xnu-13432. hakios and this port both run the xnu-12377 kernel + 24B119 userland hybrid; our pin stays - it is the only onyx-proven kernel combo |
| `kernel/patches/` | 7 patches, 7090 lines | `0001-build` 501 (Linux clang build, file lists, config); `0002-platform-arm64` 2560 (generic arm64 machine, no-PAC CPU, IRQs, timers, kernel console); `0003-iokit` 238 (IOKit without Apple platform drivers); `0004-mach` 1115 (sched/IPC/panic, includes UniXNU arm64 hotpath patches under BSD-2-Clause-Patent); `0005-vm` 236 (shared region, dyld pager); `0006-bsd-process` 1894 (exec, code signing, entitlements, Darwin-27 userland sysctls); `0007-vfs` 546 (in-memory root, APFS/ramfs registration) |
| `kernel/overlay/` | 44 KB, 4 files | `bsd/kern/kern_minimac.c`, `memory_floor.h`, `sandbox_blastdoor.h`, `bsd/pthread/pthread_kext_static.c` |
| Driver wiring | `kernel/lib.sh` maps `drivers/board` -> `bsd/dev/board` and `drivers/iokit` -> `iokit/Kernel` inside the XNU tree | Same mechanism the peer GPU repo uses (`bsd/dev/adreno8`, `iokit/Kernel/AnnibaleGPU`) |
| Build config | plain arm64 (no PAC), `MACHINE=BCM2837`, DEVELOPMENT, Linux clang (`arch/arm64/configs/xnu/MASTER.arm64.bcm2837`) | **Our kernel is arm64e + PAC + 16 KiB pages + Apple prelink (native-only) + UEFI BootShim/DarwinBoot.** 0001/0002/0005 conflict with our config by construction: borrow per-topic logic, never apply the series wholesale |

## 3. Driver inventory (drivers/board + drivers/iokit)

| Subsystem | Files (LOC) | Function |
|---|---|---|
| Display | `iokit/MiniIOMobileFramebuffer.cpp` (4111) | Stand-in for Apple's IOMobileFramebuffer family: DPU v10 `INTF_1`, QSEED3, APPS SMMU direct scanout, LK `cont_splash` triple buffer, layer swap/vsync, and the kernel text console framebuffer |
| GPU | `board/adreno_a8xx.c` (3786), `board/adreno.c` (4715), `gen8_regs.h`, `iokit/BoardGPU.cpp` (2354) | A825 KMD (21-step power, GMU/HFI, SMMU, 11 OPP, SPI 332) + `HakiosGPU` IOKit service (msm UAPI 0x40-0x7f) |
| Touch / input | `board/nt38771.c` (2325), `ft5x06.c`, `goodix.c`, `fts.c`, `input.c`, `iokit/MiniIOHIDResource.cpp` | NT38771 THP on QUPv3 SE4, IOHIDResource stand-in |
| Wi-Fi / BT | `board/wifi.c` (4481), `apple80211.c`, `board/bt_wcn6750.c`, `bt_uart.c`, `bt_host.c`, `iokit/BoardWLAN.cpp`, `BoardBluetooth.cpp` | WCN7750 ath12k + Orion UART |
| Modem | `board/mpss.c` (12797), `cell.c`, `mpss_sm8735.h`, `qmi.c`, `ipc.h`, `qrtr_frame.h` | MPSS boot, QMI, voice/SMS/USSD |
| Camera | `board/camera_sm8735.c` (3177), `camera_onyx_ov08f.h`, `camera_sm8735_imx882_wide.h`, `camera_sm8735_ov20b40_front.h` | IMX882 + OV20B40 + OV08F via CSIPHY/CSID/IFE-lite |
| Audio | `board/adsp.c` (3981), `audio.c`, `sound.c`, `speaker.c`, `mic.c`, `adsp_spf*.h`, `iokit/BoardMedia.cpp` | ADSP SPF/GPR, FastRPC audiopd, AW88261, WCD9378 |
| Power | `board/battery.c` (1117), `BoardBattery.cpp`, `plug_watch_core.h`, `backlight.c`, `torch.c`, `thermal.c`, `cpufreq.c`, `ddr.c` | BQ27Z561, MCA GLINK, SC8581, backlight, TSENS, EPSS, RPMh DDR |
| Haptics | `board/haptic.c`, `iokit/BoardHaptics.cpp` | AW86927 LRA |
| Storage | `board/ufs.c`, `ufshc.c`, `apfs_check.c` | UFS read/write (only with `ufs_write=1`) |
| Sensors / misc | `board/imu.c`, `ssc.c`, `sensors_core.h`, `rtc.c`, `buttons.c`, `hid.c`, `loc.c` | LSM6DSO/SSC, RTC, PMIC buttons, GNSS |
| Mini IOKit services | `iokit/MiniAppleCredentialManager.cpp`, `MiniAppleKeyStore.cpp`, `MiniFairPlay.cpp`, `MiniIOSurface.cpp` (3146), `MiniIONetworkStack.cpp`, `MiniIOReport.cpp` | Stand-ins Apple userland opens |

Device package `devices/onyx/`: `device.conf`, `soc.conf`, `soc.args`,
`metal.args`, `configs/sm8735.config`, `u-boot/files/dts/.../sm8735-onyx.dts`,
`u-boot/files/drivers/ufs/{ufs-qcom.c,ufs-uclass.c}`, `prebuilt/device-tree.dtb`
(binary; commit only its SHA-256 - never in this repo), `u-boot/install.env`.
Userland packaging: `darwin/tools/mkimage26.py` (root/system.apfs), `userland/`
(`libhakios-*.dylib`).

## 4. Merge decisions

| Asset | Decision | Why |
|---|---|---|
| `MiniIOMobileFramebuffer.cpp` DPU/fb logic | **Adapt at stage 4** (alternate console route) | It is a self-contained IOMobileFramebuffer stand-in that makes `vinfo`/console/panic screen live without Apple's display kext chain; directly addresses our open stage-4 goal (`docs/STAGE4-DISPLAY-CONSOLE.md`) |
| `adreno.c` / `adreno_a8xx.c` / `BoardGPU.cpp` | **Adapt at stage 4, field-level diff first** | Onyx-device-proven A825 KMD; our peer repo `source/kernel-gpu` (K90-proven) carries `NativeAdrenoABI v2` tunnel for NativeAdrenoMetalV2. Diff before deciding; keep `ACTLR 0x303 vs 0x32b` a single-variable A/B |
| `devices/onyx/` DTS + `soc.conf`/`soc.args` | **Reference for DTS completion** | Onyx UFS/PMIC/touch/DSI/ADSP wiring in one place (`sm8735-onyx.dts`); our `dts/onyx-bringup.dts` can take facts, hash-bound |
| `kernel/patches/0002/0004/0006/0007` | **Borrow topic by topic** | Same upstream commit, so hunks point at the right functions; but our arm64e/16K/prelink config and UEFI DarwinBoot replace 0001/0002/0005 wholesale. Candidate topics: Darwin-27 userland sysctls (`0006`), in-memory root/ramfs (`0007`), select mach/vm hunks |
| Userland libs + `mkimage26.py` | Post-userspace only | No userland boot in this port yet |
| U-Boot + `xnuloader` boot chain | **Not adopted** | This port's boot chain is BootShim -> DXE -> DarwinBoot -> XNU (0046/0053/0054 containers). Mixing loaders forks the evidence line |
| `boot_b` dual boot / `dd` partition writes | **Not adopted** | Violates the RAM-only `fastboot boot` rule |
| `metal2vulkan + Turnip` production route | **Not adopted as target** | Target is NativeAdrenoMetalV2 v2 (native Metal -> PM4). Both stacks share the KMD ancestry; hakios's KMD is the onyx-tuned one |
| 128 MiB XNUP payload / `oem ramdisk append` | **Not adopted** | Our UEFI container path (`0046` container + 64 MiB payload) is proven end to end |

## 5. Honest boundaries

- No upstream claim was re-verified on this device in this commit; the
  table in section 1 is quoted from upstream README and remains their
  evidence, not ours.
- No code was vendored, patched into the build, or compiled here. The
  16 KiB kernel from `120f8f0` is unchanged.
- Any later vendor action must carry the upstream NOTICE/APSL-2.0/MIT
  attribution and keep binaries out of the repository.

## 6. Next actions

1. Stage 3 close-out: the 0054 screen shows Scout probe + DXE chain; the
   sink carries only the deterministic Scout payload. Confirm whether the
   16 KiB XNU reaches kernel entry with the existing entry-probe bars
   before judging `arm64e + 16K + native-only` itself.
2. Stage 4 console: compare `MiniIOMobileFramebuffer` (hakios) with the
   planned `GopFramebuffer` + IOMobileGraphicsFamily prelink route; pick
   one and write the port patch.
3. GPU: produce a field-level diff `adreno.c`/`adreno_a8xx.c`/`BoardGPU.cpp`
   vs peer `source/kernel-gpu`; decide the KMD source and tunnel ABI.
4. DTS: import onyx facts (UFS PHY, PMIC v7, NT38771 SPI, DSI panel,
   ADSP) from `sm8735-onyx.dts` into `dts/onyx-bringup.dts`.
