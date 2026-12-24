# 离线模拟检验（不插手机）

```sh
# 需要能把 IPSW 里的 LZFSE 解开：装一个 venv 最省事
python3 -m venv .venv && .venv/bin/pip install lzfse
.venv/bin/python scripts/selfcheck.py
```

没有 venv 也能跑：macOS 自带 `libcompression` 那条路会在 `im4p.py` 里自动尝试，成功时两项解码检查照常 PASS，失败则记为 SKIP 并给出提示。

脚本做的是**重算**，不是重述：把仓库里 pin 的每个数字，从本机的 IPSW / 出厂包里重新算一遍，不一致就是 FAIL。退出码 = FAIL 数量。

## 最近一次运行结果

```
PASS toml              board.toml, porting.toml, feeds.toml 与 iOS 16 profile 均可解析
PASS board             board.toml 与 ios-16.5.1-20F75 / onyx_ios16_defconfig 一致
PASS profile-installed profile 已装进 ../UniXNU/profiles/os/ 且逐字节一致
PASS ipsw-hashes       2 个 dmg 的 sha256 从 IPSW 重算一致
PASS ipsw-identity     iPhone10,6 20F75, board 0x6, chip 0x8015
PASS kernel-identity   内核 banner 确认 darwin 22.5.0 / xnu-8796.122.5
PASS abi               3 个 kext ABI 版本与 753 个 kext 的缓存一致
PASS stock-images      OS4.0.2.0（国际包）header v4、PE32+ AA64 内核在 +2512、dtbo 1 条目
PASS unixnu            defconfig 与 status 均通过：profile 被选中、56 条编号补丁、xnu pin 待填
PASS porting-record    18 个 area 通过上游 schema 检查
PASS device-facts      21 段实测 DRAM，DTS 只写 0xA00000000+0x200000000（8.0 GiB）
PASS platform-identity chip 0x8015 按十六进制写、dram_size 与 DTS 窗口一致、owned 0x100000000
PASS adt-handoff       10,396 B，dram/darwinboot/chip/intc/cpu0 全从字节里搜到（模拟种子）
PASS kernel-artifact   9,035,432 B，__TEXT 0xFFFFFFF007004000
INFO prelink-candidate 47,149,056 B，30 个组件，10 pass / 0 fail（仅符号级）
PASS display-scout     MDSS 0xae00000、7 个 pipe、8 个具名 source 寄存器
INFO required-inputs   还有 7 个 REQUIRED_ 未填（清单见 profile.toml 注释）
```

`15 pass / 0 fail / 0 skip / 2 info`（`docs/inputs/selfcheck.json`）。上一版是 13 项，多出来的两项是
`platform-identity`（`chip_id` 的十六进制误读）与 `adt-handoff`（把 payload ADT 真生成一遍再从字节里搜数）。

未插机时若沿用上一轮采集的设备事实，`device-facts` 仍按那份 dump 复算（不是重采），会照实写在 detail 里；
需要手机当场采集的部分由 `scripts/collect-device-facts.sh` 负责，不在这里假装。

用**系统自带 python3**（没有解码器）跑会是 `8 pass / 0 fail / 3 skip / 1 info`：`kernel-identity` 与 `abi` 变成 SKIP 并提示装解码器，**不会假装 PASS**。仓库里已经建好 `.venv`（`.gitignore` 忽略），直接 `.venv/bin/python scripts/selfcheck.py` 即可。

## 每个检查在验什么

