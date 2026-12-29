# 干员培养与凭证兑换

先问目标，不重排玩家已有队列。AI 负责把“先练谁、资源留给谁”整理成有序计划，已有脚本按顺序查库存、训练占用、完成状态和下一项；证据不足只列缺口，不把在训当作完成。凭证商店的个人规则和适配器与活动币分开：可按需接自己的兑换来源，不因缺材料或活动店清尾自动消费凭证。

## 干员培养（可选）

在 runtime 目录用 `python ark.py run training` 处理本账号专精计划。训练室忙时保留现有学员；开始训练不等于目标等级完成。

### 选择模组并入队

同一职业页能连续读的干员就在原列表读；已核到本人报价时直接交给开通/升阶模块。只有去作战、去加工站、或当前页不再可信时才重新导航。作业负责打关，模组页负责核任务计数和最终阶数。返回途中见到上一笔授权画面先核回执，不重复付款。

同一任务栏内折行的计数可以拼合，全半角不影响比较；不能跨任务栏拼数字。标题旁的装饰字不等于模组名，付款仍核完整分支、目标阶数与材料。

默认不为模组用药。玩家本次明确允许一瓶时，在具名 `module --inputs` 计划上附 `mission_supply`：填本次 `request_id`、本人 `account`（client/uid）、名单中的 `operator` 和 `branch`、任务 `stage` 及 `max_potions: 1`，同时开启 `include_missions`。只在该关余额不足、已核药剂而非源石、数量为一时确认；效果未知先对账，续跑沿同一授权编号。不要把一次授权改成永久用药偏好。

