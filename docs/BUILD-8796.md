# 构建 xnu-8796.121.2：从"一行代码都编不了"到产出真内核

**结论先说：内核已经编出来了，`make all` 返回 0。**

```
mach.release.bcm2837            9,035,432 B  Mach-O 64-bit executable arm64  (NOUNDEFS|PIE)
mach.release.bcm2837.unstripped 14,407,088 B  45,143 条定义符号
sha256(stripped)   fa5be247ab542493c1e01f25059d160b8ba476644cef1b1bd29cfb5d7da502bd
sha256(unstripped) 32904d336405694dd18e7170845084964b1e56d5bb3a57a82c0a84b01fc9ab85
版本串  Darwin Kernel Version 22.5.0: Thu Dec 24 09:07:25 CST 2026;
        ht:xnu-xnu-8796.121.2/BUILD/obj/RELEASE_ARM64_BCM2837

> 2026-12-24 v3：上面这组数字是 09:07 那次链接的产物，也就是 prelink 实际消费、并带
> `--early-security-init` 跑出 candidate-03 的那枚内核。v3 与 v2 的唯一差别是打进
> `kits/XnuPrelink/patches/xnu-10063.141.1-security-init.patch`（提交 `3230ba4`）并把
> `_native_prelink_security_init_version = 1` 加进 `config/Private.arm64.exports`，因此
> `OSKext::start()` 多了一条「提前跑某个组件的策略注册例程」的路径。地址怎么推出来的、
> 以及它仍然没有被运行时验证这件事，写在 `docs/PRELINK-8796.md`。
>
> 历史：v2（08:50，9,035,376 B / 17157c0f…）是第一次能喂给 prelink 的产物；本文初版贴的是
> 08:47 的快照（9,035,328 B / 3a00d15a…），它缺 `_kalloc_sparse_prelink_index_version` 的导出，
> `kits/XnuPrelink` 会直接拒绝它。
段基址  __TEXT 0xfffffff007004000  __PRELINK_TEXT 0xfffffff004004000
```

产物在 `builds/RELEASE_ARM64_BCM2837/`，逐项实测值见同目录 `MANIFEST.txt`。

**但它还不能直接开机**，原因不是编译问题（见最后一节"这个产物到开机还差什么"）。

复现只需一条：`XNU_SRC=/tmp/rebase/xnu-xnu-8796.121.2 ./scripts/build-xnu-8796-macos.sh`。

---

## 起点：第 1 轮，`build_setup` 就死了

```
make SDKROOT=macosx ARCH_CONFIGS=ARM64 KERNEL_CONFIGS=RELEASE -j8     ->  exit 2，130 行
xcrun: error: unable to lookup item 'PlatformPath' ...
xcrun: error: unable to find utility "migcom", not a developer tool or in PATH
xcrun: error: unable to find utility "iig", not a developer tool or in PATH
make[5]: *** [_symbol_aliasing.h] Error 1
```

当时本机只有 Command Line Tools 和 macOS SDK，而 `migcom`、`iig` 在**第一个内核 C 文件
编译之前**就要用。云主机（4 核 / 7 GB / 可用 9.7 GB）也装不下从源码编 LLVM 的几十 GB，
所以两条上游路线都不通。

用户接管后给出桌面上那份 Xcode（`/Users/ht/Desktop/Xcode.app`）。它是裁剪/拼装副本：
`version.plist` 自称 26.2/17C52，内含 clang 17.0.0 1700.6.3.2，但 `xcodebuild`、`xcrun --sdk iphoneos`
都会抛 DVT assertion —— 所以**不能用它的驱动脚本，只能用它的裸文件**（`iig`、iPhoneOS SDK）。

## 第 2 轮：12 层，每层对应一个真实报错

按遇到顺序。改任何一处都可能退回上一个卡点，所以顺序本身是信息。

