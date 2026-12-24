# onyx × iOS 16 移植计划（按 UniXNU 八步）

本文件把上游 `unixnu.com/porting/steps` 的八步落到 onyx 上：每步给出**当前状态**、**本仓库里对应的文件**、**下一步要量什么**。状态措辞只写到有证据的程度。

## 0. 基线从哪来

本仓库不是从空白模板开始：它以社区仓库 `Firef1yfly/UniXNU-onyx`（BSD-2-Clause-Patent，见 `NOTICE`）为基线整体带入，保留了它已经把 onyx 固件推到的位置——`OnyxPreBootDxe` 能在 `SimpleFbDxe` 之后启动 `UniXNU.efi`，菜单跑起来但屏幕不可见，板子在约 53 s 后复位回 Android。**这段工作没有被重做，也没有被当作已验证**。本仓库在其上做的唯一结构性改动是：目标 OS 从 `ipados-17.7.11-21H461` 换成 `ios-16.5.1-20F75`，并补齐该 profile 能实测的输入。

## 1. 收集设备输入 —— 状态：完成（2026-12-23 实机只读）

实机读回的东西全在 `docs/DEVICE-FACTS.md` 与 `inputs/device-facts/20261223T231855Z/facts.json`：
DRAM 21 个非零窗口（从 `0x81300000` 起、越过 4 GiB，共 15.235 GiB）、MDP `0xAE00000`、
**DSI0 `0xAE94000`**、DSI0 PHY `0xAE95000`、DISP_CC `0xAF0F000`、面板
`o10u_42_02_0a_dsc_vid`（**video mode**，1280×2772@120，DSC 10bpc/8bpp）、
UFS 4.1、触摸是 Novatek SPI、Wi-Fi/BT 是 WCN7750 走 PCIe。

下面这段是历史记录，其中面板型号与"command mode"的说法已被实机推翻，保留是为了标出改过什么：

已有：SoC SM8735、8 核布局、UFS、面板 `nt37801 amoled cmd mode dsi csot`（DSI command mode）、`mdss_mdp@ae00000` 等，均在 `dts/onyx.dts`（37 k 行，来自出厂 DT）与 `soc/dts/sm8735.dtsi` 里。

本次新增实测（`docs/STOCK-IMAGE-FACTS.md`）：boot 头 v4、内核段是 PE32+ AA64 且前面有 0x9D0 字节前缀、dtbo 只有 1 个 DTB 条目、`text_offset` 必须为 0。

上面这轮 adb 采集已经做完：`scripts/collect-device-facts.sh` → `scripts/dt2dts.py` →
`scripts/read-device-facts.py`。21 个非零窗口原样留在 `facts.json`，但 **DTS 里只写一段**：
上游 ADT 生成器只接受一段连续 DRAM，所以 memory 节点是实测里最大的那段
`0xA_00000000 + 0x2_00000000`（8 GiB，1 GiB 对齐），`payload.dram_size` 与
`payload.adt.owned_memory_size`（4 GiB）跟着钉住。取舍、备选与六条负向测试见
`docs/BOOT-WINDOW.md`；`scripts/selfcheck.py` 的 `device-facts` / `platform-identity` /
`adt-handoff` 三项每次重算。

**仍缺**：固件基线选 655 还是 681、CPU0 的真实 MPIDR、regulator 拓扑细节、UFS LUN 与 iOS
分区的对应关系。这些要么得看 UEFI 侧，要么得先定分区方案。

## 2. 选择共享支持 —— 状态：SoC 层是本地草稿

`feeds.toml` 里 `sm8735` 是 `local = "soc"`，即 `soc/` 目录是跟着设备仓库走的开发用桩（`soc.toml` + `sm8735.dtsi` + 空的 `sm8735.config` + 空 patch 序列），**没有公开的 SM8735 平台仓**。同代可参考的是设备目录里的 `luming`（Xiaomi Civi 5 Pro，SM8735，2 个来源），但那是别人的移植，只能看逻辑。

