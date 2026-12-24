# patches/xnu-8796 — 上游 arch 补丁在 iOS 16 内核分支上的替代版本

上游 `profiles/arch/arm64/patches/xnu/series` 的 56 条补丁是照 `xnu-12377.121.6` 写的。本目录存放其中
**10 条无法原样落到 `xnu-8796.121.2` 上**的补丁的替代版本；同名文件请**替换**上游同名补丁，不要两条都打。

另外 3 条不属于 arch series，是本机工具链/公开源码缺件逼出来的，必须额外打（详见 `docs/BUILD-8796.md`）：

| 文件 | 解决什么 |
|---|---|
| `toolchain-clang17-iig26.patch` | clang 17 不允许非对齐倍数的 aligned 数组（`uio_stackbuf_t`）；Xcode 26 的 `iig` 按 12377 ABI 生成代码要 `IORPCMessage.kernelContent` |
| `public-drop-gaps.patch` | 公开 drop 缺 `osfmk/arm64/kpc.c`（`files.arm64:94` 仍引用），补 `kpc_supported=FALSE` 占位实现；同时剥离 `config/*.exports` 里 34 条无实现的导出符号（`IOUnifiedAddressTranslator` 17 条、`kpc_*` 14 条等） |
| `dsym-install-pythonpath.patch` | `tools/lldbmacros/core/collections.py` 遮蔽标准库 `collections`，python3.11+ 下 dSYM 的 lldbmacros 安装必挂；`PYTHONSAFEPATH=1` 隔离 sys.path（只影响调试脚本安装） |

用法：打上游 series 时，遇到本目录里有的名字，改用本目录的文件。

| 文件 | 上游为什么不适用 | 本版本做了什么 |
|---|---|---|
| `source-machine-layer.patch` | `osfmk/conf/files.arm64` 在 8796 只有 2 个 amcc 文件，`_amcc.c`/`_ctrr3.c` 是后来才有的 | 只给存在的那 2 行加 `apple_amcc` |
| `external-archive-dependencies.patch` | 8796 没有 `.unstripped.noctf` 目标，`XNU_EXTERNAL_KERNEL_ARCHIVES` 也不被引用 | 依赖挂到 `.unstripped`（8796 的对应目标） |
| `pgz-aligned-validation.patch` | 8796 里根本没有 `zone_id_require_aligned()` | 新增该函数（按 12377 语义，含 `pgz_decode`）并在 `zalloc.h` 声明 |
| `public-entitlements-header.patch` | 8796 没有 browser-engine 权益特性，`necp_client.c` 也没有那行 include | 只保留头文件里的 4 个常量定义 |
| `published-freezer-condition.patch` | **上游这条补丁在任何 12377 tag 上都打不上**（上下文行被写坏成 `(XNU_TARGET_OS_IOS && \|\|`） | 8796 里没有 `XNU_TARGET_OS_XR`，按同义的 `iOS \|\| watch` 引入 `FREEZE_ENABLED_DEFAULT` |
| `native-aes-personality.patch` | 8796 的 `gIOKernelConfigTables` 结尾是 `IOPanicPlatform`，没有 `IOExclaveProxy` 条目 | 同样的 5 段个性插在 `IOPanicPlatform` 之后 |
| `offline-owner-systemos-mount.patch` | `kern_exec.c` 的行号与上下文都变了；`init_envp` 的引入位置在 8796 不同 | 大块原样，签名与 `init_envp` 按 8796 的实际代码挂接 |
| `zzx-pmap-sync-64bit-pa.patch` | 8796 没有 `osfmk/arm64/sptm/` 目录 | 只保留 `osfmk/arm/pmap/pmap.c` 那一处 |
| `zzy-native-gpu-addon-mount.patch` | 前一版 exec 补丁把锚点上移了约 245 行 | 内容不变，`git apply -C1` 即可 |
| `zzy-staged-system-apps.patch` | 同上（并含 `zzyb-native-cryptex-os-view` 的改动，两条一起提交） | 内容不变，`git apply -C1` 即可 |

不在本目录、但同样需要特殊处理的：

- `apple-only-cpu-tunables.patch`：内容没问题，只是 `git apply` 比上游构建脚本里用的 `patch` 严，用
  `patch -p1 -F3` 能落。落完后 `start.s` 只多 5 行（两处 `#if defined(APPLE_ARM64_ARCH_FAMILY)` 包住 tunables）。
- `source-pthread-bootstrap.patch`：只是新建 `bsd/kern/source_pthread_bootstrap.c`，与上游文件逐字一致；
  该文件不进 `bsd/conf/files`，注册靠 libpthread 源码归档，缺归档时 `pthread_start` 无定义。

实测结论与逐条性质见 `docs/REBASE-8796.md`；这 10 条导出的是移植时每一笔提交的真实 diff（另有 3 条工具链/缺件补丁见上表），顺序与本目录无关，
按上游 series 顺序套用即可。
