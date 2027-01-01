# onyx 板级文件完整性审计清单（hakios-onyx Issue #2 教训移植）

日期: 2027-01-01。背景: defixoff/hakios-onyx-16.5 Issue #2 的具体失败模式——
`.gitignore` 里第二条 `/devices/*` 重复条目排在 `!/devices/onyx/**` **之后**，
把 onyx 的 U-Boot `board/`、`dts/`、`drivers/`、`prebuilt/device-tree.dtb`
静默忽略，`make u-boot DEVICE=onyx` 无法构建（CONFIG_DEFAULT_DEVICE_TREE
`qcom/sm8735-onyx` 指向不存在的文件）；修复 = 706cc69（调 .gitignore 顺序 +
补 `devices/onyx/u-boot/files/{board,dts,drivers}`、`install.env`、
`prebuilt/device-tree.dtb`）。metroid（同 SM8735 SoC，Nothing Phone 3）设备仓
自带完整 `u-boot/files/{board,dts,drivers}`，是结构对照基准。

输出格式: 检查项 / 当前状态 / 修复动作 / 验证命令。

## ① .gitignore pattern 顺序

| 检查项 | 当前状态 | 修复动作 | 验证命令 |
|---|---|---|---|
| 根与 devices/onyx/ 下所有 .gitignore 的宽泛条目是否先于否定规则匹配 | 待查（每次提交板级文件后必查） | 若 `/devices/*`（或 `devices/onyx/u-boot/files/*` 等宽泛行）出现在对应 `!/…` 之后，**删除重复宽泛行**（hakios 修法），不要靠调换顺序（仍有维护陷阱） | `git check-ignore -v <每个板级文件路径>`——期望 `not ignored`；任何输出非空即命中忽略规则 |
| 负向规则是否真的落在最后 | 待查 | 审计 `grep -n "devices" .gitignore` 输出的顺序：宽泛 deny 必须在对应 `!` 否则之前出现（git 后者优先级更高） | `git ls-files devices/onyx | wc -l`（Hakios 教训：哪怕 check-ignore 全绿也要抽查 ls-files，被忽略的文件根本不在索引里） |
| 深层 .gitignore 意外命中（u-boot 子树自带 ignore） | 待查 | pinned 上游树的 .gitignore 会随 copy 带入，逐个过一遍 | `git ls-files -o -i --exclude-standard devices/ | head` |

## ② CONFIG_* 引用路径存在性

| 检查项 | 当前状态 | 修复动作 | 验证命令 |
|---|---|---|---|
| `CONFIG_DEFAULT_DEVICE_TREE`（hakios_onyx_defconfig 用 `qcom/sm8735-onyx`）指向的 dts 存在于 u-boot/files/dts/ 或 pinned hakios-uefi 内 | 待查 | 缺则补 `u-boot/files/dts/qcom/sm8735-onyx.dts`（可从 onyx live FDT 的板级节点重建骨架） | `for d in $(grep -rhoP 'CONFIG_DEFAULT_DEVICE_TREE="\K[^"]+' devices/onyx/u-boot/files/configs/); do test -f devices/onyx/u-boot/files/dts/$d.dts || test -f uefi/u-boot/files/dts/$d.dts || echo "MISSING $d"; done` |
| `CONFIG_ENV_DEFAULT_ENV_TEXT_FILE`（`board/qualcomm/hakios-onyx.env`） | 待查 | 缺则从 metroid 同路径结构拷骨架、改 onyx 值 | 同上模式，替换变量名 |
| defconfig 头注释设备名正确（hakios Issue #2 附带发现：从 metroid 拷来后仍写 Nothing Phone 3） | 待查 | 复制板级文件后统一 grep 改名 | `grep -rn "Nothing\|metroid" devices/onyx/`（期望只出现在明确标注"来源 metroid"的注释里） |
| UniXNU/Mu-Silicium 侧同类引用（onyx 主线）：onyx.dsc/ONYX_FDT_HANDOFF 用的 FDT 路径、dts/onyx-bringup.dts 的 /include/ 目标 | 已实（payload 构建里 dtc -i soc/dts dts/onyx-bringup.dts 每次都编译通过） | 每次改动后保持编译验证 | `dtc -@ -I dts -O dtb -i soc/dts -o /tmp/onyx-check.dtb dts/onyx-bringup.dts` |

