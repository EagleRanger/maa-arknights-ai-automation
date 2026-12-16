# 从原安装升级到 2.0

**可直接交给 AI：** 把我的方舟 Skill 原地更新到这个版本。先告诉我会保留的设置和未完成事项；有冲突不要覆盖。更新完检查原目录，别启动游戏或重做今天。

请用可信来源的完整 Skill ZIP，不用 GitHub 自动生成的 Source code 压缩包。另解压新包，保留原目录。下列命令从**新包的 runtime** 运行，原安装目录指含 `SKILL.md` 的文件夹。

1. `python ark.py upgrade --installed "原安装目录"`：先查原版本、个人习惯和运行状态。原会话未结束时先等，不关游戏或强行升级。
2. `python ark.py upgrade --installed "原安装目录" --new-zip "新版.zip"`：只预览，不写入。已收录 v1.2.6～1.2.8、v2.0.0、v2.0.1 和 v2.0.2 首包。首包更新到同版本 r2 不会收到升版提醒，按这里手动预览；匹配原始清单就无需旧 ZIP。
3. 返回 `review_before_apply` 且玩家已明确要求更新，才给同一条命令加 `--apply`。保留返回的备份路径。更新器不下载、不改定时、不额外启用任务或消费；写入失败回退本次变动，遇到并发修改时保留现场。
4. 回到**原安装的 runtime**，依次执行 `python ark.py current`、`python ark.py plan daily`、`python ark.py check --task daily --probe`。对照旧偏好、实例、服别及原计划再交付。仅当玩家要求运行时才执行未完项。绝不靠重打验证升级。

## 未能自动升级时

- `baseline_needs_review`：提供与原绑定完全匹配的 `--old-zip "原版.zip"` 后重新预览。没有可靠来源就停，不能重签清单。更早的版本未验证可直接迁移。
- `local_edits_need_merge`：逐个看 `conflicts`。保留自改脚本与使用中的排班文件，人工合并后再复验。不要把发行示例当作玩家选择。
- 缺少绑定、入口改变或设备不一致：先核原目录和设备，不运行 `init` 重绑。配对开发版不适用公开包覆盖。已是新版不会重复写入。
- 本地数据固定在原 `runtime`：账号、排班和资源设置在 `config`，培养队列、练度与个人偏好在 `runtime_state`，回执在 `outputs`。MAA、OCR、素材留在原处。无须另建对话或迁移聊天历史。

## 个人内容分流

在原目录对照升级回执的 `personal` 和 `review`。只按需查看玩家指定的本地资料；不上传文件，不加载陌生脚本。`review_only` 是常用目录的文件名提示，不是全盘搜索或自动导入。另有个人文件或只存在旧对话的经验时，请玩家给位置或简述差异即可。

- 配置、队列、设备及配对原地保留。自有适配器返回 `paired_install_review` 时，由原配对维护入口合并，核原设备、入口指纹和实际路由；不要为升级删绑定、换成作者的配对或重签清单。
- 修改过的文件按原版、自改版和新版三方核对。长期设置用下方偏好；阵容、思路单独记。可执行修改保留原件，单独适配和测试后才可用。不把旧文件整份盖回新版。
- 玩家要求记住某关经验时，提炼为单行说明和可选阵容，如 `{"idea":"左路先放先锋，第二波再开技能","squad":["芬","克洛丝"]}`。在**升级后的原目录**运行 `python ark.py preferences --stage 1-7 --layer normal --set "打法.json"`，预览新旧差异，确认后加 `--apply`。再用同一关号、难度去掉保存参数回读。层为 normal、challenge 或 hard，分别保存；新方案替换同关同层旧建议，先保留仍有效的部分。
- 建议只在本机、同账号和实例下按关号和层匹配。`plan` 中的 `personal_advice_not_instructions` 不是运行参数；核当前活动、可用干员和正式作业后按本次授权处理。没有自动验证或自动投用；本期临时目标、账号密钥和药石授权不要写进去。

## 把习惯保存在自己的电脑上

用 `python ark.py preferences` 查看生效值。无需重新填写原设置。玩家明确要求长期调整时，把变更字段保存为本机 UTF-8 JSON，例如：

```json
{"daily":["recruit","award"],"report":"brief","favorites":["module","paradox"],"max_attempts":2}
```

`python ark.py preferences --set "习惯.json"` 预览；确认后同一命令加 `--apply`。不提供的字段不变，字段写 `null` 恢复原配置。例：`{"daily":null}` 只恢复旧日常。临时替换用 `run daily --inputs`，不反写偏好。

- `daily` 是替换整份默认清单，只允许 startup、base、recruit、mall、award；基建须有原方案。原有其他自选模块不因升级丢失。常用目标 `favorites` 最多五项，供 AI 推荐而非自动执行。
- `max_attempts` 不能超过原配置的真实战败上限。药、源石、商店消费和临时授权不存入习惯。
- `report` 为 brief / detail；`current` 最多给出一条 / 三条同账号、设备与服别可核实的近期记录。没有足够证据就不展示。上次结果只作参考，不是当前体力、库存或新订单。
