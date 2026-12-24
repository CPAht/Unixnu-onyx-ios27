#!/bin/bash
# 用 macOS 上现成的 Xcode / CommandLineTools 在本地构建 xnu-8796.121.2（iOS 16.5.1 对应内核代数）的
# RELEASE arm64 内核，不依赖 KDK、不依赖 Linux 交叉工具链。
#
# 这套命令是逐层试出来的，每一层都对应一个真实报错，改任何一处都可能退回上一个卡点：
#   1) migcom / iig：CLT 里有 migcom（usr/libexec），iig 只在 Xcode 的 XcodeDefault.xctoolchain 里
#      -> 命令行覆盖 MIGCOM / IIG（MakeInc.cmd 用 ifeq ($(origin ...),undefined) 判断）
#   2) _symbol_aliasing.h：bsd/sys/make_symbol_aliasing.sh 读 $XNU_AVAILABILITY_PL，
#      AvailabilityVersions 仓库根目录自带 availability.pl
#   3) CFLAGS_GEN 里 -enable-trivial-auto-var-init-zero-knowing-it-will-be-removed-from-clang
#      在 LLVM 17 已删除 -> 用自带 -ftrivial-auto-var-init=zero 重写整个 CFLAGS_GEN
#   4) -I <sdk>/usr/local/include/kernel 不存在：需要 UnivXNU 那套 fakeroot 内核 SDK
#      -> KERNEL_SDKROOT 指到 fakeroot（libplatform 的 os/platform/exclavekit + libkern）
#   5) os/firehose_buffer_private.h 在 libdispatch 里，libfirehose_kernel.a 也要自己编
#      -> build_firehose()，产物放 fakeroot/usr/local/lib/kernel，链接用 -force_load 注入
#   6) MACHINE_CONFIGS=VMAPPLE 会 -force_load $(KDKROOT)/.../libVMAPPLE.os.RELEASE.a（需要 KDK）
#      -> 换 BCM2837（xnu 自带的通用 arm64 bring-up 板型，不依赖 KDK）
#   7) clang 17 / iig(Xcode 26) 与 8796 源码的两处真实不兼容 -> patches/xnu-8796/toolchain-clang17-iig26.patch
#      （uio_stackbuf_t 的 aligned char 数组、IORPC 缺 kernelContent）
#   8) ARCH_CONFIGS=ARM64 默认把 ARCH_STRING 设成 arm64e，会打开 ptrauth 分支但 BCM2837 没有
#      HAS_APPLE_PAC，status.c 直接编译失败 -> 显式 ARCH_STRING_FOR_CURRENT_MACHINE_CONFIG=arm64
#   9) 公开的 xnu-8796.121.2 缺少 osfmk/arm64/kpc.c，而 files.arm64:94 仍在引用它，且 pcb.c/kern_ktrace.c/
#      sched_prim.c/ast.c/kern_kpc.c 无条件调用 kperf_*/kpc_*（KPC 关不掉，关掉会连锁报 undeclared）
#      -> 不是关选项，是补一个 kpc_supported=FALSE 的占位实现
#      -> patches/xnu-8796/public-drop-gaps.patch
#  10) config/*.exports 列了 34 条公开 drop 里根本不存在的符号（IOUnifiedAddressTranslator 17 条、
#      kpc_* 14 条等），链接必然 Undefined -> public-drop-gaps.patch 一并剥离
#  11) SDKROOT=macosx 会让 XNU_TARGET_OS_OSX=1，导致 vm_compressor_backing_store.c 里
#      VM_MAX_SWAP_FILE_SWAP_ENABLED_NUM 等宏不存在 -> 必须用 iPhoneOS.platform 里的 SDK
#  12) 链接完成后 config_all 阶段会把 tools/lldbmacros 拷进 dSYM，其中的 core/collections.py 会遮蔽
#      标准库 collections，python3.11+ 下必然 ImportError -> PYTHONSAFEPATH=1（只影响调试脚本安装）
#      -> patches/xnu-8796/dsym-install-pythonpath.patch
#  13) 桌面这份 Xcode 缺 ctfconvert/ctfmerge，DO_CTFMERGE 自动降为 0，CTF 调试信息不进内核（不影响启动）
#
# 用法：XNU_SRC=/path/to/xnu-8796.121.2 ./scripts/build-xnu-8796-macos.sh
set -euo pipefail

