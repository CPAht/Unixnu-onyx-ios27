# Boot image chain: firmware volume, payload, `fastboot boot` image

Three host steps turn the trees into the file the bootloader receives, and a fourth reads
that file back without the handset. **Nothing in this document has run on the phone**: the
images below are built, packed and read back offline only, and `payload.json` keeps
`hardware_tested: false`.

The chain replaces the round-14 attempt in `DIAGNOSTIC-BOOT.md`, which used a temporary
Mu-Silicium copy, `--skip-preflight`, a 4 KiB `FILEALIGN` edit and a `runtime-full.dtb` that
came from Android. The firmware now builds from the tracked patch series with the vendor
preflight on, and the appended tree is the live device tree measured on this unit.

## Toolchain on this host

There is no Homebrew LLVM here: the keg has no bottle for macOS 15 x86_64 and falls back to
a source build, and LLVM stopped publishing macOS binaries at 17. Zig 0.13.0 already carries
clang 18.1.6 and LLD 18.1.6, so the two shim directories below stand in for the missing
binaries. UniXNU's `validate_clang_bin` needs `clang` and `lld-link` at the same major
version, which this pairing satisfies.

| Path | Contents |
| --- | --- |
| `toolchain/clang-bin/clang` | bash shim onto `zig cc`; translates the EDK II target triple, the ARMv9.2 `-march`, the boot shim's `aarch64-none-elf`, and expands EDK II response files |
| `toolchain/clang-bin/lld-link` | `zig ld.lld` driver |
| `toolchain/clang-bin/llvm-lib` | `zig ar rcs` |
| `toolchain/clang-bin/llvm-rc` | stub, exits 1; the platform builds no `.rc` |
| `toolchain/llvm-bin/llvm-objcopy` | `zig objcopy`; translates `-O binary` |
| `toolchain/llvm-bin/llvm-nm` | ELF64 symbol reader; what `unixnu bootimg` needs to find `_Payload` |

Also required, and easy to miss:

- `dtc` (Homebrew) for the trees.
- `mtools` 4.0.50. `-i` is a global option and this version rejects it after the drive
  argument, so `scripts/make-menu-probe.py` puts it first.
- `TianoCompress` from `Mu_Basecore/BaseTools/Source/C/bin`, which BaseTools builds on the
  first firmware run. `scripts/unixnu/ramdisk.py` only looks for it under the UEFI tree and
  the device tree, so **put that bin directory on `PATH`** when packing a payload.
- `python3` without a space in its path: EDK II's BaseTools headers take it from
  `$(shell /usr/bin/env python3 -c ...)`, so the run uses
  `PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin`.

## Commands

```sh
cd UniXNU
export PATH=$PWD/../toolchain/llvm-bin:$PWD/../toolchain/clang-bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin

./unixnu firmware -D ../UniXNU-onyx-ios16 --uefi ../Mu-Silicium \
  --edk2 ../Mu-Silicium/Mu_Basecore --target DEBUG --clang-bin ../toolchain/clang-bin

./unixnu payload -D ../UniXNU-onyx-ios16 --uefi ../Mu-Silicium \
  --edk2 ../Mu-Silicium/Mu_Basecore --clang-bin ../toolchain/clang-bin \
  --kernel ../UniXNU-onyx-ios16/builds/xnu-prelink/onyx-candidate-03.macho \
  --unique-chip-id <measured, never committed>

./unixnu bootimg -D ../UniXNU-onyx-ios16 --uefi ../Mu-Silicium --edk2 ../Mu-Silicium/Mu_Basecore \
  --clang-bin ../toolchain/clang-bin --output out/onyx/ios-16.5.1-20F75/onyx_ios16/boot/boot-onyx.img
```

`bootimg` takes its tree from `[bootimg] dtb` and its ramdisk from the payload volume, so no
`--dtb` or `--ramdisk` is needed for the normal image. Two variants are useful:

- `--ramdisk none` plus `--output .../boot/boot-probe.img`: firmware only. Smallest possible
  step, and the one that says whether the ABL takes the image at all.
