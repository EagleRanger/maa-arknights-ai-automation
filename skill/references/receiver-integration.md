# 安装与配置
新用户从[首次交接卡](first-run-features.md)开始。下面是 AI 排查缺项或导入已有配置时的手动路径，不是每个玩家都要再走一次。
本包面向 Windows、MuMu 和 MAA。已有 MAA 直接使用，不必搬进 Skill。首次接入会查常见安装目录、WinGet 和 PATH；未找到或有多套时用 `python ark.py onboard --maa-root "D:/自己的MAA/MAA.exe"`，确认时沿用同一路径。先在目标实例安装并登录游戏；使用 1920×1080 横屏。主 Python 需要 `Pillow`、`opencv-python`、`numpy`、`psutil`、`uiautomation`、`requests`。若预检只缺 `requests`，在玩家同意安装后用当前选定的 Python 执行 `python -m pip install requests`，不要换解释器或重装其他依赖。独立 OCR 缺项按[配置示例与自检](local-ocr-setup.md)准备，不替换 MAA 内置 OCR。

悖论、模组盘点等只读官方资源的任务直接调用原安装。只有要改 GUI 队列、排班或任务资源的模块，才在真正运行时准备私有工作目录；检查不会创建它，不复制整套 MAA、玩家日志或更新包。MAA 本体仍在原安装更新。正在使用的个人 MAA 窗口不会被接管。已绑定便携 MAA 的旧用户继续走原目录，普通升级不改绑。

复制 `config/receiver_profile.example.json` 为 `config/receiver_profile.json`，填写账号、服别、Python 和自己的基建方案。MuMu 安装目录通常留空，多个安装才指定；端口用默认自动探测。用 MuMu CLI 的 `info -v all` 将所选实例的创建时间、安卓版本和包名填入 `config/game_runtime_target_v1.json`。自带换班支持四档 333，其他布局不要套用。只配置要用的[可选功能](first-run-features.md)；自采图见[资源表](runtime-resources.md)。

在 `runtime` 目录用已配置的 Python 执行：

```powershell
python ark.py init
python ark.py check --task daily --probe
```

以上不启动游戏；init 建立本机绑定，probe 回显实际来源及该任务是否需要私有配置。只用单项时把 daily 换成该目标。准备好后，用[任务入口](entrypoints-v125.md)预览、运行。连错设备或截图偏移见[Windows 排查](windows-portability.md)。

已安装但 MAA 弹出更新或设置向导，见[MAA 更新](maa-update-compatibility.md)。