XNU_SRC=${XNU_SRC:-/tmp/rebase/xnu-xnu-8796.121.2}
CACHE=${XNU_CACHE:-/tmp/rebase}
FAKEROOT=${FAKEROOT:-$CACHE/fakeroot}
JOBS=${JOBS:-8}
XCODE_TOOLCHAIN=${XCODE_TOOLCHAIN:-/Users/ht/Desktop/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain}
CLT=${CLT:-/Library/Developer/CommandLineTools}
SDK=${SDK:-$CLT/SDKs/MacOSX.sdk}

test -d "$XNU_SRC" || { echo "缺少 XNU 源码树: $XNU_SRC"; exit 1; }
test -x "$CLT/usr/libexec/migcom" || { echo "CLT 缺 migcom"; exit 1; }
test -x "$XCODE_TOOLCHAIN/usr/bin/iig" || { echo "Xcode 缺 iig"; exit 1; }
test -x "$CACHE/AvailabilityVersions/availability.pl" || { echo "缺 availability.pl"; exit 1; }

export XNU_AVAILABILITY_PL=$CACHE/AvailabilityVersions/availability.pl

build_firehose() {
	# libdispatch 的 kernel 侧 firehose 缓冲，xnu 只编 header 不编实现（LD_KERNEL_ARCHIVES 里有 -lfirehose_kernel）
	local LD=$CACHE/ld
	test -d "$LD" || { echo "缺少 libdispatch 源码: $LD"; exit 1; }
	mkdir -p "$FAKEROOT/usr/local/include/os" "$FAKEROOT/usr/local/include/kernel/os" \
	         "$FAKEROOT/usr/local/lib/kernel" "$CACHE/firehose-obj"
	cp "$LD/os/firehose_buffer_private.h" "$LD/os/firehose_server_private.h" "$FAKEROOT/usr/local/include/os/"
	unifdef -DKERNEL=1 -DOS_FIREHOSE_SPI=1 -DOS_VOUCHER_ACTIVITY_SPI_TYPES=1 -UOS_VOUCHER_ACTIVITY_SPI \
	  -o "$FAKEROOT/usr/local/include/kernel/os/firehose_buffer_private.h" \
	  "$LD/os/firehose_buffer_private.h" || [ $? -eq 1 ]
	cp "$FAKEROOT/usr/local/include/kernel/os/firehose_buffer_private.h" \
	   "$FAKEROOT/usr/local/include/os/firehose_buffer_private.h"
	local E=$XNU_SRC/BUILD/obj/EXPORT_HDRS
	"$CLT/usr/bin/clang" -target arm64-apple-ios16.5 -std=gnu11 -Os -g -mkernel -nostdinc -Wno-packed \
	  -DKERNEL=1 -DDISPATCH_USE_DTRACE=0 -DOS_ATOMIC_CONFIG_MEMORY_ORDER_DEPENDENCY=1 \
	  -DOS_ATOMIC_CONFIG_STARVATION_FREE_ONLY=0 \
	  -I"$LD" -I"$FAKEROOT/System/Library/Frameworks/Kernel.framework/Versions/A/PrivateHeaders" \
	  -I"$FAKEROOT/usr/local/include" -I"$XNU_SRC/EXTERNAL_HEADERS" \
	  -I"$E/libkern" -I"$E/libkern/firehose" -I"$E/bsd" -I"$E/osfmk" -I"$E/iokit" -I"$E/pexpert" -I"$E/san" \
	  -I"$SDK/usr/include" \
	  -c "$LD/src/firehose/firehose_buffer.c" -o "$CACHE/firehose-obj/firehose_buffer.o"
	"$CLT/usr/bin/libtool" -static -o "$FAKEROOT/usr/local/lib/kernel/libfirehose_kernel.a" \
	  "$CACHE/firehose-obj/firehose_buffer.o"
	echo "libfirehose_kernel.a: $(ls -l "$FAKEROOT/usr/local/lib/kernel/libfirehose_kernel.a" | awk '{print $5}') bytes"
}