OS 层：`profiles/os/ios-16.5.1-20F75` 是本仓库新增的（上游只有 17.7.11/26.5.2/27.0.1/macOS 27.3）。

下一步：把 `soc/` 拆成真实仓库（含 DTSI、platform ops、**`patches/xnu-8796/series`**），或在 `feeds.toml` 里改成指向一个已 pin 的 commit。**在这之前 `unixnu status` 解析的是本地路径，不是可发布状态。**

注意版本化补丁目录的约定：上游只带 `patches/xnu-12377/`，SoC 仓也一样（`soc:patches/xnu-12377/series`）。iOS 16 的 SoC 层补丁必须落在 `patches/xnu-8796/`，否则没有落脚处——这是 `unixnu status` 实测输出里 `patch xnu-12377 base` 那一行暴露出来的结构事实。

## 3. 建设备仓库 —— 状态：完成（本仓库）

`board.toml` 已按 format 2 写好并指向 iOS 16 profile；`configs/onyx_ios16_defconfig`、`dts/onyx-bringup.dts`、`patches/xnu/series`、`proprietary-files.txt`、`porting.toml` 齐备；`board.example = false`。

## 4. 解析并检查构建 —— 状态：依赖 pin 不全

```sh
python3 scripts/install-os-profile.py                            # 装 iOS 16 profile
cd ../UniXNU
./unixnu defconfig onyx_ios16_defconfig -D ../UniXNU-onyx-ios16   # 已通过
./unixnu status -D ../UniXNU-onyx-ios16                           # 已通过
./unixnu fetch -D ../UniXNU-onyx-ios16                            # 会停在 xnu 的 REQUIRED 引用上
```

改任何 pin 之前先跑 `python3 scripts/selfcheck.py`（离线检验，见 `docs/SELFCHECK.md`）：它会把 profile 哈希、内核 banner、kext ABI、出厂包几何全部重算一遍，改了没重算就会 FAIL。

`fetch` 还有第二个坑（本轮新测）：`xnu_version = 8796.122.5` 这个 tag 苹果**没有发布**，
`git/refs/tags/xnu-8796.122.5` 返回 404，现有 tag 只有 8796.101.5 / .121.2 / .141.3。所以
`fetch` 不但会停在 REQUIRED，就算填完也拉不到那个 tag；构建得用 `local.toml` 把 xnu 源指到
本地 8796.121.2 树（`local.toml.example` 有写法）。

`defconfig` 与 `status` 已实测通过（profile 被选中、61 条补丁按序解析、输出目录 `out/onyx/ios-16.5.1-20F75/onyx_ios16/`）。`fetch` 会停在 `xnu` 的 `REQUIRED_XNU` 上：`xnu_version`/`xnu_revision` 没填之前不该抓到内核源码。这是预期行为——宁可停在解析阶段，也不要构建出一个用 17.x ABI 链接 8796 内核的东西。

## 5. 硬件描述与固件 —— 状态：固件能跑，显示不通

基线已经把 Mu-Silicium 固件推到：BootShim 重定位、SEC 运行、DXE 派发、`OnyxPreBootDxe` 启动应用、菜单 10 s 倒计时。**从未有人在屏幕上看到过菜单**；补丁 0028/0029 证明 `Display_Reserved` 与 `Display_Demura` 两块区域都没有被扫描，0030 的 MDSS 盲读触发 SError 复位（基址对、GDSC 域塌陷），0031/0032 改成先读 GDSCR、必要时解塌陷再看。

下一步（按代价排序）：

1. ~~`patches/uefi/0030` 的地址假设~~ —— 已改完，分三步落地：0031 把 pipe 几何换成设备自己的七个
   `qcom,sde-sspp-off`、把 MDSS 映射收成 `0x100000` 并另开 `DISP_CC`（两个 GDSC 取
   `gdsc@af09000/af0b000`），0032 加了 GDSC 解除塌陷，0033 把"匿名窗口"换成 8 个具名寄存器并做
   `SRC_SIZE` 解码。这三步都是**源码级**：本仓库没有 Mu-Silicium checkout，**没有编译过**；
   常数现在由 `scripts/selfcheck.py` 的 `display-scout` 对着 `docs/inputs/display-facts.json`
   （从真机 device tree 生成）逐条校验，详见 `docs/DISPLAY-FACTS.md`。