- the default: the payload travels as `UniXNURamDiskDxe`'s `UNXNFAT1` container
  (`[bootimg.image] ramdisk_compression = "uefi-chunks"`), because a raw 192 MiB append made
  the image 200 MiB.

## Inputs, and why each is what it is

| Input | Value | Reason |
| --- | --- | --- |
| Firmware tree | `build/boot-fdt/onyx-boot-fdt.dtb`, 845,023 B, sha256 `c252f61a…` | the live `/proc/device-tree` dump (22 DRAM ranges, 8 CPUs, `/soc`), compiled by `scripts/build-boot-fdt.py` during `[firmware] preflight`. On kebab the handset live tree reaches the firmware menu while the 1.8 KiB payload tree and the vendor tree return the unit to fastboot. `dts/onyx.dtb` is the Xiaomi overlay: `/plugin/`, fragments, no `memory` node. |
| ADT tree | `dts/onyx-bringup.dts` → `device-tree/hardware.dtb`, 2,127 B | the payload step's own input; the ADT generator wants one contiguous window. |
| Payload volume | `payload.img`, 201,326,592 B, sha256 `1b9fb1e0…` | FAT32 `ONYX`, holds `EFI/UniXNU/unixnu.toml`, `payloads/kernel.macho` (47,149,056 B, `dbaa3943…`) and `kernel.macho.adt` (11,052 B, `b175f0f6…`). |
| `product-id` | 20 zero bytes | measured, not inherited: in the 20F75 restore image `Firmware/all_flash/DeviceTree.d22ap.im4p` (LZFSE, `bvx2`, 186,040 B decoded) `/product/product-id` is twenty zero bytes with a 0x14 length. iBoot fills it from the unit at boot, so the shipped tree cannot carry a per-unit value. |

## Results (host only)

| Artefact | Size | sha256 |
| --- | --- | --- |
| `SILICIUM_UEFI.fd` (DEBUG, this run) | 3,145,728 (0x300000) | `cc8d099b0ea97ae69aeb93d193273d90a8845d5b899be852940c0c4d3b935180` |
| `SILICIUM_UEFI.fd` (RELEASE) | 3,145,728 (0x300000) | `a534d71cf8ad80050a8ca4d05de19faeaceb4c1bfa41f7d0fd8dedcb6dcf36ba` |
| `boot-probe.img` (no payload) | 4,001,792 | `9cebde048e7ac100868d73180ef86168b3c84df26a3ec3bc09dd3f102f2a5ea7` |
| `boot-probe.img`, `text_offset` corrected | 4,001,792 | `5b1d8530ef4d4dfedd7ab2615ba2532f2d9ac84fb9365e93800843d2a4f53d9c` |
| `boot-onyx.img` (payload inside) | 11,194,368 | `a872241b6c99ff1c4be0f35fa3ea5ea3338e3daaaa9fa6b171abba3be009eefa` |

Read back from both images by `scripts/check-boot-images.py`:

- Android header v4, `header_size` 1584, kernel section 3,991,007 B, no gzip
  (`kernel_compression = none`), ramdisk 0 B / 7,191,584 B.
- BootShim header at 0x00: load `0xA7100000`, `image_size` `0x300100` = 256 B shim + the
  `0x300000` volume, `ARM\x64` at 0x38. The FD inside the section carries the same sha256 as
  the built file.
- Appended tree: FDT magic, total size equals the bytes present, model
  `Qualcomm Technologies, Inc. Onyx based on SM8735`, 8 CPUs, sha256 `c252f61a…`.
- `boot-onyx.img` ramdisk: `UNXNFAT1`, 192 chunks, decodes to exactly 201,326,592 B with
  sha256 `1b9fb1e0…`, i.e. byte-identical to `payload.img`. Decoding needs
  `TianoCompress -d --uefi`; plain `-d` reads the headerless UEFI stream as Tiano and
  silently writes 0 bytes.

## Reproducibility, measured