# EXPORT_HDRS 要先存在（firehose 编译要 include xnu 导出头），再编 firehose，然后正式 make
build_firehose

cd "$XNU_SRC"

# iPhoneOS 平台的 SDK 来自桌面这份 Xcode（MacOSX26.2.sdk / iPhoneOS26.2.sdk 都是 0 字节空壳，只有
# iPhoneOS.sdk 是完整的 34 MB，含 usr/include）。PLATFORM/SDKVERSION 必须一起给，否则 MakeInc.cmd
# 会退回 macOS 语义，XNU_TARGET_OS_OSX=1 让一堆 iOS 专属宏消失。
# 注意：iOS SDK 在 Xcode.app/Contents/Developer/Platforms 下，不在 toolchain 旁边；
# 用 $XCODE_TOOLCHAIN/../Platforms 会拼出 Toolchains/Platforms 这种不存在的路径，这里按 Xcode.app 反推。
XCODE_DEVELOPER=${XCODE_DEVELOPER:-$(cd "$XCODE_TOOLCHAIN/../.." && pwd)}
IOS_SDK=${IOS_SDK:-$XCODE_DEVELOPER/Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk}
test -d "$IOS_SDK/usr/include" || { echo "iPhoneOS SDK 不完整: $IOS_SDK"; exit 1; }

make SDKROOT="$IOS_SDK" SDKROOT_RESOLVED="$IOS_SDK" PLATFORM=iPhoneOS SDKVERSION=16.5 \
	KERNEL_SDKROOT="$FAKEROOT" \
	ARCH_CONFIGS=ARM64 ARCH_STRING_FOR_CURRENT_MACHINE_CONFIG=arm64 MACHINE_CONFIGS=BCM2837 KERNEL_CONFIGS=RELEASE \
	ARM64_LINK_ADDR=0xfffffff007004000 ARM64_PLKSEG_ADDR=0xfffffff004004000 \
	BUILD_LTO=0 BOUND_CHECKS=0 BUILD_WERROR=0 \
	MIGCOM="$CLT/usr/libexec/migcom" IIG="$XCODE_TOOLCHAIN/usr/bin/iig" \
	LD_KERNEL_ARCHIVES="-Wl,-force_load,$FAKEROOT/usr/local/lib/kernel/libfirehose_kernel.a" \
	XNU_EXTERNAL_KERNEL_ARCHIVES="$FAKEROOT/usr/local/lib/kernel/libfirehose_kernel.a" \
	'CFLAGS_GEN=-g -nostdinc -ferror-limit=10000 -fno-builtin -fno-common -ftrivial-auto-var-init=zero -fsigned-bitfields -fmerge-all-constants -fno-c++-static-destructors -Wno-pre-c11-compat $(OTHER_CFLAGS)' \
	-j"$JOBS"

echo
MACH=$XNU_SRC/BUILD/obj/RELEASE_ARM64_BCM2837/mach.release.bcm2837
echo "构建产物："
ls -l "$MACH" "$MACH.unstripped"
/usr/bin/file "$MACH"
shasum -a 256 "$MACH"
echo "自检：段基址应为 __TEXT=0xfffffff007004000 / __PRELINK_TEXT=0xfffffff004004000"
/Library/Developer/CommandLineTools/usr/bin/otool -l "$MACH" | grep -E 'segname __(TEXT|PRELINK_TEXT)$' -A1 | grep vmaddr
