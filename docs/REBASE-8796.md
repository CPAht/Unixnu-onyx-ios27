# 把 56 条补丁落到 8796 上

这份文件回答一个问题：**上游那套写在 `xnu-12377` 上的 arch 补丁序列，落到 iOS 16 的
8796 上，到底能走多远。** 答案是实测出来的，不是估的。

复算：`scripts/try-series.sh`（严格 `git apply`、顺序、每条成功后提交）、
`scripts/series-report.py`（单条对干净树分类）、原始表 `docs/inputs/series-8796.json`。

## 第一个坏消息：`xnu-8796.122.5` 苹果没有发布

profile 里 pin 的是 `8796.122.5`，那是 20F75 内核 banner 里的**真实**版本号。但
apple-oss-distributions 的 tag 只有：

```
xnu-8796.101.5      xnu-8796.121.2      xnu-8796.141.3
```

`api.github.com/.../git/refs/tags/xnu-8796.122.5` → **404**。也就是说
`feeds.py` 按 `xnu-<version>` 拼出来的 ref 拉不到东西，`unixnu` 在这一步就会停。

本轮用来做实测的基线是 **`xnu-8796.121.2`**：同属 121 分支，与 122.5 只差三个
minor 修订，是"最接近的真实源码"。另一个可选是 `141.3`（8796 的最后一条，对应
16.7.x）；如果你把目标改成手上那份 16.7.16 的 IPSW，141.3 才是对的基线，这一点
**没有替你决定**。

处置：profile 的 `xnu_version = "8796.122.5"` 保持不变——它是实测值，不是构建参数。
构建要么等苹果发布该 tag，要么用 `local.toml` 把 xnu 源指到本地 121.2 树
（`local.toml.example` 里给了写法）。

## 结果：56 条里 44 条严格干净，45 条能落，11 条要动手

| 类别 | 条数 | 含义 |
|---|---|---|
| 严格 `git apply` 通过 | **44** | 上游怎么用就怎么用，无需改动 |
| 仅 GNU patch 通过（无 fuzz/offset） | +1（`apple-only-cpu-tunables`） | 内容没问题，差异在空白/行尾，`git apply` 更严 |
| 单 hunk 真冲突 | **10** | 上下文变了，要按 8796 的实际代码重写那一 hunk |
| 路径分代冲突 | **1**（`zzx-pmap-sync-64bit-pa`） | 补丁指向 `osfmk/arm64/sptm/pmap/pmap.c`，8796 里没有这个分层 |

44/56 是很高的比例——比"全部要重写"的预期好得多，也比"直接能用"差一截。真正卡住
构建的是那 11 条，不是 56 条。

## 11 条要动手的，具体卡在哪

「上下文仍在」= 补丁期望的那几行在 8796 里还在，只是邻居变了，改起来是分钟级；
「上下文已不存在」= 那段代码被苹果改过，得先读懂新代码再重写补丁语义。

| # | 补丁 | 文件 | 性质 |
|---|---|---|---|
| 1 | `apple-only-cpu-tunables` | `osfmk/arm64/start.s` | 内容可落，`git apply` 因空白拒绝 |
| 6 | `external-archive-dependencies` | `makedefs/MakeInc.kernel` | 上下文仍在（144 行） |
| 17 | `native-aes-personality` | `iokit/KernelConfigTables.cpp` | 上下文已不存在 |
| 41 | `offline-owner-systemos-mount` | `bsd/kern/kern_exec.c` | 7 hunk 中 1 个被拒，上下文已不存在 |
| 44 | `pgz-aligned-validation` | `osfmk/kern/zalloc.c` | 上下文仍在（6039/6072 行） |
| 45 | `public-entitlements-header` | `EXTERNAL_HEADERS/CoreEntitlements/CoreEntitlements.h` | 上下文仍在（5 行） |
| 46 | `published-freezer-condition` | `bsd/kern/kern_memorystatus_freeze.c` | 上下文已不存在 |
| 48 | `source-machine-layer` | `config/MASTER` | 上下文仍在（321 行） |
| 52 | `zzx-pmap-sync-64bit-pa` | `osfmk/arm/pmap/pmap.c` | SPTM 分层不存在；87.96 的 pmap 还是 arm/pmap |
| 53 | `zzy-native-gpu-addon-mount` | `bsd/kern/kern_exec.c` | 上下文已不存在 |
| 54 | `zzy-staged-system-apps` | `bsd/kern/kern_exec.c` | 上下文已不存在 |
| 55 | `zzyb-native-cryptex-os-view` | `bsd/kern/kern_exec.c` | 上下文已不存在 |

**4 条集中在 `bsd/kern/kern_exec.c`**，这是本轮最有信息量的发现：iOS 16.4 之后苹果
重写了 exec / AMFI 这一段，上游那批补丁是照着 10063 的 exec 路径写的。这四条不是
"改几个字符"，得把 8796 的 exec 流程读一遍再决定补丁挂在哪。**这是这块工作真正的
成本所在**，不是补丁数量。

`zzx-pmap-sync-64bit-pa` 另外说明一件事：上游 10063 已经有 SPTM 分层
（`osfmk/arm64/sptm/pmap/`），8796 还在 `osfmk/arm/pmap/`。所以凡是"按 SPTM 路径写"
的补丁，在 8796 上都要改路径 + 可能改语义。

## 还没做也不能假装做了的