缺材先合成。绿票（资质凭证 4005）、红票（采购凭证 4006）、常驻寻访参数模型（EPGS_COIN）可以列为核价渠道；**以当期实际商品为准**。黄票（高级凭证 4004）不作默认材料备选；活跃限定池的寻访数据契约绝不作材料货币。[官方兑换说明](https://ak.hypergryph.com/news/4916)。

老玩家可以在本人现有的 `runtime_state/voucher_exchange_policy.json` 增加 `material_routes`，不覆盖原来的月度策略。例如 `{"enabled":true,"currency":"param","item_id":"30013","max_unit_price":20,"max_units":2,"reserve":200,"mode":"ask"}` 是一条**示例上限，不是官方价格**；放在数组里，按先后顺序选渠道，账号需匹配。可选 green、param、red、yellow；黄色另须显式 `allow_yellow_materials:true`，开启整套券策略时至少保留258黄票。用 `vouchers --inputs 文件.json`（`{"action":"material-routes","item_id":"30013","deficit":2}`）可离线预览，无需启动游戏。

默认只列方案。若玩家已有自己的具名购买程序，可由会话在 `app.material_exchange_providers[币种]` 注册 `quote(item_id)`、`submit(proposal)`、`readback(proposal)`；只有本人逐物品规则设为 `preapproved` 才能提交。报价须带账号、店名、物品及货币 ID、包价和包内数量、可购包数、两种库存（balance/inventory）、带时区时间与原图路径；读回也须带同一账号、物品、货币、时间及新证据。数量正好补缺、保留余额够且未超限后才调用。扣票和入库必须同时对账；未核清不重复购买。未装对应适配器只给方案，不能把通用绿/黄票购物整链冒充具名材料购买。内置红票芯片助剂仍走下文已限定的入口。

同一批要开不同分支或升不同阶数时，用 `module --inputs 文件.json`，例如 `{"targets":[{"operator":"甲","branch":"ABC-X","target_level":1},{"operator":"乙","branch":"DEF-Y","target_level":3}],"include_missions":true}`（替换为真实干员及分支）。每人只查这份名单、按自己的目标验收；不能确定分支时返回该人原因，不用另外一件模组凑数。

全仓盘点以本服已实装的分支表为清单，不限定每人两件。本人页读当前装备；仍有待核分支时，只进一次模组管理，向上滑动右侧卡片栏查看下方，必要时回滑查上方。每张卡以本人的分支编号、模组名和阶数或解锁标志分别记账；特限证章单列。读齐就离开，滑到底仍没看见的保留“未核实”，不是“未开”。盘点不会打开或升级特限模组。

普通批量开通按人去重：已有任何已核实的模组，就算已开，不因后来新增分支自动花材料。只查、只开两名可分别用 `python ark.py run module --action inspect`、`python ark.py run module --operators 干员甲 干员乙 --level 1 --missions`；指定新分支用 `python ark.py run module --operator 干员名 --branch 分支编号 --level 1 --missions`。账户事实与推荐分开：看近期成品挂机作业用的分支；[官方公告](https://ak.hypergryph.com/news/0787.html)核实是否实装，作者实测（例如[《一模亿样》](https://www.bilibili.com/video/BV15Ke46XEp1/)）只作收益参考，不自动排进购买队列。

盘点从名单及本人页右下角读取当前装备分支、阶数；`module --action inspect --operators 甲 乙` 只检查名单中的人。一次会话共用名单，按职业连续查；ORIGINAL 只表示当前穿的是基础证章。无法排除其他分支时再进管理卡，解锁按钮下的蓝条只记可证实的试炼进度；需要区分具体待做任务时再进详情。实际开通则逐人复用单人交易，选用对应 MAA 成品模组作业，最终按任务行和本人实际阶数验收，而不是以作业运行结束当完成。

两项可独立运行，也可作为自定义日常的可选步骤。例如 `modules` 中加入 `{"task":"module","inputs":{"operators":["干员甲","干员乙"],"target_level":1,"include_missions":true}}` 或 `{"task":"paradox","inputs":{"scope":"all","max_clears":3}}`；要处理所有已开放未通的悖论就省略 `max_clears`。不选就不跑，不替玩家改默认日常。

同一个 `module` 入口区分玩家的四种请求：

| 玩家要做什么 | 命令 |
|---|---|
| 查看本人队列和具名推荐，不开游戏 | `python ark.py run module` |
| 只给指定干员开一阶（以娜仁图亚为例） | `python ark.py run module --operator 娜仁图亚 --level 1` |
| 把已选择的目标加到长期队列，不启动游戏 | `python ark.py run module --inputs 选择.json`，内容如 `{"action":"add","operator":"娜仁图亚","client":"实际客户端包名","uid":"本人数字UID"}` |
| 处理本人队列的下一项 | `python ark.py run module --action next` |

点名优先于队列。省略等级默认一阶；明确要求二、三级时才提高目标，每次提交一档，核对本人页后自动继续，达到玩家点名的等级才算这项完成。分支不唯一时用 `--branch`；库外干员用参数文件明确 `operator`、`branch`、`module_title`。自定义日常里的 `module` 表示处理已启用队列的一项；没配置就跳过。也可把命令中的 `run` 换成 `plan`，先检查目标，不启动、不写账号计划。

[可选挂机阵容库](../templates/zizai-idle-development.example.json)附有作业号。不用此库也能配置自己的分支。已达到要求的跳过；尚缺任务或材料时，回报本人页证据，不自行改打材料关。一次提交未确认，不再扣料。

培养缺材料时，先查本账号现有库存。普通材料去加工站，只合成缺的数量；晋升缺双芯片时，原料齐全才临时借一个可还原的赤金或经验制造站，取走芯片后恢复原产品和队列。加工或制造都解决不了，列出持有量、缺额和本账号兑换方案；只有明确预授权且有对应适配器才执行，否则交玩家选兑换或刷取。库存读不到不算零，未授权不花票、不另开材料关。

## 全账号盘点和开通

- 只看名单：`python ark.py run module --action inspect`。本服已开放的模组表与 MAA 本次扫描到的本人持有名单取交集，按干员、分支列出已开、待解、需精英化、等级不足、任务或材料不足，以及界面尚未核实的情况。“可检查”不是“已能解锁”。
- 指定一人做任务并开三级：`python ark.py run module --operator 娜仁图亚 --level 3 --missions --prepare`。只用本账号已有资源和接通的任务作业；已有匹配条件的成品作业才打指定关，并回读原任务计数。没有合适作业、材料或实际报价就返回原因，不用普通三星记录代替模组任务。
- 批量开一阶：`python ark.py run module --all --preset zizai --limit 3 --prepare --missions`。跳过已有任意已确认模组的干员，最多对三名尝试会消耗资源的培养。如仅指定部分干员，别用全账号模式。有多条分支且没有首选时先列给玩家。去掉 `--preset zizai` 才不限于推荐名单。
- 全服目录可由本机提供 `runtime/recipient_resources/gamedata/游戏包名/uniequip_table.json`；国服也可读取公开游戏数据，按客户端缓存，不上传玩家名单。
- MAA 的 `OperBox` 用自身干员列表、翻页和识别资源扫描本人名单。[标准回调](https://docs.maa.plus/zh-cn/protocol/callback-schema.html)区分持有标记及有明确练度的行；只确认持有的行不补造等级。它不返回逐分支模组等级或本人悖论进度。[可选一图流导入](https://docs.maa.plus/zh-cn/manual/introduction/tools.html)不是本入口的依赖，不要求账号 Token。
- 需查模组时，复用 MAA `OperProgress` 仅传干员名与职业定位，随后由本工具回读本人页和管理页。只读盘点中，同一干员同屏能用分支代码、正式名称和独立卡片读到 `STAGE` / `MAX` 的多条分支，不重复回首页定位。只看见 `ORIGINAL`、分支不在当前画面或没有明确等级都不能写成“未开”；仅看到“解锁”按钮也不代表已查明任务和材料。没核到的分支继续单独查，仍未核的保留未知；旧的一、二阶记录只证明至少达到该阶，三阶是上限。

## 凭证兑换

与培养独立选择。普通信用商店不自动包含凭证商店。用 `python ark.py describe vouchers` 查看 `inspect`、`plan-yellow` 和 `chip-catalyst` 三种操作。

| 功能 | 当前范围 |
| --- | --- |
| 绿票 | 原生有第一层和第二层部分商品流程；用户可选择买完有限第一层库存，不自动扩到第二层。公开入口尚未接通绿票自动购买。 |
| 黄票 | 公开入口支持整套预算规划，不能自动购买整套。选择整套策略时，预算不足就存。 |
| 红票 | Beta：支持具名芯片助剂兑换。读取独立 `runtime_state/red_catalyst_plan.json`；核红票页、商品、数量、费用及余额下降／库存增加，不因单次测试默认周期购买。 |
| 信物换票、干员兑换 | 当前适配未验证；先核实际入口，干员兑换需明确对象。 |

标准黄票整套寻访券参考为258票／38抽，档位10、18、40、70、120；月度刷新参考为国服每月1日04:00。中坚券、干员轮换另算，实际价格／刷新按当前商店核实。[商店资料](https://prts.wiki/w/凭证交易所)、[MAA小工具](https://docs.maa.plus/zh-cn/manual/introduction/tools.html)。

购买前核账号、周期、货币、标准／中坚商品及已买档位，用剩余总价判断预算。结果不明先复查，只补余量；全部目标档位与余额变化已核实后才记录本期完成，刷新前不重复进入。

