# Windows 上连不上时怎么查

**MAA 报掉线**：已停稳的普通日常队列最多重连三次，每次重验当前弹窗。确认首页后保留原进度，仅补未完项，再按实际结果汇报。三次后仍明确掉线才停止；加载不计次数。转交当前 AI 时核同一运行和原现场，回到同账号首页后按原事件执行 recheck。已开始的战斗、付款或招募结果不明时只读对账，不重发。基建按原方案和已换房间接回，已消耗的无人机不再加速。
先按[安装与配置](receiver-integration.md)填写本机路径。从 `runtime` 运行 `python ark.py check --task daily --probe`；只用单项时换成对应目标。不要复制示例端口或其他人的账号文件。

| 现象 | 优先排查 |
| --- | --- |
| MuMu 更新或重装 | 用安装目录下的 `nx_main/mumu-cli.exe info -v all` 查实例。目录名、编号、ADB 端口都不是账号身份；已绑定实例只换编号或端口时自动跟随。创建时间变化才确认新实例与服别。程序在同一安装中查找可运行的 ADB，不需要复制 DLL 或建链接。 |
| 按钮整体偏移 | 检查安卓原始截图为横屏 1920×1080、16:9；客户端有异形屏适配时设为 0。桌面窗口大小不是安卓截图尺寸。 |
| MAA 窗口不响应 | 确认打开了配置绑定的 MAA，程序权限一致，更新向导已结束且队列空闲。不要再启第二份抢控制权。 |
| 游戏提示“客户端版本已过时” | 从模拟器桌面对已装游戏选“更新”。没有该项时，B 服用 `python tools/download_bili_apk_v1.py --output <APK>` 自动取[B 站游戏中心](https://www.biligame.com/detail/?id=101772)当前安装包，再用 `python tools/install_bili_client_update_v1.py --apk <APK>` 原地升级。先释放旧控制器，不卸载、不清数据、不换服。读回新版、资源下载完并进入首页后，接着做未完项。 |
| 日志窗、结果窗没出现 | 两窗使用 Windows 面板，不依赖 Tk。查看 `outputs/auto_run.log` 的“窗口已显示”或实际错误；正在接回的中间步骤不弹最终结果。任务要在当前用户桌面运行，进程存在不等于窗口可见。 |
| OCR 启动失败 | 主 Python 与[OCR 环境](local-ocr-setup.md)分开；Windows venv 的 OCR 启动器会解析到其真实解释器，仍核模型和 PID。 |
| 源码哈希异常 | 从原发行 ZIP 直接解压，比对报错文件；Git 检出时保留发行行尾。不要用改清单的方式放行不明源码。 |
| `waiting_for_ai` | 原控制器仍在：读本 run 的 checkpoint，按实图处理。若 phase=special_reward_limit，核实上限提示并取消，停在原特勤任务页，执行 `python tools/ark_cooperation_control.py --output outputs/daily_cooperation/<run_id> --run-id <run_id> --event-id <event_id> --action recheck`，核实 resumed，不确认溢出、换人或再次点击领取。其他导航事件确认已回首页后运行 `python tools/ark_navigation_reply_v1.py --output outputs/daily_cooperation/<run_id> --run-id <run_id> --event-id <event_id> --screenshot <新原图> --note 已返回首页`；以同一 checkpoint 的 resumed 为准。不能确认就保留现场，不手写完成记录。 |
| 截图正确但点击不生效 | 检查设备连接与触控返回，观察操作后的新画面。不要按桌面缩放猜游戏坐标。 |

不同账号、模拟器实例和 MAA 配置分开保存；不为退出本次游戏关闭共享 ADB 服务或其他模拟器。
