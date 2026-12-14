# 明日方舟 AI 自动化 Skill

在 Windows 上，用一句话让 AI 配合 MAA 跑《明日方舟》日常。你决定今天刷什么、能用哪些资源，AI 根据账号进度安排顺序，MAA 负责执行。结束后可以看到刷了几次、用了多少理智、拿到了什么，以及哪些任务还没做完。

> 例如：“先把本周剿灭打满，剩余理智刷活动材料，不吃药、不用源石。最后收基建、做公招、领任务奖励。”

[下载最新版](https://github.com/EagleRanger/maa-arknights-ai-automation/releases/latest) · [查看支持的玩法](skill/references/capability-map.md) · [完整更新记录](CHANGELOG.md)

## v2.0.0 主要更新

相比 v1.2.8，这次改进了任务组织、日常衔接和执行效率。

- **结构优化**：一个 AI 对话就能完成配置、执行和进度查询。更换助手后，可以从本机记录接手，保留排班、培养计划和个人打法。
- **流程优化**：刷完活动关卡后，按设置继续领奖、处理适配的小游戏和有限库存商店。中断后先核对进度，只补未完成的部分。
- **执行优化**：优先复用已安装的 MAA，通过任务回调减少截图和等待。新增短时掉线重连、贸易站优先加速和黑流树海独立加点。

掉线自动接回已通过回放测试，仍待自然掉线实测。各功能的适用范围见[玩法入口表](skill/references/capability-map.md)。

## 安装与升级

从发布页的 **Assets** 下载文件名含 `arknights-automation-skill` 的 ZIP。版本可在 [release.json](skill/release.json) 查看。

- **首次安装**：解压后，把 `skill` 文件夹交给能在这台电脑上执行命令的 AI，告诉它：“读一下 SKILL.md，帮我跑日常。” AI 会先说明默认流程，检查环境并询问必要设置。[首次配置](skill/references/first-run-features.md) · [环境要求](skill/references/receiver-integration.md)
- **旧版升级**：将新包解压到另一目录，把原安装目录和新 ZIP 一起交给 AI，告诉它：“先检查差异，保留我的配置和进度，备份后原地升级。” **不要直接覆盖旧目录。** [查看升级步骤](skill/references/release-notices-and-local-merge.md)
- **换 AI 或中断后继续**：让 AI 在原安装的 `runtime` 里先运行 `python ark.py current`，确认当前进度再决定下一步。

<!-- project-support:start -->
> 如果本项目对你或你的 AI 开发有帮助，下载使用或借鉴后，欢迎点个 [Star](https://github.com/EagleRanger/maa-arknights-ai-automation) 支持，让更多有同类需求的人找到它。
<!-- project-support:end -->

## 支持哪些任务

- **每日事务**：签到、领取可领奖励、公开招募、信用商店、基建收菜换班、完成后的任务奖励领取。
- **每周剿灭**：检查周报酬进度，安排尚未完成的剿灭任务；新图有适用作业时，可辅助首通及后续代理。
- **主线关卡**：公开入口支持已适配的指定普通关卡；高章难度切换和教学代打按[各自范围](skill/references/capability-map.md)处理。
- **限时活动**：识别当前活动；有适用作业时，自动攻略普通、突袭、EX 等关卡，并按玩家要求安排后续材料刷取。
- **查找与更换作业**：结合已有干员与练度寻找可用作业，交给 MAA 执行；作业不适合时，在用户允许的范围内更换方案。
- **安排理智与材料**：按玩家设置的优先级安排剿灭、活动、主线和材料补充，不反复重打已有完成记录的内容。
- **按库存调整基建**：根据固源岩、源石碎片、赤金和龙门币储备，调整刷取、生产、贸易订单与干员安排；支持以搓玉为目标的生产策略。
- **干员培养**：按指定干员和分支检查或升级模组，按账号进度处理未完成的悖论模拟。缺材料时先核库存，不擅自兑换。
- **肉鸽探索、领奖和加点**：公开持续刷分入口适配银凇；其他主题按[各自路线](skill/references/roguelike-rewards.md)执行。黑流旧档安全续打未放行，不用普通新开替代。
- **周期与长期玩法**：包含保全奖励进度/封顶检查、生息演算等流程；具体玩法的执行能力以现有模块和适用作业为限。
- **异常续接与结果汇报**：处理已覆盖的中断和异常，接续未完成步骤；结束后汇总做了什么、理智用在哪里、还有哪些未完成，并按约定停止和清理。

这些能力在完成本机配置、获得用户任务授权后使用，不意味着任意关卡、阵容或活动都能保证通关。

## 只做一件事，也可以直接说

- “今天只做公招和领奖，不刷图。”
- “检查哪些干员有未完成的悖论模拟，先列名单。”
- “只给黑流树海加点，不开新一局。”

单次要求不会改掉长期设置。需要长期保留的关卡打法或日常顺序，请明确告诉 AI 保存。[查看任务入口和参数](skill/references/entrypoints-v125.md)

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
