# UniXNU-houji 深度分析：对 onyx 当前卡点的可借用项

Date: 2027-01-01 (analysis of `Kizashi3/UniXNU-houji @ f6df001`, 2026-12-30,
local clone `.work/UniXNU-houji`). Houji = Xiaomi 14 (SM8650), iOS 18.6.2
(22G100, xnu-11417.140.69, arm64e, 4 KiB pages) - a mature UniXNU device repo
(display, GPU NativeMetal V2, cellular, camera, dual-boot all device-verified
upstream). This note only lists what maps to onyx's current blockers; upstream
claims are theirs, not re-verified here.

## 1. 当前卡点的对照（2027-01-01 状态）

0056-0059 root cause (see artifacts/stage1/stage3-acceptance-0058/0059.json):
`OnyxPreBootDxe` starts the UniXNU menu synchronously from the APRIORI walk,
but `DarwinBoot` (loader protocol) is not in APRIORI - the menu's `RunXnu`
finds no loader, returns, OnyxPreBootDxe then runs `BlinkRegion` which
`SetMem32`s the WHOLE `Display_Reserved` region (0x2B00000), clobbering
`FrameBufferSerialPortLib`'s cursor at region tail 0xFF2FFFF8; the next DEBUG
write computes `0xFC800000 + 0xFF909090*(0x2d000+0x48) = 0x2CF0F73BDA880`
(observed X8/FAR) -> data abort ESR 0x96000044 at DxeCore/SerialPortWrite
`strb w0,[x8],#1` (ELR module base 0xD6EF3000 + 0x3BF0; symbol map labels it
SerialPortWrite = FrameBufferSerialPortLib's inlined DrawPixel). 0060 fix:
add `DarwinBoot.inf` to APRIORI before OnyxPreBootDxe; cap BlinkRegion fill to
the GOP framebuffer size.

## 2. 引导 / UEFI 层

| Houji asset | What it does | Use for onyx |
|---|---|---|
| `patches/uefi/darwinboot-houji-arm64e.patch` | DarwinBoot for arm64e: ParseKernel hash compare masked to 24 bits, `HOUJIXNU` FAT32 volume locate | When our DarwinBoot is reached (0060) verify the arm64e ParseKernel path; the 24-bit mask is a known fixture for arm64e kernels with page-size dependent hash words |
| `patches/uefi/darwinboot-houji-mpss-low.patch` | MPSS low physical window reservation | Not needed on onyx (different modem layout) |
| `board.toml [bootimg.image]` | v0 contract base 0x10000000 / ramdisk 0x98000000, payload 176 MiB `HOUJIXNU` + whole-volume CRC32 lock | Layout math only: payload must avoid FD and ramoops - already true for our v4 inline-DTB container (ramdisk in XBL-chosen region) |
| `uefi/sharkyboot/` | SharkyBoot dual-boot DXE menu + `patch_silent_uefi.py` (binary-patches UEFI FD to silence FB serial & GraphicsConsoleDxe) | Not adopted (dual-boot writes partitions; we keep RAM-only). The silent-UEFI idea is the opposite of our need (we want early debug on screen) |
| `scripts/make-houji-ios18-bootimg.py` | boot.img assembly with payload CRC lock | The CRC lock is a useful integrity gate for our container later |

## 3. 内核日志可见性（我们最大的缺口）

Houji ships four small kernel patches + args that make the kernel console
observable without a display driver:

- `houji-video-console.patch`: in `vcattach()` claim the console in text mode
  (`gc_graphics_boot = FALSE; gc_desire_text = TRUE; disableConsoleOutput =
  FALSE;`) - the boot framebuffer is handed in graphics mode, so without this
  the msgbuf replay never paints the panel.
- `houji-persistent-early-log.patch`: `debug_putc((char)ch)` in
  `console_printbuf_putc` - every console byte feeds the debug log.
- `houji-con-ring.patch`: 4 MiB dynamic console ring (`unixnu_con_ring_*`).
- `houji-msgbuf-16m.patch`: `MAX_MSG_BSIZE` 1 MiB -> 16 MiB.
- args: `-v debug=0x14e serial=3 sheng-log=1 msgbuf=4194304 houji_log_ms=5000`
  (periodic flush to ramoops 0xA7000000 4 MiB and sda34 tail ring; read from
  TWRP via pstore).

Borrow: `video-console` + `con-ring`/`persistent-early-log` once our stage-4
console exists; a small "kernel log ring -> ramoops sink" patch would let our
kprobe readback recover the XNU boot log before any driver attaches (equivalent
of their ring without writing storage).

## 4. 阶段 4 显示控制台

Houji uses exactly the official UniXNU chain we planned in
`docs/STAGE4-DISPLAY-CONSOLE.md`: `GopFramebuffer` + `NativeLegacyDisplay` +
`IOMobileGraphicsFamily` prelink roots, enabled by kernel args
`offline-legacy-gop=1 offline-legacy-register=1 offline-legacy-phase=4
offline-legacy-pm=1 offline-legacy-validate=1 offline-legacy-transfer=1
offline-legacy-cpu-present=1 offline-legacy-unit-scale=3` (plus
`vsync=120 dpu-scanout=2` for their DPU10 driver). Their `drivers/HoujiDisplayHid`
(HoujiDpu10Backend.cpp / HoujiPanelPower.cpp) is the same generation DPU 10.0
as onyx - board adaptation reference for detail beyond the console.

## 5. GPU / 驱动 / DTS

- GPU route matches our peer repo plan: `package-gpu` Adreno740 kernel stack
  (`patches/drivers/Adreno740`, `houji-gpu-coh=7` etc.) + `NativeMetal V2`
  addon `NGPUADD2` (`gpu-addon=1`, TrustCache-signed). Onyx uses Adreno8 /
  AnnibaleGPU + NativeAdrenoMetalV2 with the same addon mechanism.
- `drivers/HoujiUsb`, `HoujiBluetooth`, `HoujiCamera` (dual IFE-lite),
  `NativeUfs`, `HoujiIris` (VPU33) - driver-side references for our later
  DTS/peripheral work; none are drop-in (SM8650 platform code differs).
- `patches/xnu-11417/series` (111 patches) is the model for our device series
  organisation: boot/arm64e PAC, scheduler/memory, services, wireless,
  baseband, display, security groups each as separate reviewable patches.

## 6. 不采纳 / 不适用

- v0 bootimg address contract, MPSS low window, SharkyBoot partition writes,
  4K fileset XnuPrelink (we are 16K native-only threaded-starts).
- Their `HOUJIXNU` 176 MiB payload limit (our v4 container accepts 64 MiB now).

## 7. 下一步

1. Boot 0060 (APRIORI DarwinBoot + capped BlinkRegion); readback 0xA36E0000
   sink: expect DarwinBoot marks 31/32/33 and kernel stage marks 21/22 + Video.
2. If DarwinBoot -> XNU entry confirmed, add the kernel-log ring patch so the
   next XNU failure is readable through the same kprobe sink.
3. Stage 4 console: keep GopFramebuffer/NativeLegacyDisplay as planned (houji
   proves the arg chain); consider their `houji-video-console.patch` claim.
