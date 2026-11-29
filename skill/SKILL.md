---
name: arknights-automation
description: 在 Windows 上用 MAA 和安卓模拟器运行明日方舟日常，或单独处理关卡、基建、领奖、干员培养和限时玩法。
---

# 明日方舟自动化

在 `runtime` 目录用接收方配置的 Python 运行 `ark.py`。以玩家这次要求为准。只点名一个目标，就不带出整个队列或整日日常。不要把活动材料改成芯片，不用计划以外的药剂、源石或兑换预算。

- **首次使用**：按[安装与配置](references/receiver-integration.md)绑定本机模拟器、游戏账号和 MAA；`python ark.py check --task daily --probe` 只检查，不开游戏。只用单项时，把 daily 换成该目标。
- **选择任务**：`python ark.py list` 看玩家目标，`describe 目标` 看选项。`plan 目标` 预览要执行的对象；确认与请求一致后，用同样参数运行 `run 目标`。只做指定玩法，不把“没找到作业”当作开新任务的理由。自由组合日常见[功能表](references/capability-map.md)。
- **盘点模组与悖论**：`python ark.py run module --action inspect` 用 MAA 干员 Box 和本服模组总表盘点；不消费。玩家说“清完未通过的悖论”用 `python ark.py run paradox --all`，只测三名加 `--limit 3`。不从初始一页或作业目录推断全清。玩家明确为某人开悖论时用 `paradox --operator 干员名 --prepare`，只按该关条件培养。
- **干员模组**：`module --operator 干员名 --branch 分支 --level 3 --missions` 只做指定分支，并以三级为准；未指定等级默认一阶。`module --operators 甲 乙 --missions` 只处理这份名单；`--all` 才处理全账号。普通批量开通跳过已有任何模组的人，不因新分支自动消费。`--preset zizai` 优先挂机阵容，`--prepare` 才补必要练度。缺材先合成；仍不足才看本人事先配置的兑换方案，没有就请玩家选择。模组和悖论都可选入自定义日常，不改默认日常。队列及组合示例见[干员培养与兑换](references/operator-and-voucher-interfaces.md)。
- **中断或重复请求**：对原模块会话运行 `python ark.py resume --output 原输出目录 --check-only`。脚本列出已做、未做和下一步；只有返回 `continue_remaining` 才去掉 `--check-only` 续跑。效果不明时先看当前画面和结算，不重提、不另开控制器。终态或过期会话不重播。正式每日以当天日报和运行记录为准，昨天的专项不是今天的待办。
- **结束**：日报和结果弹窗按本轮实际任务及各项回执汇总。没选不算失败，按有效周期记录跳过不算今天重做；例如 MAA 尾队列未勾 Fight，不会抹掉活动模块的真实结算。单独或自定义模块看同一会话的清单与结果，关程序不等于业务成功。需要收尾时用 `finish --output 原输出目录`；用户要求留场则不关闭。

按需阅读：[活动与签到](references/continuity-and-signin.md) · [悖论模拟](references/paradox-simulation.md) · [肉鸽领奖与加点](references/roguelike-rewards.md) · [卫戍角标与高难复盘（待测试）](references/hard-trial-review.md) · [OCR 环境](references/local-ocr-setup.md)。