- **没有编译。** "补丁能 apply" 与 "内核能 build" 是两件事，中间还差工具链
  （clang、cctools、SDK、AvailabilityVersions）、`makdefs` 配置和一堆 kext 的
  依赖解析。本轮一次构建都没跑。
- **没有 boot。** 老规矩：没有任何镜像在本机启动过，`Booting OKAY` 也不算通过。
- **121.2 不是 122.5。** 实测基线差三个 minor 修订，可能影响 1–2 个 hunk 的上下文。
- `patches/xnu/` 里另有 59 个通用补丁和 2 条 prelink 补丁没在这轮测；它们同样写在
  12377 上，需要单独跑一遍同样的表。

## 下一步的顺序（按依赖）

1. 先修 5 条"上下文仍在"的（#6、#44、#45、#48、#1），因为它们成本最低且能立刻
   把序列推到 49/56。
2. 读 8796 的 `bsd/kern/kern_exec.c`，把 #41、#53、#54、#55 这四条重挂到新流程上。
   这是整块工作的瓶颈。
3. #52 改到 `osfmk/arm/pmap/pmap.c`，#17、#46 按新代码重写语义。
4. 序列全绿之后才谈 `unixnu` 构建；构建之前先把 `local.toml` 的 xnu 本地覆盖定下来，
   否则 feeds 会在 404 上停住。


---

# 第二次实测：56 条全部落地（2026-12-24）

第一次量出「44 严格 / +1 GNU / 11 需改」之后，逐条把 11 条修掉了，现在 **56 / 56 在
`xnu-8796.121.2` 上全部落地**，每条成功应用即为一个提交（`783846b` 之后共 56 笔）。
替代版补丁存进 `patches/xnu-8796/`（10 个文件 + README 说明每条为什么改）。

| 条 | 补丁 | 落到 8796 的手法 | 性质 |
|---|---|---|---|
| 1 | `apple-only-cpu-tunables` | 用 `patch -F3`（`git apply` 对尾随空白更严） | 只加 5 行 `#if APPLE_ARM64_ARCH_FAMILY` |
| 6 | `external-archive-dependencies` | 依赖挂到 `.unstripped` | 8796 无 `.unstripped.noctf` |
| 17 | `native-aes-personality` | 5 段个性插到 `IOPanicPlatform` 之后 | 8796 无 `IOExclaveProxy` 条目 |
| 41 | `offline-owner-systemos-mount` | 大块原样 + 签名/`init_envp` 按 8796 挂 | exec 代际差异 |
| 44 | `pgz-aligned-validation` | **新增** `zone_id_require_aligned()` | 8796 里该函数不存在 |
| 45 | `published-freezer-condition` | 按 `iOS \|\| watch` 引入 `FREEZE_ENABLED_DEFAULT` | 见下方"死补丁" |
| 46 | `public-entitlements-header` | 只留头文件 4 个常量 | 8796 无该特性 |
| 48 | `source-machine-layer` | 只给存在的 2 行 amcc 加 `apple_amcc` | 后加的文件 8796 没有 |
| 52 | `zzx-pmap-sync-64bit-pa` | 只留 `osfmk/arm/pmap/pmap.c` | 8796 无 SPTM 目录 |
| 53 | `zzy-native-gpu-addon-mount` | `git apply -C1` | 锚点上移 ~245 行 |
| 54 | `zzy-staged-system-apps` | `git apply -C1` | 同上 |
| 55 | `zzyb-native-cryptex-os-view` | `git apply -C1` | 同上 |
| — | `source-pthread-bootstrap` | 新文件，与上游逐字一致 | 注册靠 libpthread 源码归档 |

## 两条比"打不上"更值得记的发现

**一、`published-freezer-condition.patch` 是一条死补丁。** 它的删除行写的是
`#if (XNU_TARGET_OS_IOS && || XNU_TARGET_OS_WATCH`，而苹果 12377 的每个 tag 里都是
`#if (XNU_TARGET_OS_IOS && !XNU_TARGET_OS_XR) || XNU_TARGET_OS_WATCH`。逐 tag 验过
`12377.1.9` / `.81.4` / `.101.15` / `.121.6`，四个都不是补丁写的样子 —— 也就是说这条
补丁**在它自己的目标版本上也打不上**，是笔误，不是代际问题。

**二、第一次那 44 条"apply 成功"里，有编译不过的。** `offline-pgz-alignment-probe`
第 39 条调用 `zone_id_require_aligned()`，可 8796 只有 `zone_id_require()`，那个名字是
后来才有的。它照样 apply 成功，因为补丁加的是新代码，没人检查被调函数在不在。同一类
问题还有 `init_envp`：`offline-owner-systemos-mount` 被拒之后，后面那条 `xnu-native-air-init`
的补丁引用了 `init_envp`，于是树上出现一个"用了但没定义"的变量。

修法分别是补上函数（`pgz-aligned-validation` 的 8796 版）和补上声明（`init_envp` 那一行
随 `offline-owner-systemos-mount` 一起进来）。**这类错误只有真编译才会成批暴露**，
所以下一步必须是构建，不是继续数补丁。

## 仍然成立的限制

- **没有编译、没有 boot。** 这一轮同样一次内核都没编出来，构建卡在工具链上，卡点写在
  `docs/BUILD-8796.md`。
- `121.2` 不是 `122.5`；差三个 minor 修订。
- `patches/xnu/` 的 59 个通用补丁与 2 条 prelink 补丁仍未测。