| check | 输入 | 失败意味着 |
|---|---|---|
| `toml` | 4 个 toml | 文件语法坏了，后面所有步骤都不必看 |
| `board` | board.toml | `os_profile` 指向的 profile 不在仓库里、defconfig/DTS 缺失、`[package.defconfig]` 没覆盖当前 profile |
| `profile-installed` | `../UniXNU/profiles/os/` | checkout 里是旧版本的 profile（改了没重装，最容易踩） |
| `ipsw-hashes` | 本地 16.5.1 IPSW | profile 的 `[ipsw.sha256]` 与真实文件不符——换了 IPSW 或手抖改了哈希 |
| `ipsw-identity` | BuildManifest | `device_class` / `board_id` / `chip_id` / build 与 pin 不符 |
| `kernel-identity` | kernelcache banner | `darwin` / `xnu_version` 与真实内核不符（这条就是把我最初的 `8792` 假设推翻的那条） |
| `abi` | `__PRELINK_INFO` 的 kext 版本 | 三个 Family 的 `CFBundleVersion` 与 pin 不符——链接期不会报错，运行期 vtable 错位 |
| `stock-images` | 出厂包 `images/` | boot 头版本、内核载荷类型、`+2512` 偏移、dtbo 条目数与本仓库记录不符 |
| `unixnu` | UniXNU checkout | 上游工具不再接受这个 board/profile 组合（升级上游后最常见） |
| `porting-record` | porting.toml | 记录 schema 缺字段或路径不在仓库里 |
| `device-facts` | `inputs/device-facts/*/facts.json` + DTS | DTS 的 memory 不再是"一段实测窗口"，或面板/DSI 的实测值被改回旧假设 |
| `platform-identity` | board.toml + profile | `chip_id` 写成十进制（会被当十六进制读成 0x32789）、`dram_size` 与 DTS 不符、DarwinBoot 窗口超出 DRAM |
| `adt-handoff` | DTS + board.toml | ADT 生成不出来，或 `/chosen` 的 dram / darwinboot / chip / intc / cpu0 在字节里搜不到 |

## 两条实测差异（检验抓出来的，不是我事后补的）

1. **CN 包与国际包的 dtbo 不一样**：`OS4.0.4.0.XOLCNXM` 的 dtbo 是 440,541 B，`OS4.0.2.0.XOLMIXM` 是 440,332 B，条目数都是 1。所以每个包一份记录（`docs/inputs/stock-images-XOLCNXM.json` / `-XOLMIXM.json`），检验按包名比对，不会拿国行的数去核国际包。
2. **`refer xnu git pinned` 显示的是 commit 不是 ref**：commit 还是 `REQUIRED_` 时它显示 `REQUIRED_XNU`，这不代表 `xnu_version` 没生效。

## 检验不覆盖的部分（故意）

- 任何需要编译的结论：8796 的 patch 序列还不存在，kernel/payload/userdata 都构建不出来；
- 任何需要手机的事实：MDSS 基址、DRAM 可用区、触摸/PM2C/regulator、UFS 实例——`scripts/collect-device-facts.sh` 负责采集，插机后一次跑完；
- 任何“能不能开机”的判断：一个 `Booting OKAY` 永远不算通过，判定只来自设备在场序列。

## 2026-12-24：接上手机之后的那一项，从 SKIP 变成 PASS

插机后重跑，`device-inputs` 的 SKIP 被 `device-facts` 取代，并且它是**真的在验**，不是
"有文件就算过"：

- 把 `dts/onyx-bringup.dts` 的 memory 节点拆成 (base,size) 对，和 `facts.json` 里的 21 个
  非零窗口**逐项**比对；
- 用 `dtc` 真编译一次板级 DTS，再把 blob 读回来数窗口——文本对但编不过，同样是 FAIL；
- 顺带守住三条实机纠正过的结论：DSI 基址不能回到 `0xAE00000`、面板类型必须是
  `dsi_video_mode`、`darwin` 分区必须在。

有效性再次当场验证：把第 3 个窗口的长度从 `0x1C0000` 改成 `0x1D0000`，立刻

```
FAIL device-facts: memory: 21 windows in the DTS vs 21 measured;
memory[2]: DTS 0x81A40000+0x1D0000 vs measured 0x81A40000+0x1C0000
```

改回即恢复。

