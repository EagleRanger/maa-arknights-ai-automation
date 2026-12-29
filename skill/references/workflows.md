# 日常与单项

### 路线与回退

导航目录见 `runtime/navigation_tree_v1.json`。只读查路线：`python navigation_routes_v1.py --source quick --target terminal`。快捷是候选，不是执行许可。临时活动按当前日期、实际开放状态和目标核对，不依赖首页推广卡。脚本确认落点再交下步；确认仍在原菜单或首页才可回原路，未知提交先核账。

如需稳定旧路，启动前只对本次进程设 `ARK_NAVIGATION_MODE=legacy`；也可用 `ARK_NAVIGATION_DISABLE=quick_terminal,base_trust` 单独关闭路线。默认自动；不保存为账号偏好。遇到账号或队列冲突仍停在原位。查本地 MAA 资源用 `python navigation_routes_v1.py --maa-resource "MAA资源目录"`，只读不执行。

默认日常用 `python ark.py run daily`。仅要求一项时，从[目标表](capability-map.md)选该项；只想按自己的顺序做几项，用[自选日常](entrypoints-v125.md)。没有新开放内容，不回地图复查已验收首通；材料刷取仍按本轮目标、余额和结算单独计算。

只有现有代理且周奖励未满才需补周剿灭。活动过期不再签到。保全按当前周期奖励，肉鸽按主题区分奖励和永久加点，不把其中一项完成当成另一项完成。

## 只检查主线导航（测试）

玩家明确只核对关卡和难度时，先用 `python ark.py plan mainline --inputs '{"inspect_stages":["10-2","10-3"]}'`。计划必须是 `mainline.inspect`；获准实机检查再把 `plan` 换成 `run`。不和战斗参数混用。仅支持同一章、第 10–14 章地图上可见且本机 MAA 有成对记录的普通编号；不扫旧关，不把 H 关或教学算成普通关。

同一关先标准后磨难，回读各自详情；恢复原环境、回首页后，单独的检查会话直接退出，不补收。未确认页面时保留原会话，按实际页面接回。检查成功不是通关，不写主线进度。

<a id="committee-live-visual-takeover"></a>
## 特殊活动：战时新闻委员会
仅当本期确有该玩法，才进入活动的每日新内容。逐页看已开放的报纸，已验完成的不重新排版；未解锁的不算漏做。模板无法识别时，由当前执行 AI 按版面和可放置素材接手；发行后的销量、奖励和该份报纸的完成状态分别核实。一份发行成功不代表后面几份也完成。全部完成或活动结束后停用此项。

出现意外页面见[原地接回](continuity-and-signin.md#take-over-an-unfinished-step-in-place)，日终只补新待办。
