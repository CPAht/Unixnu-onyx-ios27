# GPU integration plan — NativeAdrenoMetalV2-onyx-A825 into the UniXNU port

Date: 2026-12-31. Peer repo pinned at `CPAht/NativeAdrenoMetalV2-onyx-A825 @ 6305341`
("T2.10: A825 LRZ enable path", 2026-12-31). Local shallow clone:
`/Users/ht/WorkBuddy/2026-12-30-20-33-38/.work/NativeAdrenoMetalV2-onyx-A825`.
Every claim below carries the peer repo's own evidence path; nothing here
re-verifies it on this device.

## What the peer repo has (with its own evidence)

| Asset | State | Peer evidence |
|---|---|---|
| T1 compiler: Mesa `85fda3b` (FD825) + AIR frontend + `--chip-id 0x44030000` → A825 Gen8 IR3, host-buildable (`libair.a`, `ir3_compiler`) | ✅ host | `docs/T1-mesa-gen8-a825-ir3-20261230.md`, `patches/t1/` |
| T2 A8XX PM4 emitters, 12 steps: descriptors/UBWC5 layout, GMEM tile/VSC planner, gmem binning/tile-select emit, tile begin/end + cond load/store, blit/VSC handoff, sysmem MSAA, resolve_sysmem CP_BLIT, store/load `CP_COND_REG_EXEC` predicates, IB validator (296 asserts), `CP_RESOURCE_LIST`, patchpoint/control-point backfill, sync wait, LRZ enable path | ✅ host oracle (Mesa transcription, per-dword golden + mutation tests killed) | `docs/T2-*.md`, `evidence/T2-*/` |
| Kernel drivers: `source/kernel-gpu/bsd/dev/adreno8` + `source/kernel-gpu/iokit/Kernel` (AnnibaleGPU, diag46–56 fixes) | ✅ device-proven **on the K90 route** (desktop visible, app submissions, `FENCE-DONE`, `adreno8_gpu.c` GMEM probe + KGSL fallback) | `docs/STATUS.md` S1/S7, `evidence/W02/GPU/`, `patches/9901-onyx-gpu-diag46-56-uncommitted.patch` |
| Userland: `nativemetal-825` (S0–S5), `AnnibaleTransport` (31/31 offline) | 🟡 device commits seen (`NM-V2 pid=...`, `FENCE-DONE`) | `docs/STATUS.md` S6 |
| Panel truth: `o10u_42_02_0a_dsc_vid`, 1280×2772, htotal 1370 / vtotal 2848, pclk 468.2112 MHz, stride 5120, UBWC swizzle 6, 11 GPU freq points 264–1150 MHz | ✅ device readout | `docs/STATUS.md` S7, `S7-panel-gop-truth.md` |

## Two boot chains, one GPU

The peer repo's device proof ran through the **K90 route** (`annibalemetal.m`
+ AnnibaleGPU MSM-shaped, XNU 12377.121.6 / iOS 26.6.2). This port boots
XNU through the **UEFI handoff** (BootShim → SEC → DXE → DarwinBoot → XNU,
os_profile `ipados-17.7.11-21H461`). The GPU driver code is boot-chain
independent, but the kernel ABI is not.

### Top integration risk: kernel ABI drift

The proven drivers were built and debugged against **XNU 12377 (iOS 26.6.2)**;
this port's kernel is **iOS 17.7.11**. IOKit GPU interfaces (IOGPU, IOAccel
family, Annibale MSM shape) drift between those generations. The drivers must
be **ported, not copied**: every 12377-only symbol/interface used by
`bsd/dev/adreno8` and the AnnibaleGPU driver needs a 17.7.11 mapping or a
shim, recorded one by one in the patch series. The peer repo's diag46–56 fixes
describe behaviour of the 12377 build; they inform but do not transfer.

### Stage mapping

1. **Stage 3 (current): single-core console-only kernel boot.** No GPU code in
   the kernel build. The DRAM window (`memory@8c0000000`, 12.66 GiB) and the
   UEFI-limited GetMemoryMap view set the memory context the console kernel
   runs in. Exit criterion: XNU reaches its first entry/console checkpoint on
   the GOP framebuffer.
2. **Stage 4: driver port behind console checkpoints.** Add
   `bsd/dev/adreno8` + AnnibaleGPU as device patch-series entries
   (`patches/xnu/`), starting attach-only (probe GMEM, KGSL-fallback path,
   no submission), then submissions. Each port step gated by the stage-3
   console stability.
3. **Userland (post-userspace-bootstrap):** T1 compiler and T2 emitters join
   the payload userland stack (`nativemetal-825`, `AnnibaleTransport`) — they
   are host-validated but have never run against on-device UEFI handoff.
4. **Display:** the port's UEFI GOP (1280×2772 BGRA, stride 5120) and the
   peer's panel truth agree on geometry; 120 Hz / LHBM / DSC timing stays
   planned until the kernel DPU path exists.

## Immediate actions recorded by this commit

- gpu area findings/next_action updated with this plan and the peer pin.
- No GPU source is vendored into this repo yet: the driver port (stage 4)
  will vendor `source/kernel-gpu` through the XNU patch series, not as a raw
  tree copy, so every ABI decision lands as a reviewable patch.
- The peer repo stays an independent archive; this record pins the exact
  commit it was consulted at.
