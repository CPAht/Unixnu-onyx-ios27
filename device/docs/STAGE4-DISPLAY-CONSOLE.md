# Stage 4 display console bring-up — GopFramebuffer / NativeLegacyDisplay

Goal: the in-kernel video console (`vinfo` populated) so the kernel boot log and
the panic screen become readable on screen. Everything below is scoped from the
2026-12-31 session; the working baseline it builds on is the 0053 transport
(`onyx-0053-stage3-64mib.img`, 64 MiB payload as the Android ramdisk section of
the byte-proven 0046 v4 container).

## Why the panic screen is silent today

`panic_screen_main` reads `vc_info` (`_vinfo`). The console `vinfo` is only
populated when a display driver attaches and calls
`PE_initialize_console(kPEEnableScreen)`; the stage-3 kernel has no display
driver, so `v_baseaddr == 0` and the panic screen parks without drawing.

## The chain (verified present in the tree and series)

1. DarwinBoot fills `boot_args.Video[6]` from the GOP
   (`BootVideo.h`: base 0xFC800000, rowBytes 5120, 1280x2772, depth 32,
   v_display=1) — the DARWIN_BOOT_ARGS Video ABI is asserted at 0x28.
2. `PE_init_platform` copies `boot_args.Video` into `PE_state.video`
   (`pexpert/arm/pe_init.c:415ff`) — so `PE_current_console` already returns the
   live framebuffer today.
3. `startup.c:720` calls `initialize_screen(NULL, kPEAcquireScreen)`; with no
   driver having called `PE_initialize_console`, vinfo stays empty and the
   console drops to serial mode.
4. `NativeLegacyDisplay::startHardware` (`drivers/GopFramebuffer/NativeLegacyDisplay.cpp:5894`)
   gates on `offline-legacy-gop=1`, reads `PE_current_console`, maps the
   provider memory range, attaches to `IOMobileGraphicsFamily` (prelinked ✓,
   in the profile roots), and calls `PE_initialize_console` — vinfo becomes
   valid, `vcputc` prints on screen, the panic screen draws.

## Enablement steps (next session, in order)

1. `board.toml` `[components] include += "GopFramebuffer"` and
   `[kernel] archives += "device:scripts/build-gop-framebuffer.py"` (the
   `device:` prefix is required - plain paths resolve under tree/scripts).
2. `configs/onyx_defconfig`: `CONFIG_XNU_NATIVE_MOBILE_DISPLAY=y` +
   `CONFIG_XNU_NATIVE_LEGACY_DISPLAY=y` (CONFIG_XNU_* map to XNU_* env; the
   link script force-loads the two `.late.a` archives when they are on).
3. kernel_args: `offline-legacy-gop=1 offline-legacy-register=1
   offline-legacy-pm=1 offline-legacy-validate=1 offline-legacy-transfer=1
   offline-legacy-cpu-present=1` (phase defaults to 4).
4. `scripts/build-gop-framebuffer.py` (already written here): compiles
   NativeMobileDisplay.cpp and NativeLegacyDisplay.cpp through the
   IOPlatformExpert compile-record replay and emits the `.late.a` names plus
   build-report.json. NativeMobileDisplay already compiles clean under
   `-Werror` (verified 2026-12-31).

## The blocker: OriginalLegacyFramebufferABI.h is a generated ABI header

`NativeLegacyDisplay.cpp` includes `OriginalLegacyFramebufferABI.h`, which is
not in the GopFramebuffer repo - it is generated from the STOCK 21H461
kernelcache's `IOMobileFramebufferLegacy` vtable. The qualification contract
(`scripts/check-native-legacy-display.py`, `scripts/check-system-framebuffer-client.py`)
pins:

- `virtual_entries == 358`
- owned overrides `[0,1,7,14,84,87,141,184,188,211,213,245,246,288,306,307,337,338,345]`
- the legacy vptr binding against `build/display-analysis/mobile-graphics-legacy-abi.json`
  (produced by `scripts/audit-mobile-graphics-legacy.py` from a prelink candidate
  embedding the ORIGINAL stock `IOMobileGraphicsFamily` - the stock
  kernelcache.decompressed is already at `out/ipsw/21H461/`)
- `OriginalMobileFramebufferABI.h` (which compiles fine today) is the analogous
  generated header for the mobile provider; its generator is also device-private
  upstream (sheng's repo).

The generator scripts for both headers are in sheng's device-private tooling.
Writing the generator means: run the vtable audit against the 21H461 stock
kernelcache, enumerate the 358 virtual entries with their signatures, and emit
the C++ ABI header - a self-contained sub-project.

## Attempted on 2026-12-31

- NativeMobileDisplay.cpp compiles clean (compile-record replay, -Werror).
- NativeLegacyDisplay.cpp stops at the missing generated ABI header.
- board.toml/defconfig were reverted to the working 0053 configuration after
  the scope became clear; this file and scripts/build-gop-framebuffer.py are
  the resumption point.
