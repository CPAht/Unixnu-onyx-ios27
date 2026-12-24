# prelink：20F75 的 kext 闭包 + 自编 8796 内核 → onyx-candidate-03

结论先说：**候选镜像已经产出，并且通过了十项可复算的结构审计；它没有被加载过，也没有证明结构体布局兼容。**
`loadable` / `runtime_qualified` / `instruction_relocation_complete` / `abi_qualified` 四个标志在
kit 的报告里仍然是 false，这是 kit 的设计；本文把"false 到底指什么"用可以复算的数字写清楚，而不是留一句"未知"。

    候选   builds/xnu-prelink/onyx-candidate-03.macho   47,149,056 B
           sha256 dbaa39437d77745fff097fcfa21a05b81eb7b43d82e3e37b760b0e49c0a9977f
    内核   builds/RELEASE_ARM64_BCM2837/mach.release.bcm2837   9,035,432 B
           sha256 fa5be247ab542493c1e01f25059d160b8ba476644cef1b1bd29cfb5d7da502bd
    kext   /tmp/rebase/kc-20F75.thin（20F75 的 kernelcache 抽 arm64，50,888,704 B）
           sha256 639c41b27f6f054ae3505e29968da989fc3733c47acda0dcdee8e7accfc4ed3a

候选版本沿革：01 对齐错了内核（见下节）；02 正确对齐但没有 early security initializer；
03 = 02 + `security-init` 补丁编进内核 + `_NativePrelinkEarlySecurityInit` 写进 AMFI 条目。
旧候选不留在目录里，不留一个不知道自己错在哪的文件。

## 这一轮先抓到的一个真错误：交付的内核不是 prelink 消费的那个内核

第一次审计候选时，A1 直接失败：报告里的 `native_sha256` 是 `17157c0f…`，而 `builds/` 里那枚内核是
`3a00d15a…`。继续查下去，两枚内核的导出表差别是决定性的：

    builds/ 旧快照（08:47）   nm -gU  没有 _kalloc_sparse_prelink_index_version
    构建目录（08:50 链接）    nm -gU  S  _kalloc_sparse_prelink_index_version

`kits/XnuPrelink` 判定"目标内核支持稀疏 prelink 索引"就是找这个导出；在旧快照上跑 prelink 会直接报
`Native kernel lacks sparse-prelink index ABI`。推荐做法（`config/Private.arm64.exports` 加符号）在
提交 `e3c6706` 里，但随后那次 make 的产物没有回填到 `builds/`，只有 `/tmp` 里的构建目录是新的。
所以 v1 清单描述的内核**从来就起不了 prelink 的作用**，而 `prelink` 那次运行恰恰是拿新产物算的，
两边错位了整整一轮。

处置：
- `builds/RELEASE_ARM64_BCM2837/` 每次重编都换成那次链接的结果，`MANIFEST.txt` 写清替换原因，`SHA256SUMS` 重算；
- `scripts/selfcheck.py` 的 `kernel-artifact` 现在自己走一遍导出表（`export_addresses()`），逐个断言
  prelink 需要的两个 ABI 标记存在**且值为 1**，这样"产物过期但看起来很干净"不会再静默通过；
- 候选随之重跑并改编号，旧文件删除。

顺带一个可复用的判断：**每个产物都要和它的消费者对齐哈希，而不是和"同一目录里看起来最新的东西"对齐。**

## prelink 到底做了什么（kit 的真实语义，读 `native_prelink.py` / `emit_prelink.py` 得出）

1. 从 20F75 的 `__PRELINK_INFO` 里取 239 条 module 条目，按 profile 的 31 个 roots 做闭包，得到
   **30 个组件**（其中 1 个 codeless：`com.apple.iokit.IOHIDEventDriver`，只有 IOKitPersonalities）
   加 **7 个 kernel interface**（`com.apple.kpi.*`）。