| # | 报错 | 真因 | 解法 |
|---|---|---|---|
| 1 | `xcrun: unable to find "migcom"` | `migcom` 其实在 CLT 的 `usr/libexec`，只是 `xcrun -find` 找不到 | 直接传 `MIGCOM=/Library/Developer/CommandLineTools/usr/libexec/migcom` |
| 2 | 同上，`iig` | `iig` 只在 Xcode 的 `XcodeDefault.xctoolchain/usr/bin` | 传 `IIG=<Xcode>/…/usr/bin/iig`（`MakeInc.cmd:198` 用 `ifeq ($(origin …),undefined)`，命令行可覆盖） |
| 3 | `_symbol_aliasing.h` 失败 | `bsd/sys/make_symbol_aliasing.sh` 要读 `$XNU_AVAILABILITY_PL` | codeload 取 `AvailabilityVersions-141.1`（仓库根自带 `availability.pl`），`chmod +x`，导出 `XNU_AVAILABILITY_PL` |
| 4 | `unknown argument: -enable-trivial-auto-var-init-zero-knowing-it-will-be-removed-from-clang` | LLVM 17 已删除该 flag，它在 `MakeInc.def:309` 的 `CFLAGS_GEN` 里 | 整串重写 `CFLAGS_GEN`，换成 `-ftrivial-auto-var-init=zero` |
| 5 | `-I <sdk>/usr/local/include/kernel` 不存在 | xnu 假定 iPhoneOS SDK 里有内核私有头 | codeload `libplatform-316.100.10`，在 `/tmp/rebase/fakeroot` 铺出 fakeroot 内核 SDK，传 `KERNEL_SDKROOT` |
| 6 | `EXTERNAL_HEADERS/stdatomic.h` 报 `_Atomic` 需 C11 | 内核不用 `-std=gnu11` | `CFLAGS_GEN` 加 `-Wno-pre-c11-compat`。**不能加 `-std=gnu11`**：`CFLAGS_GEN` 也被 C++ 目标用，会报 `'-std=gnu11' not allowed with 'C++'` |
| 7 | `os/firehose_buffer_private.h` 找不到 | 该头在 libdispatch 里，`LD_KERNEL_ARCHIVES` 还要 `libfirehose_kernel.a` | codeload `libdispatch-1325.120.2`，`unifdef` 出 kernel 版头，编 `src/firehose/firehose_buffer.c` 成静态库，`LD_KERNEL_ARCHIVES=-Wl,-force_load` 注入 |
| 8 | `-force_load $(KDKROOT)/…/libVMAPPLE.os.RELEASE.a` 找不到 | `MACHINE_CONFIGS=VMAPPLE` 要 KDK | 改 `BCM2837`（xnu 自带通用 arm64 bring-up 板型，不依赖 KDK） |
| 9 | `status.c` 一片 undeclared（`MANIPULATE_SIGNED_THREAD_STATE`、`pmap_sign_user_ptr`、`jop_pid`） | `ARCH_CONFIGS=ARM64` 默认把 `ARCH_STRING_FOR_CURRENT_MACHINE_CONFIG` 设成 `arm64e`，打开 ptrauth 分支而 BCM2837 没有 `HAS_APPLE_PAC` | 显式 `ARCH_STRING_FOR_CURRENT_MACHINE_CONFIG=arm64`（还要清 `BUILD/obj/RELEASE_ARM64_BCM2837`） |
| 10 | `vm_compressor_backing_store.c` 里 `VM_MAX_SWAP_FILE_SWAP_ENABLED_NUM` 等宏不存在 | `SDKROOT=macosx` 让 `XNU_TARGET_OS_OSX=1`，iOS 专属宏消失 | 换成 iPhoneOS 平台：`SDKROOT=<Xcode>/…/iPhoneOS.sdk PLATFORM=iPhoneOS SDKVERSION=16.5`（该 SDK 34 MB 是唯一完整体，`iPhoneOS26.2.sdk`/`MacOSX26.2.sdk` 都是 0 B 空壳）。**这一步之后 24.9 万行一次性编过，直接进链接** |
| 11 | 链接 Undefined：`_kpc_*` 14 条 | 公开 `xnu-8796.121.2` 的 `osfmk/conf/files.arm64:94` 引用 `osfmk/arm64/kpc.c`，但 8796.101.5/.121.2/.141.3 **三个 tag 都没有该文件**（8792/8020/7195 也没有）；同时 `pcb.c`、`kern_ktrace.c`、`sched_prim.c`、`ast.c`、`kern_kpc.c` 无条件调用 `kperf_*`/`kpc_*`，所以 KPC 关不掉 | 自写 `osfmk/arm64/kpc.c` 占位实现（`kpc_supported=FALSE`、所有类为空、读写返回 `KERN_NOT_SUPPORTED`），文件头写明"不是 Apple 原文件"并列出上述证据 → `patches/xnu-8796/public-drop-gaps.patch` |
| 12 | 链接 Undefined：`IOUnifiedAddressTranslator` 17 条、`nvme_ppl_get_desc`、`pmap_cs_configuration`、`pmap_iommu_*`、`sart_get_desc`、`t6/8*art_*` 等 | `config/Private.arm64.exports` 等导出表列了公开 drop 里根本没有实现的符号（`IOUnifiedAddressTranslator` 在 8796 与 12377 都无源文件） | 从 `config/*.exports` 剥离 34 条（`.orig` 备份未入库），删 `all-kpi.exp`/`all-alias.exp` 让其重生成 → 同一个补丁 |
| 13 | `mach.release.bcm2837.dSYM/…/lldbmacros/core/__init__.py` Error 1：`attempted relative import with no known parent package` | 链接成功后 config 阶段把 `tools/lldbmacros` 拷进 dSYM，其中 `core/collections.py` 遮蔽标准库 `collections`，python 3.14 解开 `functools` 时命中它 | 语法检查前加 `PYTHONSAFEPATH=1`，一次修好 `core/__init__.py`、`core/caching.py`、`usertaskdebugging/gdbserver.py` 三条 → `patches/xnu-8796/dsym-install-pythonpath.patch` |

