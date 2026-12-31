# Stage 1 evidence audit — 2026-12-31

## New host-verified image: 0054

- Image: `artifacts/stage1/onyx-0054-stage1-menu-qr.img`
- SHA-256: `abe68da528b6031deffe0d44aa31516de59ce45dfbccc54ca1158b0d1436088d`
- FD: `316457be5c24bd5bf50808f9bdb2080ebbf3483e0f98a9e957c1bc4c2a2a1588` (3 MiB, includes `AdvancedLogDxe`, `UniXNU`, `UniXNURamDiskDxe`)
- Payload: `fa0f4d985549fba657854ff1dba90de4c3e0f4413a7d9039f34e31d544a1cb2a` (32 MiB menu-only FAT; timeout 60 s, default Tools)
- DTB: `ad98c85c968d5c00663778168bc3b672681f0b9977a3ade20deb46520d639146` (live onyx FDT)
- Header v4, `text_offset` zeroed from `0xa7100000`.

Hardware state: the phone was not visible to macOS USB during this session
(`adb devices` empty and `fastboot devices` empty), so this image is
**host-verified only** and has not been booted. The stage-1 gate stays **not
passed** until the same image is booted three times, a visible interactive
UniXNU menu is photographed, and the QR Advanced Logger export is decoded.

## Open evidence-chain defect in the 0044 record

`stage1-acceptance-gate.json` and `stage1-0044-reading.json` record the 0044
image SHA-256 as:

`922fc0c7f1e9e3a2c46fa46552688b463a9a9e8b4d0b41b84ec60ed27c4dcba7`

The file present at `artifacts/stage1/onyx-0044-gopprobe.img` actually hashes to:

`922fc0c7cc632c2ab914c4fec59d9f1f33189a373e17a3de8978980fe946dfc4`

The first 8 hex digits match, the rest does not. The 0044 3-boot claim therefore
cannot be bound to the file on disk without either locating the original tested
image or re-running the 3-boot test. Do not cite the 0044 record as current
image-bound evidence until resolved. The 0044 `fd_sha256` (58bc25b4...) also
refers to an older FD than the current 316457be... build.

## Next minimal device probe

With the phone in fastboot and visible via `fastboot devices -l`:

```sh
fastboot boot /Users/ht/WorkBuddy/2026-12-30-20-33-38/artifacts/stage1/onyx-0054-stage1-menu-qr.img
```

Observe and record: (1) photo of the menu, (2) input behavior using the onyx
ButtonsDxe keypad (volume/power), (3) Tools -> Advanced Logger rotating QR
frames, decoded with a second camera, and (4) the full log containing
`UniXNU` / `ui: graphics` or the actual failure line. Never flash.
