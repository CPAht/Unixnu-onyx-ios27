# UniXNU-onyx 对齐 UniXNU-peridot 仓库结构：pre-push-check 最小变更清单

日期: 2027-01-01。目标: 把 UniXNU-onyx 补齐到能通过一份 `scripts/pre-push-check.py`
门禁（结构参照 `CheeseMashiro/UniXNU-peridot` 同名脚本）。

## 0. 现状校正（相对该清单的原始前提）

原始前提「check-inputs.py 预期 fail-closed、inputs.toml 缺 provenance、DRAM 零尺寸
占位」已过时。2027-01-01 实测：

- `inputs.toml` 已有真实 provenance（[device] onyx / Android 17
  OS4.0.4.0.XOLCNXM；[memory] 绑定 docs/dram-windows-android-20261231.txt，
  sha256 b3285ec9…）；
- `board.toml` `example = false` 已显式置 false；
- DTS memory 窗口已实测：`memory@8c0000000 reg = <0x8 0xc0000000 0x3 0x2a6e7000>`
  （12 GB）；
- `python3 scripts/check-inputs.py --device . --unixnu ../UniXNU` 全 OK，仅剩
  1 项 PENDING：`dts.memory`（DTS 带 /include/ 指令，纯文本 lint 无法解析）。

所以本清单的增量是：**建立 onyx 自己的 pre-push-check.py**（onyx 仓目前没有这个
文件），并把 peridot 脚本检查的字段逐项对齐。

## 1. board.toml（对照 peridot board.toml + pre-push-check.py `check_configs`）

| 字段 | peridot 参考位置 | onyx 现状 | 动作 | 类型 |
|---|---|---|---|---|
| `[board].os_profile` | board.toml:13 | 已有 = `ios-27.2-24B119` | 无 | — |
| `[arch].page_size` | pre-push-check 检查 ==16384 | onyx=16384（16K 主目标） | 无；若回 4K 需与 defconfig 同向（见 docs/16K-4K-DEFCONFIG-MATRIX.md） | — |
| `[package].boot_partition_bytes` | peridot board.toml:318 = 100663296 | **缺失** | 补。onyx 真机实测 boot_a（/dev/block/sde14）= `blockdev --getsize64` → 100663296 = 96 MiB，与 peridot 相同值 | 可复制结构 + **实测已验证**（vendor_boot_a/sde24 同为 96 MiB） |
| `[payload].size_mib` | peridot board.toml:193 | 已有 = 64 | 无（RAM boot 64 MiB payload < 96 MiB boot 分区约束满足） | — |
| `[payload].kernel_args` 字节预算 | pre-push-check: `len(cmdline) < 1000` | 已有 3 项（约 30 B） | 补检查即可；onyx 的 peridot 专用参数（sheng-vsync 等）不适用，勿照抄 | 检查逻辑可复制，**参数表必须 onyx 实测** |
| `[payload].text_fixups` 格式校验 | pre-push-check 正则 `^[A-Za-z0-9._-]+,[0-9a-fA-F]+,[0-9a-fA-F]{8},[0-9a-fA-F]{8}$` | onyx 无 text_fixups | 检查项可原样复制（空表通过） | 可复制 |

## 2. configs/（对照 `REQUIRED_DEFCONFIGS`）

| 项 | peridot 参考 | onyx 现状 | 动作 |
|---|---|---|---|
| 主 defconfig | `peridot_defconfig`（16K_PAGES=y + ROOT UUID 行） | `onyx_defconfig`（16K_PAGES=y + CS_HASH_CACHE=n 显式锚点）已有 | 无 |
| 4K 回退 defconfig | `peridot_d17ap_4k_defconfig`（16K_PAGES=n） | `onyx_4k_defconfig`（n + CS_HASH_CACHE=y）已有 | 无 |
| `CONFIG_XNU_OWNER_ROOT_VOLUME_UUID` 锚 | peridot 每个必检 defconfig 含固定 UUID 行（A2237493-… / B08D232D-…） | onyx_defconfig 只有 OWNER_DATA_VOLUME_UUID | 若照抄 peridot 检查，需给 onyx 两个 defconfig 各定一个 ROOT UUID（生成一次固定下来）；或 onyx 版检查删掉这条。**必须 onyx 侧生成，勿复用 peridot 值** |
| profile 片段存在性 | （check_configs 未查）onyx check-inputs 已查 | arch:configs/common.config / soc:configs/sm8735.config / os:configs/ios.config 全 OK | 无 |

注意: 片段一致性是 16K/4K 矩阵的真实风险（docs/16K-4K-DEFCONFIG-MATRIX.md）——
onyx 版 pre-push-check 建议新增一条: os profile 片段（ios.config）不得显式携带
`CONFIG_XNU_NATIVE_CS_HASH_CACHE=y`（peridot 的 ipados.config 带了，是 peridot
特有的 4K 决策）。

## 3. patches/xnu/series 四前缀（对照 `check_patches`）