DEBUG is not reproducible: three builds of the same sources with the same
`SOURCE_DATE_EPOCH` gave `0026ddef…`, `3b22a330…` and `cc8d099b…`. CLANGPDB links each module
with a fresh PDB signature and age, and GenFw carries it into the volume. Any claim about a
DEBUG FD must therefore name its sha256 rather than claim a rebuild will match.

RELEASE is reproducible: two consecutive builds both gave
`a534d71cf8ad80050a8ca4d05de19faeaceb4c1bfa41f7d0fd8dedcb6dcf36ba` at 3,145,728 B, which is
the form to use when a repeatable firmware is needed. The images above still carry the DEBUG
volume, because a bring-up run wants the firmware's own log output.

## Device attempt, 2026-12-24: the ABL refuses both images

The unit was attached in fastboot (`8b882c23`, `product: onyx`, `unlocked: yes`,
`current-slot: b`) and both probe images were offered with `fastboot boot`. Neither ran.

| Image | `text_offset` | Result |
| --- | --- | --- |
| `9cebde04…` | `0xa7100000` | `Booting FAILED (remote: 'Failed to load/authenticate boot image: Invalid Parameter')` |
| `5b1d8530…` | `0x0`, via `scripts/make-menu-image.py` | same message, also from a cold-restarted bootloader (`docs/bringup/ladder-20261224T032119Z.json`, verdict `load_error`) |

`load_error` means refused before any question of execution, so nothing here says anything
about the shim, the volume or the payload. The text_offset correction is still required - a
non-zero field sends the CPU past RAM even when the download is accepted - but it is not what
the ABL is complaining about.

The header is not the difference: the factory `boot.img` in
`onyx_images_OS4.0.4.0.XOLCNXM_17.0` carries header v4, `header_size` 1584, `os_version` 0,
`kernel_size` 36,801,024, `ramdisk_size` 0 and zero addresses, which is the same shape as
ours. Two discriminators are built and waiting for a fastboot unit:

| Probe | Size | sha256 | Question it answers |
| --- | --- | --- | --- |
| `no-dtb.img` | 3,158,016 | `842a42be431ae884952233ab0294cff773e0021f669e712f83f510d89dcf9df4` | does the ABL refuse the appended tree? |
| `overlay-dtb.img` | 3,596,288 | `3d0d967eb28eced835e7526eaf7107da33418fa93768629acd67650968d038b7` | is the vendor dtbo tree accepted where the live tree is not? |

`no-dtb.img` has no firmware FDT, so it can only answer the ABL question and cannot reach the
firmware; `overlay-dtb.img` carries `dts/onyx.dtb` and `scripts/check-boot-images.py` refuses
it for the same reason it should not be shipped as the menu image.

After the second attempt the unit left USB entirely: neither `fastboot devices` nor
`adb devices` lists it, so the next device step needs a manual re-attach into fastboot.

## Dual-boot deployment to the standby slot, 2026-12-24

Asked to install UEFI into slot `b` without breaking Android. Slot `b` **is** Android:
`docs/ACTIVE-PARTITIONS.md` records `boot_b` (sha256 `1e87310b…`) as the live Android 17
boot partition, and there is no byte-exact copy of it on this machine (the archive's
`boot.img` hashes to `91c6498a…`). Writing `boot_b` would therefore have been the one
unrecoverable step, so the deployment went to the standby slot `a`, which the bootloader
already reported as `slot-unbootable:a: yes`.

| Step | Result |
| --- | --- |
| `--disable-verification --disable-verity flash vbmeta_a vbmeta.img` | OKAY, flags-2 vbmeta written at offset 0 |
| `flash boot_a boot-onyx.img` (`e231da98…`, 11,194,368 B) | OKAY, 10,932 KB sent |
| `--set-active=a` + reboot | device back in fastboot after 45 s; `slot-unbootable:a` still `yes`, `slot-successful:a` flipped to `no` |

