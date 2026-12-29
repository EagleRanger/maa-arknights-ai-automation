# 我想做什么？
在 `runtime` 目录运行 `python ark.py describe "目标名或常用说法"`（如“搬活动商店”）。先对照返回的 `manual`（相对于 Skill 根目录）核本次起始页、参数与验收；然后使用实际入口。查不到用 `list`；`plan` 只预览已支持的目标，`run` 才执行。

**可用范围看 `phase` 和 `parts`。** `verified` 已在所列范围跑通；`testing` 有实现在测试，明确单项才按对应范围使用，不从组件能运行推断整链能跑；`planned` 是待接入的目标，不作为开跑建议。MAA 官方入口可用与 Skill 一键入口可用分别记录。想看预留项用 `list --details`；新用户默认列表不把待开发项当作可用功能。

| 需求 | 目标 | 使用范围 |
| --- | --- | --- |
| 默认或自选日常 | `daily` | 不带参数沿本人首次确认的日常；未保存自选的沿发布默认链。自选只执行启用项，见[组合示例](entrypoints-v125.md)。 |
| 本周剿灭 | `annihilation` | 用已有代理补周奖励；新图未达到 400 不冒充可代理。 |
| 活动推进、刷材料、只领奖 | `event` / `farm` / `activity-rewards` | 三个独立目标。进图、按库存刷关和领取奖励不是同一件事。 |
| 搬活动商店 | `activity-store`（只查说明） | 独立自动入口未开放；本期有官方 MAA 活动商店适配时走该工具。先核活动币和有限库存，实付后核余额与商品。 |
| 基建 | `base` | 用本账号排班；也能按选项处理无人机或活动室信赖。 |
| 保全派驻 | `sss` | [自动编队、战斗与周期奖励](sss-formation-bridge.md)连起来执行。 |
| 肉鸽 / 生息演算 | `roguelike` / `reclamation` | 分清刷分、已有奖励和肉鸽加点，见[分主题参数](roguelike-rewards.md)。 |
| 黑流探索 | `blackflow`（只查说明） | [按实际状态走 MAA](roguelike-mode-and-extension.md#blackflow-entry)；不以银凇替代，不把新开流程用于未结旧档。 |
| 机械师精二（测试中） | `mechanist` | [查看解锁条件和特勤经验领取](roguelike-rewards.md#机械师精二与特勤经验)。只查条件不自动开局，日常领特勤经验不要求先做这个专项。 |
| 卫戍积分 / 策略角标 | `stronghold` / `stronghold-badges`（查说明）；实操走 MAA 桌面版 → 卫戍协议 → 刷分 / 刷角标 | [默认活动主题、入口和验收](stronghold-protocol.md)；接收端自动衔接尚未放行。 |
| 悖论模拟 | `paradox` | [单名或清理全部已开放未通者](paradox-simulation.md)，不附带培养。 |
| 技能专精 / 干员模组 | `training` / `module`；`training-status`（只查说明） | [按账号选择](operator-and-voucher-interfaces.md)。只查专精计划或进度不启动培养。模组默认一阶。 |
| 凭证交易所 | `vouchers` | 查看、黄票预算或具名红票兑换；不把预算当购买。 |
| 主线 | `mainline` | 第 1–9 章普通单关；高章 `inspect_stages` [仅检查导航](workflows.md)，不提交战斗、不自动扫旧章节。 |

首次设置见[接入](receiver-integration.md)。遇到中断看[接续](continuation-and-closeout.md)；各玩法的已知限制见[可选功能](beta-features-20261103.md)。

需要排错时按问题查：[识别偏差](recognition-and-service-gates.md) · [完成凭据](evidence-validation.md) · [日报数字](result-ledger-and-reconciliation.md) · [配置与资源范围](runtime-contract.md)。