2. 组件的段按 `slide` 平移后塞进内核的 `__PRELINK_TEXT` / `__PLK_TEXT_EXEC` / `__PRELINK_DATA` /
   `__PLK_DATA_CONST` 四个池（尺寸照抄，地址 = 原缓存地址 + slide）。
3. `_PrelinkLinkKASLROffsets` 里的 65,319 个指针槽位全部重写：kernel 目标走
   `unique_kernel_binding()`（原名集合必须在本内核导出表里映射到**恰好一个**地址，否则直接抛错）；
   组件目标按 `slide` 平移。这就是 `abi_qualified` 唯一被机器验证过的部分。
4. 追加 `__PRELINK_INFO`（重写后的 metadata + 新的指针表 + `_PrelinkKCID`），在 `__PRELINK_TEXT` 尾部
   写 `__macho_list`（30 个组件加载地址，稀疏索引，`abi=1`），并在 Mach-O 头部的 padding 里扩出这段 section。
   若指定了 early security initializer，就只在这一个组件的 metadata 条目上写
   `_NativePrelinkEarlySecurityInit = 原地址 + slide`（kit 会拒绝来自输入 metadata 的初始化器）。
5. **一个可执行字节都不改**：所有 `__TEXT_EXEC` 内容必须与原件逐字节相同，否则 kit 抛
   `Original executable bytes changed`。

## 十项审计（`scripts/audit-prelink-onyx.py`，全部从字节重算）

| 检查 | 结果 | 实测 |
|---|---|---|
| A1 build identity | PASS | 候选里的内核 = `builds/` 那枚（`fa5be247…`），且与 `SHA256SUMS` 记录一致 |
| A2 geometry | PASS | 15 个映射段；四个池 = 原缓存地址 + slide、尺寸相同；`__PRELINK_TEXT` 0x3dd0000；`__PRELINK_INFO` 0x7934000（在最高原生段之上）；段间无重叠 |
| A3 sparse index | PASS | `__macho_list` 30 项，全部落在 `__PRELINK_TEXT` 内，内容与 metadata 的加载地址逐条相同（240 B） |
| A4 pointer table | PASS | 65,319 条槽位逐条回读：41,094 内核 + 24,225 组件（692 条跨组件），内核项按导出名重解析后与本内核地址一致 |
| A5 demands | PASS | 这些 kext 一共只认 **1,835 个**内核符号，**全部**能在这个自编内核里按名字唯一定位，0 缺失 |
| A6 interfaces | PASS | 7 个 `com.apple.kpi.*` 声明为 22.5.0，30 个组件提出的版本要求全部得到满足；45 条 kext 库依赖全在闭包内；镜像内 banner 是 `... 22.5.0 ... xnu-xnu-8796.121.2` |
| A7 extents | PASS | 119 个组件段（slide 后）与原生段零重叠 |
| A8 excused words | PASS | 142 个"非代码词"获豁免（Libm 123、corecrypto 16、AppleFSCompression 3），**0 个**落在代码边界 16 B 内 |
| A9 code | PASS | 从入口做递归下降走了 **101,286** 个码字：**0 条** 分支、**0 条** ADR/ADRP 落进内核私有段 |
| A10 early security initializer | PASS | AMFI：原地址 `0xfffffff005706c54` → 镜像内 `0xfffffff004706c54`，目标字 `0xd103c3ff`（`sub sp, sp, #0xf0`）与原件逐字节相同，落在 `__TEXT_EXEC`（r-x、不可写）内 |

A9 是"kext 会不会直接跳到内核代码/数据上"的答案：

    落在其他 kext 的段里      3,894   ← 同一 slide，跟着一起搬，天然有效
    落在池内                    25   ← 同上
    落在哪儿都没有              22   ← 数据岛被解码器误读，噪声
    落在内核私有段               0   ← 关键：一条都没有

