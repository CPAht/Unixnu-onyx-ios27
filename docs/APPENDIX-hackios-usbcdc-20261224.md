# 附录：同机型 iOS 26.6.2（hackios）线的一次 USB 调试试验（2026-12-24 13:00 前后）

这条不属于本仓库的 UniXNU iOS 16 主线，记在这里是因为它和「用数据线回读设备状态」直接相关。

背景：iOS 26.6.2 那条线（`ramonly-run88`，U-Boot + xnuloader 加载器通道，RAM 运行不刷机）里内核已编入
`QcomXnuUsbDebug`（高通 DWC3 设备控制器 → CDC/ADB over USB），但一直没有验证过。本次用 `xl run`
带 boot-arg `qcom-usb-debug=1 qcom-usb-report=1` 跑了两次，结果：

| 观察 | 结果 |
|---|---|
| `xl enter` → `xl ramdisk flashboot-ufs.apfs` → `xl run` | 都 OK（4 MB 上传 1 s） |
| 手机屏幕 | 停在 `Building Apple DeviceTree & starting Core 7… 25% · 0.1s`，不再往下走 |
| 加载器 USB | 内核起步后即失联：`fastboot getvar` 每次 10 s 超时，`xl run` 的轮询空转 |
| Mac 侧 | `adb devices` 全程无设备，`system_profiler` 无新 USB 设备 |
| 日志 | 被中断后 `fastboot get_staged` 只拿到 27 行加载器自身日志（`usb: started`），没有 `annibale-usb` 的内核报错行 |
| 恢复 | `fastboot reboot` → 安卓 a 槽（`ro.boot.slot_suffix=_a`），约 40 s 内 `adb` 在线 |

判断：USB 调试模块的初始化对 DWC3 重新探测/接管发生在很早的阶段，把加载器正在用的 USB 链路抢掉并卡死，
所以既看不到 adb 设备也断掉了日志回传。下一步：读 `usbcdc/kernel/QcomXnuUsbDebug.c` 看初始化时机和
`qcom-usb-report` 分支，改成延后初始化 / 只读探测，先把控制器在加载器交接后的真实状态读出来。