So the ABL refuses the image from flash as well, not only from `fastboot boot`: the fault is
in the image, not in the transport. `boot_b` / `vbmeta_b` were never written.

Rollback (`--set-active=b` + reboot) put the unit back on Android's slot, but the device then
left USB entirely: it showed up as fastboot at ~60 s, disappeared at ~150 s, and was absent
from `fastboot devices`, `adb devices` and `system_profiler SPUSBDataType` for the following
8 minutes. Records: `docs/bringup/dual-boot-20261224T033007Z.json`,
`docs/bringup/dual-boot-*.json`. Tool: `scripts/device-deploy.py`
(`status` / `deploy --confirm-sha256` / `rollback [--restore-standby-boot]`).

Next discriminator once the unit is back: flash the archive's stock `boot.img` into `boot_a`
and activate it. If Android boots from `a`, slot `a` is proven bootable and the refusal is
specific to our image; if it also fails, the problem is the slot itself.

## Root cause of 'Invalid Parameter': the arm64 image_size word

The onyx ABL copies `image_size` - the 64-bit word at kernel offset `0x10` - bytes of the
kernel field, then authenticates what it copied. Our packer left that word at shim + volume
(`0x300100`) while the appended device tree follows inside the same field (3,991,007 bytes
in total), so everything past the volume was outside the claimed image and the transfer was
refused before it could run.

Evidence, all on the same unit with the bootloader freshly re-entered:

| image | `image_size` | result |
| --- | --- | --- |
| factory `boot.img` | whole kernel field | `Booting OKAY`, Android came up |
| `boot-probe.img` `5b1d8530…` | `0x300100` | `Booting FAILED (remote: 'Failed to load/authenticate boot image: Invalid Parameter')`, also when flashed into a slot |
| `probe-nosig.img` `3517cd3c…` (v4 signature block dropped, `image_size` untouched) | `0x300100` | refused: fastboot lost the device mid-transfer, Android was back 20 s later |
| `probe-imgsize.img` (only `image_size` patched to the full kernel field) | 3,991,007 | `Booting OKAY`, then **no fastboot and no adb for over 168 s** - the board did not return, which is the fingerprint of a transferred image rather than a refusal |

`scripts/unixnu/bootimg.py` now writes `image_size` = the whole kernel field whenever
`kernel_compression = none` and the `ARM\x64` magic is present, `verify()` fails the build if
the word does not cover the field, and `scripts/check-boot-images.py` asserts the same on the
finished image plus locates the tree by its own FDT magic instead of by arithmetic on
`image_size`. Rebuilt images: `boot-probe.img` `c598e93f…` (4,001,792 B) and
`boot-onyx.img` `c926ff41…` (11,194,368 B), both 17-pass selfcheck clean.

### What the fixed image did on the panel

`probe-imgsize.img` (`0232d7b6…`) was started with `fastboot boot`, replied `Booting OKAY`,
and the unit then stayed off USB - no fastboot, no adb, no Qualcomm or Google USB device in
`system_profiler` - for more than ten minutes. The panel itself lit to an even white field
with the backlight on (`docs/images/onyx-white-screen-20261224.webp`, photo taken by the
owner at that moment). A refused image never does this: it leaves the phone in fastboot or
hands it back to Android within about twenty seconds.

So the firmware volume now reaches the point of driving the panel - a first for this board,
where every earlier attempt left the screen dark. It does not yet draw anything, and no USB
device appears, so the menu and the USB stack are still missing; that is the next rung, not
a regression.

## Device step (not performed)

```sh
fastboot boot boot-probe.img      # firmware only, smallest step
fastboot boot boot-onyx.img       # firmware + payload, the menu image
```

Never `fastboot flash`. If the panel stays black, the unit needs a long press of power; the
round-14 attempt behaved that way with no pstore output, and that result is not evidence about
the kernel stage.

What a green run here does **not** cover: the ABL's decision on this image, the boot shim
handing control to the volume, the firmware's own output, the payload loader, DarwinBoot, and
anything the kernel does. The handset is the only source for those.