## ③ prebuilt/device-tree.dtb 与 merged dtb 重建

| 检查项 | 当前状态 | 修复动作 | 验证命令 |
|---|---|---|---|
| prebuilt/ 是否已有 device-tree.dtb | onyx 主线无 prebuilt/（hakios 分支才有该布局）；主线用 live FDT | hakios 布局下从 stock 固件重建后提交；提交物必须记录来源与 sha256 | `ls -la devices/onyx/prebuilt/` |
| 最小重建命令（无 magisk 环境时） | — | 见下方命令块 | `dtc -I dtb -O dts device-tree.dtb > /dev/null`（能反编译=结构完好） |
| live 短路（当前最快） | 已验证可用 | `adb shell su -c 'cat /sys/firmware/fdt' > prebuilt/device-tree.dtb`——这就是 evidence/fdt.dtb 的来源，绕过 vendor_boot/dtbo 重建 | `fdtdump prebuilt/device-tree.dtb | head -20` |

最小重建命令块（从 stock 镜像，不依赖 root）:

```sh
# bootimg.py 是 UniXNU 自带工具（scripts/unixnu/bootimg.py），无需 magiskboot
python3 scripts/unixnu/bootimg.py unpack --image vendor_boot.img --out /tmp/vb
# kernel 之外的 dtb/dtbo 资产:
adb pull /vendor/dlkm/lib/modules/dtbo.img 2>/dev/null   # 或解 vendor_boot
dtc -@ -O dtb -o /tmp/merged.dtb /tmp/vb/dtb.dts          # 先反编译基树
fdtoverlay -i /tmp/merged.dtb -o device-tree.dtb -/ /tmp/vb/dtbo/*.dtbo
# onyx (qcom) 的板选择由 cmdline 的 bootconfig / dtbo index 决定，
# 用 abootctl/fastboot getvar current-slot + /proc/cmdline 的 androidboot.bootconfig 确认 overlay 组
```

## ④ 对照 metroid u-boot/files/ 目录树

| metroid 子树 | onyx（hakios 布局）现状 | 修复动作 | 验证命令 |
|---|---|---|---|
| `u-boot/files/board/`（SoC/board C 源） | 待查（Issue #2 修复后应有） | 缺则从 metroid 同名目录结构移植，逐文件按 onyx 硬件差异改写 | `diff <(cd metroid && find devices/*/u-boot/files/board -type f | sort) <(find devices/onyx/u-boot/files/board -type f | sort)` |
| `u-boot/files/dts/` | 待查 | 缺则补 sm8735-onyx.dts + qcom/ include 树 | 同上 |
| `u-boot/files/drivers/` | 待查 | 缺则按 defconfig 引用的 CONFIG_*_FILE 补 | 同上 |
| `u-boot/install.env` | 待查（706cc69 已补） | 缺则补 | `cat devices/onyx/u-boot/install.env` |
| `prebuilt/mkbootimg.py` + `device-tree.dtb` | 待查 | 见 ③ | 同上 |
| defconfig 与 pinned hakios-uefi 修订一致性 | 待查 | `tools/hakios-device.py sync` 后核对 `uefi/u-boot/build.sh onyx` 全绿 | `uefi/u-boot/apply.sh onyx && uefi/u-boot/build.sh onyx` |

## ⑤ 把审计固化为门禁

把 ①②④ 的验证命令收进 `scripts/pre-push-check.py`（新增
`check_board_files()`）：

1. 对 `devices/onyx/`（或本仓对应板级目录）下每个 `*.c/*.dts/*.dtsi/*.dtb/*.env`
   跑 `git check-ignore`，命中即 fail；
2. 解析 defconfig 内所有 `CONFIG_*_FILE / CONFIG_DEFAULT_DEVICE_TREE /
   CONFIG_ENV_DEFAULT_ENV_TEXT_FILE` 值，逐一 `test -f`；
3. `git ls-files` 计数与工作树实际文件计数比对（防止静默忽略复发）。

> 注: onyx 主线（UniXNU + Mu-Silicium，RAM-only fastboot boot）没有 U-Boot
> 步骤，本清单的 ①②③④ 中带 u-boot 的行只在 hakios-onyx 分支或未来引入
> U-Boot 路线时生效；主线适用行是 ① 的 .gitignore 顺序检查、② 的最后一行、
> ③ 的 live 短路，以及 ⑤ 的门禁模式本身。
