# 出厂镜像实测事实（onyx / Redmi Turbo 4 Pro）

本文件里的每个数字都由仓库内的脚本从**你自己下载的出厂包**读出，没有从兄弟机型（SM8550/SM8750）推断，也没有沿用打包脚本的默认值。

复现命令：

```sh
python3 scripts/inspect-stock-images.py \
  ~/Downloads/onyx_images_OS4.0.4.0.XOLCNXM_17.0/images \
  --json docs/inputs/stock-images.json
```

输入（本机 `~/Downloads` 中已存在，不入库）：

| 包 | 版本 | 用途 |
|---|---|---|
| `onyx_images_OS4.0.4.0.XOLCNXM_17.0` | OS4.0.4.0.XOLCNXM（国行） | boot/init_boot/vendor_boot/dtbo/super、分区表、firmware 分区 |
| `onyx_global_images_OS4.0.2.0.XOLMIXM_17.0` | OS4.0.2.0.XOLMIXM（国际） | 交叉核对 boot 头与 dtbo 布局 |
| `iPhone10,3,iPhone10,6_16.5.1_20F75_Restore.ipsw` | iOS 16.5.1 | userland / kernelcache / DeviceTree / trust cache |

## boot.img（OS4.0.4.0.XOLCNXM）

| 字段 | 值 | 含义 |
|---|---|---|
| magic | `ANDROID!` | 标准 Android boot image |
| header_version | **4** | 头部长度 1584 B，扩展区在 1580 B 处 |
| kernel_size | 36,801,024 | 内核段长度 |
| ramdisk_size | 0 | 无 ramdisk（通用 ramdisk 在 init_boot） |
| cmdline | 空 | Mi OS 不在此传参 |
| kernel 段首个非零字节 | +2512（0x9D0） | 前面是打包器填充 |
| kernel 载荷类型 | **PE32+ / machine 0xAA64** | `MZ` + `PE\0\0`，arm64 PE 映像，不是裸 Linux Image |

**这条对移植的影响**：`kernel_compression = "none"` 只说对了一半。出厂内核段本身就是一整个 PE 映像，并且前面有 0x9D0 字节的私有前缀。打包 UniXNU 的 `UNXNFAT1` payload 时不能假设“内核段 = ARM64 Image 起始”，否则 `text_offset` 字段读到的是填充而不是内核头（见下）。

## arm64 Image 头与 `text_offset`

`text_offset` 位于裸 arm64 Image 的 offset 8，onyx 的 ABL 会把它**加到跳转地址上**。实测结论（与基线记录一致，且本次由出厂镜像复核）：

- 出厂 `boot_a` 的该字段为 `0`；
- 基线打包器输出里是 `0xa7100000`（firmware base）；
- 该值非 0 时 CPU 被送到 RAM 末尾之外 → fastboot 回 `Booting OKAY`，实际不执行，板子退回 fastboot。

因此本仓库保留 `scripts/make-menu-image.py` 在打包后**强制清零**该字段并把原值写进 `boot.json` 的做法。任何“OKAY 了但没画面”的观察都必须先核对这一条。

## dtbo.img

| 字段 | 值 |
|---|---|
| magic | `0xd7b7ab1e`（有效） |
| total_size | 440,541 |
| header_size / entry_size | 32 / 32 |
| dt_entry_count | 1 |
| page_size | 4096 |

**影响**：这块板子的 DTBO **只有一个 DTB 条目**。没有“多条目按 board id 选一份”的余地，固件要用的 DTB 必须本身就用 dtbo 里的那一份（或从 `/proc/device-tree` 取实机树），不能指望 ABL 帮你挑一个。

## 两个包之间的差异（检验抓到的）

| | `OS4.0.4.0.XOLCNXM`（国行） | `OS4.0.2.0.XOLMIXM`（国际） |
|---|---|---|
| dtbo total_size | 440,541 | **440,332** |
| dtbo entry_count | 1 | 1 |
| boot 头 / 内核载荷 | v4 / PE32+ AA64 | v4 / PE32+ AA64 |

dtbo 内容不同（相差 209 字节）说明两版的 DTBO 覆盖有差异。**不要混用**：做面板/时钟改动时以你实际刷的包为准，仓库里也按包各存一份记录。

## DeviceTree 不是 FDT

`Firmware/all_flash/DeviceTree.d22ap.im4p` 解出来后（186,040 B）开头是 `15 00 00 00`，不是 `d00dfeed`——它是 iBoot 自己的属性表格式，不是扁平设备树。`scripts/im4p.py` 只负责把它原样解出来；渲染 ADT 用的 `product-id` 等值还需要一个属性表解析器（待做，见 `docs/IOS16-PROFILE.md` 第 4 节第 7 条）。

## 其它镜像

| 镜像 | 事实 |
|---|---|
| `init_boot.img` | header v4，kernel_size 0，ramdisk 2,588,412 B，`+2512` 处为 `0x184C2102`（LZ4 legacy 帧） |
| `vendor_boot.img` | magic `VNDRBOOT`（vendor_boot v4，头部布局与 boot 不同，本脚本只报告不解析） |
| `super.img` | 10,634,684,824 B（动态分区，system/vendor/product 都在里面） |
| `boot.img` 文件大小 | 100,663,296 B（96 MiB 分区尺寸，不是内核长度） |
| `misc.txt` | `device=onyx`、`build_number=OS4.0.4.0.XOLCNXM`、`userdata_version=20261114.0000.00` |

## 待补的实测项（不要猜）

- `boot.img` 内核段前面那 0x9D0 字节的内容与来源（ABL 是否需要它，还是纯填充）——需要对照 `abl.elf` 的解析逻辑或做一次“只改该前缀”的 A/B 试验。
- MDSS 真实基址：基线记录里 `0x0AE00000` 已因 SError 复位被证伪，应从实机 Android 的 `/proc/device-tree/soc/mdss@*/reg` 读，不要从 SM8550 抄。
- 面板 `nt37801 amoled cmd mode dsi csot`（DSI command mode + 自刷新）意味着“固件不写屏也可能保持 ABL 最后一帧”，任何“灰屏/蓝屏”都不能单独当作 boot 失败证据。
