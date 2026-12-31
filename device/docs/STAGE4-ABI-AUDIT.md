# Stage 4 ABI audit: IOMobileFramebufferLegacy on 21H461 (2026-12-31)

> **SUPERSEDED for the iOS 27.2 route (same day):** the os profile moved to
> `ipados-27.0.1-24A446` (xnu-12377.121.6). This audit's ground truth is the
> 21H461 kernelcache and does NOT transfer - the IOMobileFramebufferLegacy
> vtable must be re-extracted from the 24A446 kernelcache. Useful as the
> method record: the fingerprint scan, contract anchors (103-changed /
> below-168 list / newUserClient at slot 141 / instance size from the
> OSMetaClass initializer) and the sheng-era contracts now apply DIRECTLY to
> the 24A446 line, because sheng's own audit was authored against that same
> profile generation.

Board-owned ground truth for `OriginalLegacyFramebufferABI.h`, derived from the
stock `kernelcache.decompressed` (sha256 `f18b4df865405f2a…`) by
`scripts/audit-legacy-framebuffer-abi.py`. The upstream generator is
device-private (sheng); this re-derives everything it needed, symbol-free.

## Verified ground truth

| item | value |
|---|---|
| Legacy vtable (entries) | `0xfffffff006f38570` (symbol `-16`) in `__PLK_DATA_CONST` |
| generic base vtable | `0xfffffff006f35da0` (IOMobileFramebuffer, 262 slots) |
| pure target | `___cxa_pure_virtual` = `0xfffffff0077785e0` (kernel symtab) |
| instance size | **0x18a0 (6304)** — MOVZ imm in the OSMetaClass static initializer at `0x67866b8`, string xref `IOMobileFramebufferLegacy` @ `0xfffffff0055fbc47` |

Contract anchors — all pass (`anchors_all_ok: true`):

- 103 slots changed vs base; below-168 override list `[0,1,7,14,21,44,79,85,86,87,111,141,155]` — byte-identical to the sheng-era contract, so the upstream `OriginalMobileFramebufferABI.h` classification of slots 0..261 applies to our 21H461 vtable directly.
- `IOService::newUserClient` occupies slot 141 — resolved against the kernel's own symbol table (`0xfffffff0077b7f58`), an independent binary anchor.
- Pure-abstract slots exactly `[211,213,245,246,306,307,337,338,345]`.

Legacy-specific region (262..357, 96 slots):

- 5 original-abstract leaves: 306, 307, 337, 338, 345 (the other 4 pure slots sit below 262 and inherit the Mobile header's classification).
- 91 original-implemented methods, targets clustered at `0x6789698..0x678d91c` (6 fns) and `0x679278c..0x67a02d4` (85 fns) — the family's text.

Artifacts: `docs/legacy-display-21H461.json` (full 358-slot table + anchors),
`build/legacy-abi/OriginalLegacyFramebufferABI.draft.h` (regenerable draft,
all-opaque legacy region, do-not-ship).

## 缺哪些项 (what is still missing)

1. **Name→slot assignment for the 91 implemented legacy slots.** The binary has
   no kext symbols; only 30 `IOMobileFramebufferLegacy::<method>` log strings
   exist (init, start, stop, setProperties, clear_up_swap_queue_gated,
   swap_submit, surface_complete, …) and they anchor just a few slots. The
   driver's named overrides (startHardware, validateSwap, kickSwapQueue,
   getDotPitch, supportedFrameInfo, setDigitalOutMode, getDigitalModeBlock,
   setDisplayDevice, setGammaTable, setColorRemapMode, getColorRemapMode,
   swapSetColorMatrix, isMainDisplay, protectionBits, getRefreshAttributes,
   cancelSwapsAfterTimeout, are_timings_enabled, clear_up_swap_queue_gated,
   collectCompletionReports, doSwapInfoNotify, setNotifyTagMaskGated,
   finfoSupportIOSharedQueue, factoryPortal, executeFactoryConfigurations,
   setFrameInfoNotificationState, notifyCrcReady, newUserClient) must each land
   on the correct slot. houji's iOS 18.6.2 map (`scripts/data/legacy-display-22G100.json`
   in Kizashi3/UniXNU-houji: isMainDisplay:184, getDotPitch:188,
   supportedFrameInfo:214, getDisplayDimensions:251, startHardware:296,
   kickSwapQueue:298, completeCurrentSwap:303, validateSwap:304 …) is the name
   inventory but NOT the slot numbers — iOS 18.6.2 leaves `[212,247,248,314,315,348]`
   differ from ours.
2. **NATIVE_LEGACY_LEAVES slot list** for the build command line — falls out of
   item 1 (start all-opaque: 96 slots; shrink as slots get named).
3. **OriginalLegacySwapRequest / display struct field offsets** (houji's JSON
   `request`/`display` sections are iOS 18.6.2 values; ours need the same
   treatment once slot naming anchors the class).

## Naming path (sheng methodology, adopted)

All-opaque draft first: every 262..357 slot is a guarded leaf
(`native_legacy_backend_guard(slot, this, ra)`), the checkpoint instrumentation
reports which slot the real kernel calls during init/start on the QEMU-hvf
candidate and on device; each observation names one slot and moves it from
opaque to named. Log-string xrefs (30 anchors) and houji's name inventory
prioritize which slot to expect. A slot is promoted only with device evidence —
never guessed.