也就是说，**这批 kext 与内核之间唯一的耦合面就是那 41,094 个指针槽位**，而它们已经被按名字重绑过。
（第一版 A9 曾报 148 条"分支出模块"，追下去全是内联数据被当成指令：例如 ASCII `"0710"` = `0x30373130`
解码成 `ADR`。改成"只信递归下降能走到的码字"之后噪声才消失——这条弯路记在这里，避免下一个人重踩。）

## early security init：那个地址是怎么来的，为什么不是猜的

`kits/XnuPrelink/patches/xnu-10063.141.1-security-init.patch` 已打进 8796 树（提交 `3230ba4`），
`OSKext::start()` 在 `startfunc()` 之后、`mac_late` 置位之前，若组件 metadata 带
`_NativePrelinkEarlySecurityInit`，就把控制权交给这个地址；前置条件是：`isPrelinked()`、
`AppleSecurityExtension == true`、地址 4 字节对齐、且落在该组件某个 `initprot == r-x`、`!maxprot & w`、
`vmsize >= 4` 的段内，否则 panic。同一提交把 ABI 标记 `_native_prelink_security_init_version = 1`
加进 `config/Private.arm64.exports`（kit 只认导出表里的名字，理由与稀疏索引标记完全相同）。

上游只写了 "points at the unmodified AppleMobileFileIntegrity `__TEXT_EXEC` address"，而 20F75 的
AMFI 是 strip 过的（模块 `nsyms = 0`，section `addr` 全 0），没有符号可查。于是按代码结构反推，
工具是 `scripts/find-early-security-init.py`（capstone 线性扫描 + 递归下降，输入分辨率为可复算的 JSON）：

1. 在 AMFI 的 `__TEXT_EXEC` 里认出 **stub 岛**：`adrp x16, page; ldr x16, [x16, #imm]; br x16`，
   共 **235 条**，其中 **208 条**能按本缓存自己的导出表解出内核符号名——这批 kext 调内核走的是
   stub，不是直接 `bl`（所以第一轮"找 `bl _mac_policy_register`"得到 0 个结果是方法错了，不是没有调用）。
2. `_mac_policy_register` 对应唯一一条 stub `0xfffffff00571b488`，全模块只有**一处**调用它：
   `0xfffffff005706fa4`。
3. 这处调用所在的函数：往前找 `bl` 目标里"递归下降能走到该调用点、且首条指令是 prologue"的那个，
   得到唯一解 `0xfffffff005706c54`（`sub sp, sp, #0xf0`），调用者是 `0x5706bd8` 与 `0x5707328`。
4. 语义确认（不是靠名字猜）：该函数先建 `mac_policy_conf`（`mpc_name` 指向 `0xfffffff004e2fa74`，
   读出来就是字符串 **"Apple Mobile File Integrity"**），填 ops 表，然后
   `mac_policy_register(conf, &handle, 0)`；`x0 != 0` 就跳到错误分支。函数体内另有
   `IOLockAlloc` / `IOLockLock` / `OSCompareAndSwapPtr` / `lck_grp_alloc_init` / `os_log_create` /
   `sysctl_register_oid` 这些 stub 调用。
5. 交叉验证：同一套推导在 **20H392（16.7.16）** 上落到 `0xfffffff005703c54`，与 20F75 的函数在
   `__TEXT_EXEC` 内的偏移完全相同（都是 **0x8c54**），调用点偏移也相同（`+0x8fa4`）。
   跨版本同位，说明解出来的是同一个函数，而不是某处巧合。

这仍然是**字节层证据**：`mac_policy_register` 从未在 onyx 上跑过。A10 只能保证"镜像里那个地址上
确实是原件里那个 prologue、且它就在 r-x 段内"，不能保证这个函数被重复调用时语义安全。

## 还没证明的，以及为什么不能在这里证明

- **结构体布局**。kext 与内核共享 `struct proc`、`kauth_cred`、`IOKit` 各类不透明结构；两边编译选项、
  头文件版本、`PUBLIC`/`PRIVATE` 可见性只要有一处不同，写进去的字段就会错位。这需要 DWARF 对 DWARF，
  而 Apple 发布的 kernelcache 没有 DWARF，这条路在离线状态下不存在。