## 第 12 项：kernel-artifact（构建产物本身也是 pin）

内核编出来之后，`builds/RELEASE_ARM64_BCM2837/` 里的二进制也成了一个需要重算的主张。构建不复现
（要 Xcode、20 分钟），产物可以复现：检查器直接按 Mach-O 头解析，不依赖 `otool`。

```
PASS kernel-artifact: 9,035,432 B, 18 segments, __TEXT 0xFFFFFFF007004000,
                      prelink 0 B (empty: linkable, not bootable - no prelinked kexts)
```

它验的是：`SHA256SUMS` 两条哈希、`MH_MAGIC_64`、`CPU_TYPE_ARM64`、`MH_EXECUTE`、
`MH_NOUNDEFS`（链接期无未定义符号）、`MH_PIE`、`__TEXT` 段基址 = `ARM64_LINK_ADDR`、
`__PRELINK_TEXT` 段基址 = `ARM64_PLKSEG_ADDR`。末那句 `prelink 0 B` 不是修饰：
它把"这是能链接的内核、不是能开机的镜像"写进了检查结果。

有效性验证：往 `mach.release.bcm2837` 末尾追加一个字节 → 立即
`FAIL kernel-artifact: mach.release.bcm2837 sha256 19c6741012c4 != 3a00d15a173a`，
还原后恢复 PASS。

同一项还多了两条断言：产物必须导出 prelink 要的两个 ABI 标记，且它们的值必须是 1。
这不是形式主义——`builds/` 里曾经躺着一枚 08:47 的快照，它不会让任何已有检查变红，但
`kits/XnuPrelink` 会因为它缺 `_kalloc_sparse_prelink_index_version` 直接拒绝 prelink；同理，
少 `_native_prelink_security_init_version` 就会拒绝 `--early-security-init`（详见
`docs/PRELINK-8796.md`）。检查器自己走一遍导出表（`export_addresses()`，纯 stdlib，无 trie 时退回
符号表并读 `n_value`），把地址映射回段内偏移读出那个 `uint32_t`，所以「产物过期」不再静默通过。

有效性验证：把内核换成那份旧快照 → `FAIL kernel-artifact: _kalloc_sparse_prelink_index_version
is not exported`；把两个标记的值改成 0（在符号表里改 `n_value` 指向别处）→ 同样 FAIL。

## 第 13 项：prelink-candidate（候选镜像的审计必须是最新的）

`scripts/audit-prelink-onyx.py` 会把 `builds/xnu-prelink/*.macho` 重新打开，从字节重算十项
（构建身份、几何、稀疏索引、65,319 个指针槽位、符号需求、接口版本、段重叠、豁免词、代码可达性、
early security initializer 的地址与逐字节一致性）。
这一项只负责「审计没过期」：候选文件现在的 sha256 还必须等于审计时看到的那个，且审计的 fail 数为 0。

```
INFO prelink-candidate: 47,149,056 B, 30 components, 1835 kernel symbols,
                        10 pass / 0 fail (symbol-level only: not layout-checked, never loaded)
```

它是 INFO 而不是 PASS，因为「符号级合格」不等于「能加载」：结构体布局没有对证过，镜像也没有上机。
把这一项写成 PASS，就是把没验证的东西说成验证过的。

## 第 14 项：display-scout（固件侧显示常数不许再是抄来的）

`patches/uefi/0031..0033` 里的四组常数分两类。**设备能给的三组**——MDP 基址与跨度、七个 source-pipe
偏移、两个显示 GDSC 的地址——对着 `docs/inputs/display-facts.json` 验，而那个文件是
`scripts/read-display-facts.py` 从真机 `/proc/device-tree` 现读出来的，不是手抄的。**设备给不了的一组**——
source pipe 的寄存器偏移（DPU 寄存器布局不在 device tree 里）——钉在检查器里，出处是 Linux 主线
`dpu_hw_sspp.c`。

