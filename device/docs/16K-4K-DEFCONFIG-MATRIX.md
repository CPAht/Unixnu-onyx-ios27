# onyx 16K / 4K 并行 defconfig 矩阵

日期: 2027-01-01。参考: UniXNU-peridot 目标矩阵（V57AP 16K、D17AP 16K、
D17AP 4K；`board.toml [arch] page_size = 16384`、构建
`scripts/package.sh --os <profile> --page-size 16k|4k`，`package.sh` 内
`os:4k -> <device>_4k_defconfig` 映射，v57AP profile 拒绝 `--page-size 4k`）。

硬件依据（0064 OnyxHwProbe 真机回读，16 副本投票，详见
`docs/16K-HARDWARE-PRECHECK.md` §6）：SM8735 / Cortex-X4，
`ID_AA64MMFR0_EL1 = 0x2100022200101122` → TGran16=1（**16 KiB stage-1
支持**，DDI 0487 编码）、TGran16_2=2（16K stage-2 亦支持）、TGran4=0；
PFR0 EL2/EL3 已实现；UEFI/XNU 运行于 EL1。16K 是主目标，4K 只是
EL2/TCR 交握 gate（61/62 探针）失败时的回退。

## ① 16K defconfig（`configs/onyx_defconfig`，主目标）

```ini
CONFIG_XNU_ARM64_16K_PAGES=y
CONFIG_XNU_NATIVE_CS_HASH_CACHE=n
```

其余开关不变（`XNU_SOURCE_CORECRYPTO14/PTHREAD`、`XNU_ARM_DT_PLATFORM`、
`XNU_ARMCPU`、`XNU_CRYPTO_BOOTSTRAP="prelinked"`、
`XNU_PRELINK_NONBLOCKING=y`、UFS/ADRENO 不设）。配套:

- `board.toml [arch] page_size = 16384`（驱动 prelink 页大小与 payload 页
  处理）；`--page-size 16k`（默认）。
- `CONFIG_XNU_NATIVE_CS_HASH_CACHE=n` 现为**显式锚点**：框架在 16K 模式
  本来就会把未设的 CS_HASH_CACHE 强制为 0（`scripts/unixnu/kernel.py`
  `env.setdefault` 分支），显式写出的意义是与 4K defconfig 成对可审计，
  并防止 os profile 片段（如 peridot `ipados.config` 那样带 `=y`）无意覆盖。
- 直接校验 16 KiB CodeDirectory（stock 24B119 二进制原生形态），不构建
  任何派生哈希表。

## ② 4K 回退 defconfig（`configs/onyx_4k_defconfig`，新增）

```ini
CONFIG_XNU_ARM64_16K_PAGES=n
CONFIG_XNU_NATIVE_CS_HASH_CACHE=y
```

- 其余开关与 16K 版一致（同一 patch 系列，`onyx-16k-pages.patch` 是
  CONFIG 双模补丁，无需摘除；构建脚本按 `.page-size-mode` /
  `.native-cs-hash-cache-mode` 戳自动清 obj 目录）。
- **`CS_HASH_CACHE=y` 必须显式**：`build-xnu-4k-baseline.sh` 对未设值默认
  0，而 kernel.py 的自动纠偏只存在于 16K 分支——若只把 onyx_defconfig 的
  `16K_PAGES` 翻成 `n` 而沿用其显式 `=n`，4K 内核会在 csblob 导入时以
  `disallowing unsupported code signature page shift: 14` 拒掉每一个
  24B119 原生二进制（launchd 起不来，卡在第一个 daemon）。
- 配套: `board.toml [arch] page_size = 4096` + `--page-size 4k`。
  `page_size` 与 defconfig 必须同向：`page_size` 决定 `XNU_ARM64_16K_PAGES`
  的 env 默认值和 prelink/payload 的页数学，defconfig 决定内核编译宏
  `-DXNU_ARM64_16K_PAGES=1`。两者打架时，prelink 产物与内核期望的段对齐/
  页粒度不一致，失败点在 DarwinBoot 装载/payload 校验段（handoff 屏之后、
  XNU console 之前，无 panic 文本，sink 停在 21/22）。
- `vm_compression_limit=163840` 是 peridot 的 16K 数值（163840 页 × 16 KiB
  = 2.5 GiB；4K 页下同数值只有 640 MiB），4K 回退时按 houji/4K 基线重推。
- peridot 同构参照: `peridot_defconfig`/`peridot_d17ap_16k_defconfig` =
  (y, n)；`peridot_d17ap_4k_defconfig` = (n, y)。onyx 矩阵与其完全同构，
  只是 onyx 16K 是主目标、4K 是冻结回退（peridot 相反，D17AP 4K 是冻结
  备份、V57AP 16K 是主目标）。

## ③ 16K 直校验 vs 4K 派生路径：切换时必须关闭的东西与失败信号

机制（`patches/xnu/native-4k-signature-hash-cache.patch`，仅当
`XNU_NATIVE_CS_HASH_CACHE=1` 编译进内核）:

1. csblob 接受面加宽: `ubc_subr.c` 的 pageSize 检查在 4K 内核上额外放行
   `pageSize=14` 的 CodeDirectory（条件 `PAGE_SHIFT == 12 && cd->pageSize == 14`）。
2. `cs_native4k_prepare()`（`ubc_cs_blob_add` 发布前调用）：整读文件，先用
   原始 16 KiB CodeDirectory 逐块验证，验证全过后按 4 KiB 派生页摘要，
   写入 `csb_native4k_hashes`（RO 化的内核只读分配）。
3. `cs_validate_hash()`：`PAGE_SHIFT == 12 && csb_hash_pageshift == 14` 时
   改从派生表取哈希——VM fault 路径零 vnode I/O。

**关键事实：三条派生路径全部有 `PAGE_SHIFT == 12` 编译/运行期双重守卫**，
所以"切到 16K 忘了关 CS_HASH_CACHE"不会让 16K 原生二进制挂掉：
- `cs_native4k_prepare` 首行 `if (csb_hash_pageshift <= PAGE_SHIFT) return 0;`
  （16K 内核对原生 16K CD 直接惰性返回）；
- 后续 `PAGE_SHIFT != 12 || csb_hash_pageshift != 14 → ENOTSUP` 在 16K 内核
  上永远不会命中派生分支；
- `cs_validate_hash` 的 native4k 分支条件 `PAGE_SHIFT == 12` 不成立，走原生
  校验。

因此 16K 模式的硬要求是**配置一致性**而非防御性关断：

| 必须关闭/对齐 | 不关/不对齐的失败阶段与信号 |
|---|---|
| `CONFIG_XNU_NATIVE_CS_HASH_CACHE=n`（onyx_defconfig 锚点；同时检查 os profile configs 片段不得带 `=y`，peridot 的 `ipados.config` 就是带 `=y` 的例子） | **不会崩**：16K 内核上整条派生机器惰性化（见上），但每个 cs_blob 多挂三个字段、派生计数器/统计补丁（cshash-native4k-stats/lazy）一并编入，纯内存与审计噪声；真正的风险是它掩盖了 profile/defconfig 配置漂移——一个"以为在走 16K 直校验"的构建实际带着 4K 兼容层 |
| 16K 模式下不得再喂 4K 签名的 payload/addon（上一轮 4K 构建用 `--page-size 4k` 重签过的自定义二进制） | 16K 内核的 csblob 接受检查：`cd->pageSize` 必须 =14（=4 的 `PAGE_SHIFT_4K` 分支也放行，但随后 `cs_validate_hash` 对 16 KiB VM 页取 4 KiB 槽哈希必不匹配）→ **`EBADEXEC`/CS KILL**，dmesg/串口可见 `disallowing unsupported code signature page shift: 12` 或逐页 `cs_validate_page_bad_hash` 递增；表现为某 daemon 一 exec 就被杀，boot 卡在 launchd 之后的第一个用户进程，内核本身活着 |
| 4K 模式下 `CS_HASH_CACHE=y` 且 payload 必须是 16K CD 原生签名（stock 24B119 不动即可） | 若 4K 模式错误地带 `=n`（见 ②）：**mach 加载阶段**（第一脚本的 csblob 导入）printf `disallowing unsupported code signature page shift: 14` → `EBADEXEC`；系统起不来，串口无输出（console 未起），表现为 handoff 后黑屏/灰白停摆，sink 停在 21/22——与翻译 fault 同形，需靠 marks 22 后的 61/62 或异常 sink 区分 |
| `board.toml page_size` ↔ defconfig 同向 | prelink/载荷页数学与内核编译页粒度不一致：失败在 **DarwinBoot handoff 装载段**（XNU console 之前），无 panic 文本，sink 停在 21/22；若 prelink 是 fileset 且非 blocking 模式没兜住，payload 校验直接拒绝 |
| `--page-size` 与 `--os` profile 组合（package.sh 白名单） | 组合非法 → 构建前直接报错（`unsupported os/page-size combo`），不会上机 |
| DarwinBoot TGran16 谓词（bed2cd1 已修） | 修前 a004d92 把 TGran16=1 判为不支持：交握屏/日志会宣布 "16K NOT supported" 并拒绝 16K 交握——硬件明明支持却在 UEFI 阶段被拦，表现为 16K payload 永远走不到内核入口（sink 停在 31/32/33/34 段） |

一句话版：**16K 切换必须关的不是"能崩"的东西，而是三件一致性——defconfig
的 `CS_HASH_CACHE=n` 锚点、os profile 片段的 `=y` 残留、以及任何 4K 时期
重签的 payload；真正的崩溃信号（`page shift: 14` 拒载、逐页 bad hash KILL、
handoff 无文本停摆）都发生在配置不一致而非编译开关惯性上。**

## 4K 回退触发条件（记录用）

仅当 TCR 61/62 探针给出 "61 在、62 不在"（EL2 陷入 TCR 写）或 21/22 后
无进展且异常 sink 显示翻译 fault（ESR EC=0x20/0x24、DFSC translation
fault）时，按 ② 切 4K；硬件 gate 1-3 已全过，4K 回退的唯一悬念就是 EL2。
