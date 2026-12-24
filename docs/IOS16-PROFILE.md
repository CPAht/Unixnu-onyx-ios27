# iOS 16.5.1 profile：为什么它不是一个开关

目标：让 onyx 在 UniXNU 框架下引导 **iOS 16.5.1（20F75，Darwin 22 / XNU 8796）**，而不是上游现成的 iPadOS 17.7.11 / 26.5.2 / 27.0.1。

## 1. 上游有的和没有的

| | 上游 profile | iOS 16 需要 |
|---|---|---|
| XNU | 10063.141.1（17.7.11）、12377（26/27） | **8796.x.y** 全套（源码 pin、patch 序列、prelink） |
| Darwin | 23.6.0 / 26 / 27 | **22.5.0** |
| arch patch 序列 | `profiles/arch/arm64/patches/xnu/series` 共 **56 条**，写在 12377 上 | 逐条 rebase 到 8796 |
| `patches/xnu/` | **59 个**通用补丁 | 同上 |
| OS 层序列 | `xnu-10063.141.1-security-init.patch`、`-sparse-index.patch`、`zzz-boot-progress.patch` | 8796 版本 |
| ABI | `IOHIDFamily-2031.120.4` 等（17.x） | 16.5.1 kernelcache 里的 kext 版本号 |
| userland | iPad7,1 / iPadOS | iPhone10,6（d22ap）iOS 16.5.1 IPSW |

结论直说：**iOS 16 = XNU 少了一代**，不是 `--os ios-16` 能切过去的。本 profile 把“能从你本机 IPSW 实测出来的部分”全部填成真值，把“必须靠构建/实机才能得到的部分”留成 `REQUIRED_`，让构建在这些值填好之前**失败而不是静默跑偏**。

## 2. 为什么选 iPhone10,6（A11 / T8015）

1. A11 的内核是**纯 arm64**，不是 arm64e。本树 `profiles/arch/arm64`（4 KiB 或 16 KiB 页表）才有意义；A12 及以后要 `profiles/arch/arm64e` 加 `docs/porting/arm64e.md` 那套工作。
2. 20F75 里 iPhone10,3 与 iPhone10,6 共用 `ApChipID 0x8015`，靠 `ApBoardID` 区分（`0x06` = d22ap，`0x0E` = d221ap）。profile 钉的是 `d22ap` / board_id 6。
3. 你本机已有 `iPhone10,3,iPhone10,6_16.5.1_20F75_Restore.ipsw`，userland 与 trust cache 不需要另外找。

## 3. 已填好的真值（来自 IPSW，可复算）

```sh
python3 scripts/read-ipsw-inputs.py ~/Downloads/iPhone10,3,iPhone10,6_16.5.1_20F75_Restore.ipsw \
  --device-class d22ap --json inputs/ios16-ipsw.json
```

| 项 | 值 |
|---|---|
| `kernelcache.release.iphone10b` | 18,180,996 B，sha256 `76dcad51…1039db02` |
| `DeviceTree.d22ap.im4p` | 33,694 B，sha256 `51e7e42b…2a4853` |
| `StaticTrustCache`（096-04088-082） | sha256 `4cc45f38…1a3e71bc` |
| `Cryptex1,SystemTrustCache`（096-04666-083） | sha256 `a6be7b4d…5fffde05` |
| `Cryptex1,SystemOS`（096-04666-083.dmg） | 2,745,171,968 B，sha256 `52f6f7d2…cd9b2aa0` |
| `Cryptex1,AppOS`（096-03536-088.dmg） | sha256 `b3956191…719ae41a` |
| chip_id / board_id | 32789 (0x8015) / 6 |
| MinimumSystemPartition | 5368 MiB |

这些值已写进 `profiles/os/ios-16.5.1-20F75/profile.toml`。

## 3.5 内核身份是实测出来的（并且推翻了我最初的假设）

第一版 profile 里我按发布表推测写的是 `8792` / Darwin `22.6.0`。把 20F75 的 kernelcache 解出来之后，真实身份是：

```
Darwin Kernel Version 22.5.0: Thu Jun  8 17:15:05 PDT 2023;
root:xnu-8796.122.5~1/RELEASE_ARM64_T8015
```