- **只经指针可达的函数**。A9 从导出和段起点出发，覆盖 101,286 个码字；一个只被指针表引用、从不被
  分支到、也不导出的函数不在其中。要闭合这一类，需要完整 CFG + 指针表交叉验证，属于下一阶段。
- **early security init 的运行时语义**。地址、段属性、逐字节一致性都有证据；但"AMFI 在被 prelink
  提前 start 之后，再跑一次这个注册例程会发生什么"（重复 `mac_policy_register`、重复
  `sysctl_register_oid`）只有代码阅读结论：补丁按 8796 的形态忽略返回值，12377 的形态只记日志。
  这个必须在真机上看 `dmesg`/panic 才能定。
- **启动链**。候选是 `MH_EXECUTE`，不是能被 `fastboot boot` 直接吃的东西：还缺 iBoot 风格的
  镜像封装、设备树、以及 UEFI 侧把控制权交出来的那一步（`patches/uefi/0030..0033` 的显示常数已对着设备自己的 device tree 校正过、但一次都没编译，
  要用 `docs/DEVICE-FACTS.md` 里实测的 DSI/MDP 地址改）。

## 复算命令

    # 0) 反推 early security initializer（可对任意 thin kernelcache 跑，输出可复算 JSON）
    .venv/bin/python scripts/find-early-security-init.py /tmp/rebase/kc-20F75.thin \
        --json docs/inputs/early-security-init-20F75.json

    # 1) 重跑 prelink（消耗 builds/ 里的内核；initializer 默认取 profile 的 early_security_init）
    .venv/bin/python scripts/emit-prelink-onyx.py \
        --kernel builds/RELEASE_ARM64_BCM2837/mach.release.bcm2837 \
        --prelinked /tmp/rebase/kc-20F75.thin \
        --output builds/xnu-prelink/onyx-candidate-03.macho

    # 2) 十项结构审计（写 docs/inputs/prelink-audit.json，有 FAIL 就返回非零）
    .venv/bin/python scripts/audit-prelink-onyx.py

    # 3) 全项目自检（含 kernel-artifact 的两个 ABI 标记断言、prelink-candidate 的时效断言）
    .venv/bin/python scripts/selfcheck.py

负向测试记录（都试过，所以这些检查不是摆设）：
- 把候选里一条内核指针的目标 +0x10 后重跑审计 → A4 FAIL 并返回非零；把 `--kernel` 指向旧快照 → A1 FAIL。
- 用 `--early-security-init com.apple.driver.AppleMobileFileIntegrity=0xfffffff0056fe100`（段内但落在
  函数中间的地址）重跑 emit → A10 FAIL，理由是"目标字 `0xa9017bfd` 不是函数入口"（那是
  `stp x29, x30, [sp, #0x10]`，不是 pre-index 的入口帧）。
- 把报告里的 `slide` 改掉 0x1000 → A2/A3/A4/A10 一起 FAIL（A10 报"镜像里的字与原件不同"，即模块
  不再逐字节相同）。

## 下一步，按依赖顺序

1. 做「只经指针可达」的 CFG 闭合（导出 + 指针表目标双向锚定），把 A9 的覆盖面从 101,286 个码字扩到全量。
2. 把候选封成可 `fastboot boot` 的镜像。这一条卡在本仓库没有 Mu-Silicium / edk2 checkout：
   boot.img 的 `kernel` 段是 UEFI FD，`ramdisk` 段是 payload，而这两样都要先有固件树才能编出来；
   候选 03 是 `MH_EXECUTE`，本身不是 fastboot 能吃的格式。
3. 真机第一轮只看两件事：panic 有没有出现 `NativePrelink: ...` 字样（说明 initializer 被拒），以及
   AMFI 注册是否成功。纪律不变：只 `fastboot boot`、绝不 `flash`，每次绑自身 sha256，
   `Booting OKAY` 不算通过，屏亮不算证据。
