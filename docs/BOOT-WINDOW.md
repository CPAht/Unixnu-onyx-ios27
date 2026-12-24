# 启动窗口：22 段实测 DRAM 为什么只能写一段进 DTS

> 状态：主机侧已完成（ADT 生成 + 校验 + 自检），**未编译固件、未上机、未启动任何镜像**。
> 复算入口：`scripts/adt_handoff.py`、`scripts/selfcheck.py`（`device-facts` / `platform-identity` / `adt-handoff`）。

## 1. 设备说的是什么

`/proc/device-tree/memory` 在跑着的手机上（Android 15，OS4.0.3.1.XOLCN，kernel 6.6.118）是一个
`device_type = "memory"` 的节点，`reg` 里有 **22 段**，其中一段长度为 0：

```
total 15.2345 GiB / count 22（非零 21 段）
最大的连续段：0xA_00000000 + 0x2_00000000 = 8.000 GiB，1 GiB 对齐
次大：0x8_C0000000 + 0x1_40000000 = 5.000 GiB
再次：0x8_80000000 + 0x2F6FD000 = 0.741 GiB
其余 18 段都在 1 GiB 以下（最小的 0xB000 = 44 KiB）
```

16 GB 的颗粒只报 15.2345 GiB，差的那些是 bootloader 自己 carveout 掉的，所以这份列表是**固件视角**的可用
内存，正好是 Darwin 要拿来建物理映射的东西。

## 2. 框架只接受一段

`../UniXNU/scripts/unixnu/devicetree.py` 的 `generate()`（生成 payload 的 `kernel.macho.adt`）：

```python
memory = [entry for entry in root.children if entry.strings('device_type') == ['memory'] and entry.enabled()]
if len(memory) != 1 or len(registers(memory[0])) != 1:
    raise Error('ADT handoff requires one contiguous DRAM range')
dram_base, dram_size = registers(memory[0])[0]
```

再往下 `/chosen` 里写的就是 `dram-base` / `dram-size` 一对 64 位值——iOS 16 的 arm boot args 也只有一对。
这不是可以绕的实现细节：**多段 DRAM 在 ADT 里没有表达方式**。

上游对同类机型的选择写在 `docs/zh/devices/`：

- `luming-infinityex-rsxq.md`：实测树是多段 XPU 分割，所以**挑高地址那一整段连续窗口**，并把低位 2 GiB 的
  另一种形状记录下来；
- `oneplus13t.md`：实测 0x980000000 + 0x180000000，DarwinBoot 再按自己的分配把 `chosen` 的
  `dram-base`/`dram-size` 改写成实际值；
- `alioth.md` / `nx769j.md`：本来就只有一段，`payload.dram_size` 与 `/memory` 同值。

也就是说：DTS 写**一段**，是这套框架的既定做法，不是我们为省事。

## 3. 选哪一段

选中 **`0xA_00000000` + `0x2_00000000`（8 GiB，1 GiB 对齐）**，理由按重要性排：

1. **它是实测里唯一一段真能放内核的连续窗口**（8 GiB）；第二大的 0xC0000000 段只有 5 GiB。
2. **1 GiB 对齐**。低位那些段里最大的 `0xE3720000 + 0x17CE0000` 只有 372 MiB，而且既不 2 MiB 也不 1 GiB 对齐
   （`0xE3720000 % 0x200000 != 0`），拿它当启动窗口等于先跟 pmap 的对齐要求打架。
3. **高地址窗口有先例**（oneplus13t 用 `0x980000000`），DarwinBoot 反正会把 `chosen` 改写成自己的分配。

同时**明确不声称**两件事：

- 不声称 iOS 16 能在这个窗口上开机——payload 的内存交接在这台手机上从未跑过，这是"先试这个"，不是"验证过"；
- 不声称被 carveout 掉的那些段不能用——它们只是不是启动窗口。

21 段非零窗口**一个都没丢**：`docs/inputs/device-facts.json` 原样保存，`scripts/selfcheck.py` 的
`device-facts` 项每次都从那份 dump 重算，并要求 DTS 里那一段必须是"实测窗口里最大的那一段"——
这样"为什么是这段"就不是一句自觉，而是可复算的断言。

## 4. DarwinBoot 给内核多少

`payload.adt.owned_memory_size = 0x100000000`（4 GiB），是 8 GiB 窗口的一半：

- 约束是 256 MiB–16 GiB、2 MiB 步进，且不能超过 ADT 的 DRAM（`selfcheck` 的 `platform-identity` 会拒绝越界）；
- 4 GiB 是真实 4 GB iPhone 的内存量，内核在这个形状上见过世面；
- 剩下的 4 GiB 留给固件与加载器自己。

这是**第一次尝试的数字，不是测量**。真机上如果 `DarwinBoot` 报找不到足够的连续内存、或内核起来后
`zone` 大小明显不对，先改的是这个值，不是 DTS 窗口。

## 5. 顺带修的进制陷阱

`board.toml` 的 `payload.adt.chip_id` 原来是 `"32789"`。生成器用 `int(str(...), 16)` 读它，于是它一直是
`0x32789 = 206729`，而 iPhone10,6 的 `ApChipID` 是 `0x8015 = 32789`——**没有任何地方会报错**，只是 AKS 看到
另一个身份。现在写成 `"8015"`，并且 `platform-identity` 与 `adt_handoff.py` 都会拿 profile 里的
`ipsw.chip_id` 去比，改回十进制会当场 FAIL。

## 6. 复算

```sh
# 生成并校验（真机种子只以 sha256 记录；--simulate 用固定常数种子，结果是模拟不是启动件）
.venv/bin/python scripts/adt_handoff.py --simulate
.venv/bin/python scripts/adt_handoff.py --unique-chip-id 0x<16 位十六进制>

# 自检里的三项
.venv/bin/python scripts/selfcheck.py        # device-facts / platform-identity / adt-handoff
```

负向测试（都实测跑过，还原后恢复）：

| 改动 | 期望 |
|---|---|
| DTS 里写两段窗口 | `FAIL device-facts: memory: the DTS declares 2 windows; the ADT takes one` |
| 换成一个实测没有的窗口 | `FAIL device-facts: DTS window 0x900000000+0x200000000 is not one of the 21 measured windows` |
| 用实测里第二大（不是最大）的窗口 | `FAIL device-facts: ... is not the largest measured window 0xA00000000+0x200000000` |
| `chip_id` 写回十进制 | `FAIL platform-identity: chip_id '32789' = 0x32789 vs the profile's 0x8015 (decimal spelling read as hex)` |
| `dram_size` 改小 | `FAIL the generator refused this board: payload.dram_size differs from the hardware DTS` |
| `owned_memory_size` 撑到 16 GiB | `FAIL DarwinBoot window 0x400000000 exceeds the ADT DRAM 0x200000000` |

## 7. 这份记录不覆盖什么

- **没编译过固件**：仓库里没有 Mu-Silicium / edk2 checkout，也没有任何 `.fd`，所以 `patches/uefi/` 的 33 条补丁
  仍然只是源码级改动；
- **没做出 boot.img**：`unixnu release` 的 build/pack 需要 firmware 树；ADT 是唯一能在主机上单独做完的启动件；
- **没上机**：`unique_chip_id` 仍是 `required`，`chip_id` 的真实性要等 AKS 结果；
- 其他 20 段窗口将来怎么用（平台专家逐个注册、还是留作 carveout 可见）**没有设计**，这里只保证它们没被丢掉。