也就是说 **iOS 16.4 之后内核已经走 8796 分支**，`8792` 只覆盖 16.0–16.3.x。这条差别不是命名问题：8792 与 8796 的 prelink 段、`early_security_init`、sparse index 都不同，如果我按 8792 去 rebase，56 条补丁会在错误的内核上“看起来能 apply”。

复现方式（本机、离线、只用 macOS 自带能力 + 一个纯 Python 解码器）：

```sh
python3 scripts/im4p.py extract ~/Downloads/iPhone10,3,iPhone10,6_16.5.1_20F75_Restore.ipsw \
    kernelcache.release.iphone10b /tmp/kc.d22
python3 scripts/read-xnu-facts.py ~/Downloads/iPhone10,3,iPhone10,6_16.5.1_20F75_Restore.ipsw \
    --json inputs/ios16-xnu.json
```

`im4p.py` 解 IM4P 容器，LZFSE 走 macOS `libcompression`（ctypes）或 `lzfse` 模块；`read-xnu-facts.py` 从 `__PRELINK_INFO` 段读出 753 个 prelinked kext 的 `CFBundleIdentifier` / `CFBundleVersion` 对。

### 3.6 实测的 ABI（已写进 profile）

| Family | 20F75 实测 | 上游 17.7.11 的值 | 差距 |
|---|---|---|---|
| IOHIDFamily | **2.0.0** | 2031.120.4 | 主版本都变了，vtable 完全不同 |
| IOGPUFamily | **65.40.15** | 1.0.0 | — |
| IOMobileGraphicsFamily | **343.0.0** | 11.23.1 | — |
| apfs（参考） | 2142.122.2 | — | — |
| sandbox（参考） | 300.0 | — | — |

`IOStorageFamily` / `IOSurface` / `corecrypto` 在 prelinked 列表里没有独立条目（以 KPI 伪扩展或别的方式参与链接），所以 profile 的 `abi` 只钉三个真正会被原生驱动调用的 Family。

## 4. 还缺的 9 个 `REQUIRED_`（加一个空列表），以及怎么补

按这个顺序补，前面的决定后面的：

1. **`xnu_revision`**（`xnu_version` 已实测填成 `8796.122.5`）：在抓到源码的 checkout 里 `git rev-parse refs/tags/xnu-8796.122.5`，把 40 位 commit 填进去，**不要 pin 分支**。
2. **`driverkit_tag` / `trustcache_tag`**：8796 同代的 DriverKit 与 trust cache 源标签。上游的 `xnu-10063.121.3` / `xnu-8796.101.5` 属于 17.7.11，不能沿用。
3. **`abi`**：从 16.5.1 的 prelinked kext 读 `IOGPUFamily` / `IOHIDFamily` / `IOMobileGraphicsFamily` 的 `CFBundleVersion`，写成 `Family-version`。写错不是编译错误，是运行期 vtable 错位。
4. **`ipsw.url`**：20F75 的下载地址或本地路径（别把 IPSW 提交进仓库）。
5. **`kernel.prelink.kernel` / `slide` / `early_security_init` / `roots`**：`kits/XnuPrelink/emit_prelink.py` 对 8796 构建产物跑一遍得到；`roots` 现在是 17.7.11 的列表**照抄的起点**，必须重新导出——少一个 kext 不会报错，只会少链接。
6. **`payload.text_fixups`**：对 16.5.1 的 dyld shared cache 重新取偏移与指令对。
7. **`adt.product.bytes.product-id`**：20 字节的 MGGetProductType，取自实机 d22ap 的 DeviceTree。
8. **`root.os_volume_uuid`**：OS 镜像建好后的 APFS 卷 UUID。

补完之后 `scripts/install-os-profile.py` 会把 profile 装进 `../UniXNU/profiles/os/`，再走 `unixnu defconfig`。

## 5. 已验证到什么程度

不是只有文件摆着，跑过上游工具：

```sh
python3 scripts/install-os-profile.py                 # 装进 ../UniXNU/profiles/os/
cd ../UniXNU
./unixnu defconfig onyx_ios16_defconfig -D ../UniXNU-onyx-ios16   # 通过，产出 .config
./unixnu status -D ../UniXNU-onyx-ios16                            # 通过，profile 层被选中
python3 ../UniXNU/scripts/porting-record.py check --device ../UniXNU-onyx-ios16   # 14 个 area 通过
```

`unixnu status` 的实际输出里能看到：