onyx `board.toml` 已声明
`patch_series = ["arch:patches/xnu/series", "soc:patches/xnu/series", "device:patches/xnu/series", "os:patches/xnu/series"]`，
与 peridot 的解析语义一致（`patches.plan`: 前缀命中 profile_roots → 在对应根下
解析，否则相对 series 文件所在目录）。四个前缀的实际指向:

| 前缀 | 解析根（onyx） | 当前内容 | 占位写法（若某层暂空） |
|---|---|---|---|
| `arch:` | UniXNU 框架 `profiles/arch/arm64e/patches/xnu/series`（zzz-boot-progress、native-4k-signature-hash-cache 等 xnu-12377 层） | 框架自有，非 onyx 仓内容 | 不需要 onyx 占位；pre-push-check 对框架路径只做存在性检查 |
| `soc:` | `.work/UniXNU-onyx/soc/patches/xnu/series` | 已有（SM8735 层） | 已实 |
| `device:` | `.work/UniXNU-onyx/patches/xnu/series` | 已有 8 条（sheng-platform-power → onyx-16k-pages → onyx-sink-probes），series 头注释钉住 device-before-os 顺序，tests/test_port_policy.py 有顺序守卫 | 已实 |
| `os:` | 框架 `profiles/os/ios-27.2-24B119/patches/xnu/series`（darwin26-syscalls、ios-auth-compat-addon-mount 等） | 框架自有 | 不需要 onyx 占位 |

**最小占位 series**（如未来某层清空）: 全部用 `#` 注释行，0 个补丁行 ——
peridot `check_patches` 对空 series 直接通过（逐行跳过注释）。

onyx 版 `check_patches` 建议范围: 校验 device series 每行 `git apply --stat`
通过 + series 里每个路径存在（soc:/device: 两层在仓内，arch:/os: 指向
`../UniXNU` 的相对路径——检查脚本要把 `ROOT` 换成 `ROOT` + `../UniXNU` 双根解析，
这是与 peridot 唯一的结构差异）。

## 4. profiles/os/ profile.toml（对照 peridot `profiles/os/ios-27.0.1-24A446/profile.toml`）

onyx 的 OS profile 是 **device-authored、放在 UniXNU 框架仓**
（`../UniXNU/profiles/os/ios-27.2-24B119`，houji 模式），onyx 仓内没有
`profiles/` 目录。最小变更二选一:

- A（推荐，当前不阻塞）: onyx 版 pre-push-check 用框架根解析 profile 路径，
  仓内不复制；
- B（若要仓自洽/镜像 CI）: 复制框架 profile 进 onyx `profiles/os/ios-27.2-24B119/profile.toml`。

profile.toml 必含字段（peridot 参考）:

| 节 | 字段 | 来源 | 类型 |
|---|---|---|---|
| `[os]` | name / arch / darwin / xnu_version / xnu_revision / driverkit_tag / trustcache_tag / ios_version / abi | onyx: name=ios-27.2-24B119, arch=arm64e, xnu_version=12377.121.6（xnu_revision 与 darwin 值从框架 profile 直接复制） | 可复制结构，值从框架 profile 抄 |
| `[ipsw]` | url / product / version / build / device_class / chip_id / board_id / fetch | onyx: iPhone18,3 / 27.2 / 24B119 / device_class v57ap?（onyx 实际 DeviceClass 见本仓 porting.toml: ApChipID 0x8150, ApBoardID 0x08）/**chip_id 必须按 onyx=0x8150（33040）改写，勿抄 peridot 33040=0x8110** | 结构可复制，**chip_id/board_id/build 必须 onyx 实测** |
| `[kernel]` + `[kernel.prelink]` | tool / kernel / kernelcache_sha256 / slide / early_security_init / extra_args / roots | onyx 当前 native-only（prelink_skipped=true）→ 此节为空占位即可（`[kernel]` 空节合法）；将来走 fileset prelink 时按 24B119 kernelcache 重建 roots | 空占位；将来**必须 onyx 重测** |

## 5. scripts/pre-push-check.py 移植要点汇总

| peridot 段 | 移植到 onyx |
|---|---|
| `check_configs` | 保留: os_profile/page_size/boot_partition_bytes/kernel_args 预算/text_fixups 正则；defconfig 必检集换成 onyx 两个 + 新增片段一致性检查（见 §2 注意） |
| `check_patches` | 保留语法校验；路径解析加框架根（§3） |
| `check_scripts` | py_compile + package.sh dry-run 矩阵换成 onyx 的 defconfig 映射（`os:ios-27.2-24B119 + 16k → onyx_defconfig`、`4k → onyx_4k_defconfig`，若移植 peridot 的 package.sh os/page-size 映射） |
| `check_dts` | 换 onyx: `dtc -@ -I dts -O dtb -i soc/dts dts/onyx-bringup.dts`（本地已有 dtc，已验证可编译） |
| `check_hygiene` | 原样保留（bak/build_f/二进制 magic/LF/嵌套 .git 扫描） |
