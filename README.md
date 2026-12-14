# 明日方舟 AI 自动化 Skill · v2.0.0

让 AI 按玩家的实际需求安排《明日方舟》的日常，把刷图、找作业、推进关卡、领奖和基建生产接成一套自动化流程，减少反复查看进度和手动切换任务的时间。

**只需要一个能在这台 Windows 电脑上运行命令的 AI 对话。** 不用安装开发工程或开第二个对话。换 AI 时，先让它在原安装的 `runtime` 里运行 `python ark.py current`，按本机记录接手。给其他玩家请分享干净的完整包，不复制自己的安装目录、账号配置或运行记录。

**第一次安装：** 解压后对 AI 说“帮我跑日常”，即按通用模板执行，只问无法判定的必要信息。想自己先选，用 [SKILL.md 最前面的交接模板](skill/SKILL.md)。已有安装用[原地更新](skill/references/release-notices-and-local-merge.md)，保留设置、进度和回执，不重新初始化。

[下载完整 Skill](https://github.com/EagleRanger/maa-arknights-ai-automation/releases/latest) · [首次交接卡](skill/references/first-run-features.md) · [手动环境准备](skill/references/receiver-integration.md)。请从发布页的 **Assets** 下载名称含 `arknights-automation-skill` 的 ZIP。此副本版本以 [release.json](skill/release.json) 为准。

**从 v1.2.8 到 v2.0.0**：新用户一次配好，老用户可保留原设置升级；换 AI 或日常中断后，先读本机进度再补余项。新增个人关卡偏好、贸易站优先加速和黑流独立加点。详见[重大优化与验证范围](CHANGELOG.md)。

<!-- project-support:start -->
> 如果本项目对你或你的 AI 开发有帮助，下载使用或借鉴后，欢迎点个 [Star](https://github.com/EagleRanger/maa-arknights-ai-automation) 支持，让更多有同类需求的人找到它。
<!-- project-support:end -->

按[玩法入口表](skill/references/capability-map.md)选任务；官方 MAA 已跑通的路线、Skill 测试功能和未接入功能分别标注。

## 它能自动帮玩家做什么

- **每日事务**：签到、领取可领奖励、公开招募、信用商店、基建收菜换班、完成后的任务奖励领取。
- **每周剿灭**：检查周报酬进度，安排尚未完成的剿灭任务；新图有适用作业时，可辅助首通及后续代理。
- **主线关卡**：公开入口支持已适配的指定普通关卡；高章难度切换和教学代打按[各自范围](skill/references/capability-map.md)处理。
- **限时活动**：识别当前活动；有适用作业时，自动攻略普通、突袭、EX 等关卡，并按玩家要求安排后续材料刷取。
- **查找与更换作业**：结合已有干员与练度寻找可用作业，交给 MAA 执行；作业不适合时，在用户允许的范围内更换方案。
- **安排理智与材料**：按玩家设置的优先级安排剿灭、活动、主线和材料补充，不反复重打已有完成记录的内容。
- **按库存调整基建**：根据固源岩、源石碎片、赤金和龙门币储备，调整刷取、生产、贸易订单与干员安排；支持以搓玉为目标的生产策略。
- **肉鸽探索、领奖和加点**：公开持续刷分入口适配银凇；其他主题按[各自路线](skill/references/roguelike-rewards.md)执行。黑流旧档安全续打未放行，不用普通新开替代。
- **周期与长期玩法**：包含保全奖励进度/封顶检查、生息演算等流程；具体玩法的执行能力以现有模块和适用作业为限。
- **异常续接与结果汇报**：处理已覆盖的中断和异常，接续未完成步骤；结束后汇总做了什么、理智用在哪里、还有哪些未完成，并按约定停止和清理。

这些能力在完成本机配置、获得用户任务授权后使用，不意味着任意关卡、阵容或活动都能保证通关。

## 2.0 版：换 AI 不用重新交代

- **老用户直接说**：“用这份新包升级我原来的方舟 Skill，保留设置、练度、排班、历史记录和未完任务，有冲突先停，不要重跑今天。” 把原安装目录和新 ZIP 一起交给 AI；[先看升级说明](skill/references/release-notices-and-local-merge.md)，不要覆盖解压。
- **换助手时说**：“先看这台电脑的方舟记录，告诉我哪些已经做完、还有什么待处理，不要开游戏。” AI 用 `current` 与 `preferences` 读取本机事实和明确偏好，没有记录会说明，不靠聊天猜。
- **想改变习惯时说**：“以后默认只做公招和领奖，其他任务只在我点名时执行。先展示保存后的计划。” 可随时还原为原有默认；一次性的指令不会改掉长期偏好。

- 修复新版终端的主线导航：同一控制器从当前页面进目标章，再接选关；不靠旧坐标或另起 MAA 导航任务。
- 按玩家常用说法查正式入口、对应操作手册和验证范围。已有 MAA 路线直接复用；测试或待开发功能不当作已跑通。
- 已有会话按回执区分等待、续跑、页面恢复和只对账。不用整日日常代替单项，不重复提交未结的战斗或付款。
- 原地更新只合并发行文件，保留玩家设置和完成记录；后续实机覆盖以发布说明的验证范围为准。

具体入口、参数和已支持/待接入状态见[本版入口](skill/references/entrypoints-v125.md)。

## 从玩家实际操作需求出发

开发重点是少接管、少重复操作：不只是让软件执行一份固定任务，还要能根据今天的活动、已有进度、仓库库存和生产目标，安排接下来该做的事。

例如，玩家可以设置“每周剿灭 → 消耗理智的限时活动 → 未完成主线 → 库存与生产需求”的优先级；需要搓玉时，联动材料补充和基建生产；想刷肉鸽时，把探索、领奖和加点放在同一个任务里。这里是可配置的使用目标，不强制所有人采用同一套资源策略。

MAA 提供刷图、招募、基建及作业执行等基础能力；本项目提供上层 AI 编排、未通关内容推进、跨任务衔接、状态复核和异常续接。两者配合使用，本项目不替代或重新分发 MAA。

已跑通的项目导航、逐关判断和失败换作业循环继续负责外层控制；MAA按需执行明确的小任务，AI在陌生页面或异常时介入，不另起第二个常驻控制者。

本版有本地日志和结果反馈；能否显示桌面结果窗取决于宿主支持。具体变更和验证范围见[更新记录](CHANGELOG.md)。

## 使用前提与边界

- Windows 10/11 64位、MAA、Android模拟器、Python与ADB；当前识别基线为MuMu 12、横屏 **1920×1080**。
- 接收方AI需能读写本地文件、执行命令并看图；公开软件、库与OCR模型由它按本机环境安装，用户自行登录游戏。
- 账号进度、培养名单、凭据、截图和日志不随包。标Beta的部分仍待完善，新机器先完成本机对接，理智/药石和运行范围按玩家设置。

## 给接收方 AI 的入口

优先阅读 [SKILL.md](skill/SKILL.md) 与 [源码调用及本机对接](skill/references/receiver-integration.md)，直接复用包内实现。需要时再查 [Windows 环境说明](skill/references/windows-portability.md)、[工作流](skill/references/workflows.md)、[肉鸽奖励](skill/references/roguelike-rewards.md) 和 [脚本与 AI 协作](skill/references/script-ai-cooperation.md)。

```text
skill/
├─ SKILL.md
├─ agents/openai.yaml
├─ runtime/                  # 既有执行源码、路径适配、配置示例和指纹清单
├─ references/               # 功能边界与接收端技术对接说明
├─ scripts/                  # 只读 Windows 环境检查
└─ templates/                # 未激活的任务契约示例
```

## 致谢与许可

MAA 是本项目的重要基础。感谢 [MaaAssistantArknights](https://github.com/MaaAssistantArknights/MaaAssistantArknights) 及作业作者提供的工具和社区内容。项目需求与功能迭代：EagleRanger 与 AI 协作；源码整理、迁移说明及发布协助：OpenAI Codex。

这是个人开源分享，不是MAA或游戏官方项目。第三方来源和许可保留在 [NOTICE.md](NOTICE.md)。

MAA 等第三方组件遵循各自许可；随包的少量第三方地图资料单独保留原许可。本项目自有部分尚未单独指定复用许可证；具体归属与素材说明见 [NOTICE.md](NOTICE.md)。

<!-- windows-app-automation-collection:start -->
## 其他工具

本项目独立维护，不属于办公自动化合集，也不依赖该合集。[查看办公自动化项目索引](https://github.com/EagleRanger/windows-app-automation-skills)。
<!-- windows-app-automation-collection:end -->