2. 让 scout 的输出对主机可读——0033 已把行数从 112 压到 63 并自带"打错就说 IMPLAUSIBLE"，
   但仍需一条真能送出来的通道：面板可见的文字节流，或把寄存器值写进一块 raw 分区再用 Android 侧
   `dd` 取回（这是本项目唯一可靠的日志通道，QR 导出器只在菜单之后才有）；
3. 只有拿到"当前 scanout 缓冲地址"之后，才谈把菜单 framebuffer 指过去。这条前提没变。

## 6. 按依赖顺序适配驱动 —— 状态：只有平台与内存

已选：`ArmDTPlatform`（设备树 platform expert）、`ArmCpu`（GICv3 + generic timer）、`SoftwareAES`、`XnuPrelink`、`DarwinBoot`。

未选（onxy 一个都还没有）：UFS、显示（DPU/DSI）、亮度、触摸/按键、GPU（Adreno 8xx 代，`Adreno740` 不适用）、Wi-Fi（WCN 系）、BT、USB、DSP/audio、power。

顺序按上游 `docs/porting/drivers.md`：platform/memory → storage → display/brightness → input → GPU → Wi-Fi → BT → USB → DSP/audio/power。**storage 不通就没有 userdata，iOS 16 的 IPSW 装不进去**，所以 UFS 是 iOS 16 的第一个硬门槛。

## 7. 构建并启动 —— 状态：只允许 `fastboot boot`

铁律（沿用基线，不放松）：**只 `fastboot boot`，绝不 `fastboot flash`**；每个镜像绑定自己的 sha256；`scripts/device-ladder.py` 拒绝 `text_offset` 非零的镜像，只从"设备在场序列"推导判定，一个 `Booting OKAY` 永远不算通过。

iOS 16 的构建顺序与 17 相同（kernel → package → firmware → payload → userdata → boot image），差别在 kernel 与 userdata 两步都换了输入。

其中 **payload 的 ADT 已经能在主机上单独做完**：`scripts/adt_handoff.py` 用与 release 路径同一份
`dts/onyx-bringup.dts`、同一份 `board.toml`、同一个 `unixnu.devicetree.generate()` 生成 10,396 B 的
`kernel.macho.adt`，再把 `/chosen` 的 dram-base / dram-size / darwinboot-memory-size / chip-id /
unique-chip-id 以及 `intc`、`cpu0` 从字节里搜回来。真机种子只以 sha256 记录。**剩下的全部卡在
firmware**：仓库里没有 Mu-Silicium / edk2 checkout，也没有 UEFI FD，所以 `unixnu release` 走不到
pack，boot.img 还不存在。

## 8. 完成并发布 —— 状态：未开始

需要：`unixnu` topic、`porting-record` 检查绿、`porting.toml` 与本仓库实际路径一致（本次已加 `ios16-profile` area）。

## 建议的执行顺序（一次只动一件）

1. **`sm8735` SoC 仓落地**（把 `soc/` 变成可 pin 的仓库）——否则第 4 步永远是本地草稿。
2. **UFS 驱动**——iOS 16 的 userdata 必须有块设备。
3. **显示 scout 的可观测化**——没有日志通道，后面每一步都是盲飞。
4. **8796 patch 序列 rebase**（56 + 59 条的精简与重写）——这是 iOS 16 的核心工作量，可以和 2/3 并行。
5. **prelink 与 ABI 重取**（`emit_prelink.py` 对 8796 跑一遍）。
6. 最后才是 userdata 与首次 `fastboot boot` iOS 16 镜像。