```
PASS display-scout: MDSS 0xae00000, 7 pipes from the device tree,
                    GDSCs 0xAF09000/0xAF0B000, 8 named source registers
```

它顺带验两条几何关系：MDSS 映射必须盖住 MDP 的 `0x93800`，且不能伸进 `DISP_CC`；两个 GDSCR 必须
解析成 `gdsc@af09000` / `gdsc@af0b000` 的 `reg`。只读补丁**新增的行**——上下文行还留着上一版的值，
第一版检查器就是读到一行上下文里的 `0x00134000` 才误报的。

有效性验证：`SRC0_ADDR` 改回 0030 的 `0x80` → `FAIL display-scout: ONYX_SSPP_SRC0_ADDR = 0x80,
dpu_hw_sspp.c says 0x14`；把 facts 文件的 pipe 列表改成四个 → `FAIL ... pipe offsets [...] !=
device tree [...]`。两条都实测过，还原后恢复 PASS。

## 第 15 项：platform-identity（`chip_id` 的进制陷阱）

`board.toml` 里 `payload.adt.chip_id` 一直是 `"32789"`——看着是十进制，写得也没错，但生成器读它的方式是
`int(str(options['chip_id']), 16)`，于是它变成 `0x32789 = 206729`，而 IPSW 里 iPhone10,6 的 `ApChipID` 是
`0x8015 = 32789`。**没有任何地方会报错**：ADT 照样生成，AKS 看到的只是另一个身份。这一项把三个数钉住：

- `chip_id` 按十六进制解析后必须等于 profile 里 IPSW 的 `chip_id`（现在写成 `"8015"`，注释里说明为什么不是十进制）；
- `payload.dram_size` 必须等于 DTS 那一段窗口的大小（上游只在打包中途才拒绝不一致）；
- `payload.adt.owned_memory_size` 必须是 256 MiB–16 GiB、2 MiB 对齐，且不超过 DRAM 窗口。

三条负向实测过（改回十进制 / 改 `dram_size` / 把窗口撑到 16 GiB），各自 FAIL 并指名道姓，还原后 PASS。

## 第 16 项：adt-handoff（payload 的 ADT 是唯一能在主机上做完的启动件）

`unixnu release` 在这台机器上走不到 payload：没有 firmware 树就没有 UEFI FD，也就没有 boot.img。但 ADT 是纯主机
产物，`scripts/adt_handoff.py` 用**同一个** `dts/onyx-bringup.dts`、同一份 `board.toml`、同一个
`unixnu.devicetree.generate()` 生成它，然后把加载器会读的每个数从字节里搜回来：

```
ADT 10,396 B sha256 7e9f5abb...
  dram-base 0xA00000000 dram-size 0x200000000 darwinboot 0x100000000 chip 0x8015
  simulated: the seed is a constant and the blob is not a boot artifact
```

ADT 不是 FDT（首四字节 `05 00 00 00`，`dtc` 读不了，`read_fdt()` 会报 `Invalid FDT header`），名字在一个区、
值在另一个区，所以每一项都按"长度前缀 + 值"的形状在整块里搜，并且要求**该出现的出现、不该出现的不出现**
（`intc`/`cpu0` 在、`cpu1` 不在；`0x8015` 在、十进制误读出来的 `0x32789` 不在）。真机用的 64 位种子由
`--unique-chip-id` 传入，**只以 sha256 记进 sidecar**，不进仓库。

有效性验证：`chip_id` 改十进制 → `FAIL board.toml chip_id parses as 0x32789, the profile pins 0x8015`；
`dram_size` 改小 → `FAIL the generator refused this board: payload.dram_size differs from the hardware DTS`；
`owned_memory_size` 撑到 16 GiB → `FAIL DarwinBoot window 0x400000000 exceeds the ADT DRAM 0x200000000`。

**15 pass / 0 fail / 0 skip / 2 info**（`docs/inputs/selfcheck.json`）。