第 13 层修完，`make all` **exit=0**。

## 第 2 轮还顺手补的两处源码级不兼容（第 1 轮就发现，一直在用）

`patches/xnu-8796/toolchain-clang17-iig26.patch`（69 行，提交 `c9d2448`）：

- `bsd/sys/uio_internal.h`：`uio_stackbuf_t` 原来是 `char __attribute__((aligned(N)))` 数组，
  clang 17 不再允许"元素大小不是对齐倍数"的数组，改成 aligned struct。
- `iokit/IOKit/IORPC.h` + `iokit/Kernel/IOUserServer.cpp`：Xcode 26 的 `iig` 按 12377 ABI
  生成代码要读 `IORPCMessage *kernelContent`，8796 头里没有，补字段并在唯一构造点赋值。

## 这个产物到开机还差什么（诚实边界）

1. **prelink 集合是空的。** `MACHINE_CONFIGS=BCM2837` 没有 prelink roots，所以
   `__PRELINK_TEXT`/`__PRELINK_INFO`/`__PLK_*` 八个段 `vmsize` 全为 0。iOS 16 启动需要出厂
   `kernelcache.release.iphone10b`（20F75）里那 753 个 prelinked kext 被 prelink 进这些段
   （IOHIDFamily 2.0.0、IOGPUFamily 65.40.15、IOMobileGraphicsFamily 343.0.0 …）。
   这是下一阶段的主活。
2. **没有 IMG4 包装、没有启动镜像。** 现在只有一个裸 Mach-O。
3. **KPC/KPERF 是空转的**：`kpc_supported=FALSE`。SM8735 本无 Apple PMU，这里只是让调用链成立。
4. **没有 CTF 调试段**：桌面这份 Xcode 缺 `ctfconvert`/`ctfmerge`，`DO_CTFMERGE` 自动降为 0。
   不影响启动，影响内核调试。
5. **一次都没启动过。** 本文不声称"能开机"。判定开机要到设备侧，且屏是 DSI，
   "有没有画面"不能单独当证据。

## 上游方案的对照（供复核）

`UniXNU/scripts/build-xnu-4k-baseline.sh` 走的是 Linux 自建工具链：`scripts/linux/setup-toolchain.py`
钉 LLVM commit `58c46bae2118…`（带 `llvm-xnu-builtin-type.patch`，xnu 的 `kalloc_type` 靠
`__builtin_xnu_type_*`）、cctools-port `1030.6.3-ld64-956.6`、`bootstrap_cmds-138` 的 mig、`iig-port`、
lzfse，最终 `SDKROOT=iphoneos MACHINE_CONFIGS=BCM2837 ARM64_LINK_ADDR=0xfffffff007004000
ARM64_PLKSEG_ADDR=0xfffffff004004000 BUILD_LTO=0 BOUND_CHECKS=0`。本机这条 macOS 路线用的
变量组合与它一致，只是把 `SDKROOT=iphoneos` 实体化成桌面 Xcode 里那份真 SDK、把缺的文件补上
（fakeroot 内核 SDK、firehose 静态库、`osfmk/arm64/kpc.c`、导出表）。