- `profile os  …/UniXNU/profiles/os/ios-16.5.1-20F75` —— 新 profile 被真正选中，不是被忽略；
- 输出路径 `out/onyx/ios-16.5.1-20F75/onyx_ios16/` —— 与 17.7.11 的目录互不覆盖；
- `refer xnu  git pinned REQUIRED_XNU` —— 这一行显示的是 **commit** 而不是 ref：`feeds.py` 用 `"xnu-" + xnu_version` 组 ref，用 `xnu_revision` 做 commit，所以 commit 还是 `REQUIRED_` 时这里显示 `REQUIRED_XNU`。`xnu_version` 只填数字部分（`8796.122.5`），不要自带 `xnu-` 前缀；
- `patch xnu-12377 base` —— 版本化的补丁目录是按内核代别命名的。

最后一条引出下面这个容易被忽略的结构限制。

### 5.1 版本化补丁目录

上游把与内核版本强绑定的补丁放在按代命名的目录里：本树只有 `patches/xnu-12377/`，SoC 仓（如 `UniXNU-sm8550-common`）里同样是 `soc:patches/xnu-12377/series`。也就是说：

- **`sm8735` SoC 仓必须提供 `patches/xnu-8796/series`**，否则 iOS 16 的 SoC 层补丁没有落脚处；
- 设备仓自己的 `patches/xnu/series`（本仓库这份）只放与代别无关的板级补丁。

这不是改个字符串能绕过的，是本仓库 `docs/PORT-PLAN.md` 第 1 步要先落 SoC 仓的原因之一。

## 6. 真正的工程量：patch 序列 rebase

这是本移植的主要成本，也是唯一没法“填几个值”绕过去的部分：

- `profiles/arch/arm64/patches/xnu/series`：**56 条**，全部写在 XNU 12377 上。
- `patches/xnu/*.patch`：**59 个**。
- OS 层：2 条 prelink 补丁 + 1 条 boot 进度补丁。

做法建议（按成本从低到高）：

1. 先把 XNU 8796 拉下来单独编译通过（`CONFIG_XNU_ARM_DT_PLATFORM` + `ArmCpu`），确认 arch 层里**哪些补丁是必需的**而不是 26/27 特有的性能/统计补丁。上游 56 条里有相当比例是 `*-report`、`*-stats` 一类，8796 上大概率整条不需要。
2. 剩下的按 `git apply --3way` 逐条过，冲突就地重写；每过一条留一条“为什么保留”的记录，写进 `porting.toml` 的 `ios16-profile` area。
3. prelink 两件（`security-init`、`sparse-index`）在 8796 上是**必须重做**的：它们改的是内核启动早期与 prelink 段索引，和版本强相关。

## 7. 参考物：HakiOS 的 starlte（iOS 16.5）

UniXNU 设备目录里 `starlte`（Galaxy S9，Exynos 9810）标注为 “HakiOS, iOS 16.5 on XNU; **not built on the UniXNU tree**”。它证明 iOS 16.5 这条路在真机上走得通，但它不是本树的构建，**不能**把它的镜像或补丁直接搬过来（这正是 `cross-device-kernel-driver-port-adapt-per-device` 那条经验说的坑：只借逻辑，按本机重编）。它能提供的是：16.5 上哪些 kext 能跑、哪些 ABI 缺口需要兜。

## 8. 风险清单

- **驱动全缺**：本仓库的 `[components]` 只有 `ArmDTPlatform`/`ArmCpu`/`SoftwareAES`/`XnuPrelink`/`DarwinBoot`。UFS、显示、触摸、GPU、Wi-Fi **一个都没有**，iOS 16 也一样跑不到桌面。iOS 16 的 userland 对 GPU/Wi-Fi 的依赖不比 17 轻。
- **屏是 command mode 自刷新**：不写屏也可能保持上一帧，“有/没画面”不能当唯一判据，必须配时间轴或日志通道（见 `docs/PORT-PLAN.md` 第 3 步）。
- **`chip_id = 32789` 是本次改的**：基线钉的是 `207`。这个值决定 userland 看到的 AKS 身份，上机前必须核对，不要把 AKS 结果当证据。
- **不可复现构建**：同一份源码两次构建的 FD 有字节差异（基线记录为各模块 16 字节的 RSDS CodeView 签名）。任何结论都要绑具体 FD 的 sha256。
