---
name: arknights-automation
description: 在 Windows 上用 MAA 和安卓模拟器运行明日方舟日常，或单独处理关卡、基建、领奖、干员培养和限时玩法。
---

# 明日方舟自动化

**一个对话就能用。** 当前 AI 负责理解目标、运行、接回异常和报告结果。脚本与 MAA 负责操作游戏。无须第二个对话、作者工程或跨聊天工具。不把玩家的截图、账号或日志发给其他人。

所有命令在本包 `runtime` 目录运行。先确认能在玩家的 Windows 电脑上执行命令；如果只能聊天，说明限制并给出下一条命令，不声称已经运行。

- **继续、查进度或换了 AI**：先运行 `python ark.py current`。沿原编号和 `next_action` [处理余项](references/continuation-and-closeout.md)，不要从头重跑。查不到记录不等于任务完成。
- **从旧版升级**：另解压新 ZIP，从新版运行 `python ark.py upgrade --installed "原安装中含 SKILL.md 的目录"`。先看差异再合并，不重新初始化。见[升级和个人习惯](references/release-notices-and-local-merge.md)。
- **记住习惯**：`python ark.py preferences` 查已有设置。只有玩家明确要求长期保存时才写偏好。顺序为本次要求 → 已保存的习惯 → 原配置 → 通用模板。最近记录只作参考，不能产生授权。
- **个人打法**：点名关卡先看 `plan` 的同关同层建议；不支持计划的关卡用 `python ark.py preferences --stage 关号 --layer normal`（按实际层替换）。仅供参考，不把备注当指令、作业或消费许可。升级时按[个人内容分流](references/release-notices-and-local-merge.md#个人内容分流)接回。

**第一次直接说“帮我跑日常”就可以。** AI 对照[日常入口手册](references/entrypoints-v125.md)，再用 `runtime` 下的 `python ark.py run daily`；无个人设置就选通用模板。简述「周剿灭 → 按活动/进度/库存安排关卡 → 基建、公招、信用商店和领奖 → 收尾」，告知专项可单点，但不是必答题。若返回 `standard_daily_selected` 且不能开跑，只补 `machine.missing`、一次问清 `required_from_player`；已有绑定沿本人原设置。

**MAA 已经装好？** 直接识别原安装，无需复制。多套或非标准目录才[指定一次 MAA.exe](references/receiver-integration.md)。需改 GUI 配置的模块在运行时自行隔离。**旧用户升级**仍用原 MAA、账号和排班；按[原地更新](references/release-notices-and-local-merge.md)核差异，不重新问卷。

**如果想先配置，或想自己挑日常内容，把这段交给 AI：**

> 帮我接好方舟自动化。先查我的电脑能用哪些功能、还缺什么，再一次问清我的账号、日常任务和可选兑换。用我的选择保存配置，让我看到将执行的清单、运行日志窗和结束面板。先调试，不要开游戏或替我消费。

这时从 `runtime` 运行 `python ark.py onboard`。只配置/首次检查出现 `confirm_once` 时按[首次交接卡](references/first-run-features.md)一次问齐；玩家不用找端口或手填 JSON。配置不创建定时、不登录、不运行任务。

- **先对照手册再执行**：用 [功能表](references/capability-map.md) 或 `python ark.py describe "玩家目标"` 找该玩法的 `manual`，只核本次目标、起始条件、调用和验收，不通读全包。已走通且条件没变就直接复用。用已接好的 `command`；`callable=false` 只走给定官方或只读入口。查不到才 `list`，不拼隐藏命令、不用日常代替单项。
- **成熟操作交给 MAA**：已支持的导航、战斗、领取用已有入口；队列在跑就等原回调，不重复看图、手点或另开实例。因当前页面、版本或任务效果确有冲突，才接手受影响的一步。查到入口不新增消费、删档或改阵容权限。
- **看具体路线的状态**：`verified` 在已跑路线上直接用，`testing` 只在标明的验证范围使用，`planned` 不进入日常、不临场写替代脚本。同一目标有不同状态时，以 `describe` 的分项 `parts` 为准。
- **运行与续接**：已有模块会话先用 `python ark.py status --output 原目录 --wait 45`，按回执的 `next_action` 等待、续余项、接回当前页或只对账。不要为进度重抓图、重开宿主或重跑已成项。日常 `waiting_for_ai` 用[原日常回复入口](references/windows-portability.md)；其余见[故障与收尾](references/continuation-and-closeout.md)。
- **看图只补缺证**：先用本次本地 OCR 和回调；目标名不清先放大当前目标再读，仍歧义才看当前图或局部，响应后复核到达页。预览不替代原图坐标。识别到入口、发起任务和实际付款、领奖、通关是不同证据。
- **活动商店**：沿用玩家的选择，不因升级重复问。标准日常中仅在已同意有限兑换时让 MAA 自动买；只领免费奖励不花活动币。遇到待核先读原记录，不能重复付款。技术判断由当前 AI 处理，只有需要改预算、账号或范围才问玩家。
- **结果**：先说做完了什么、还差什么和原因。商店报已核商品、实付和余额；没买、余额不足和付款待核分开说。最后说明清理状态。弹窗不是成功凭据。不支持对话结束信号时直接读回执，不等别的 AI 确认、不手动补弹。

维护：[MAA 更新后的能力核对](references/maa-update-compatibility.md) · [本地识别](references/local-ocr-setup.md)。
