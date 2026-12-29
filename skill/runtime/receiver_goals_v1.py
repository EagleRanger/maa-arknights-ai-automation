"""Human goals are the public interface; mechanical steps stay internal."""
from dataclasses import asdict, dataclass
import unicodedata


@dataclass(frozen=True)
class Goal:
    id: str
    summary: str
    template: dict
    notes: str = ''
    aliases: tuple[str, ...] = ()
    guide: str = ''
    manual: str = 'workflows.md'
    phase: str = 'verified'
    parts: tuple[tuple[str, str], ...] = ()


GOALS = (
    Goal('mechanist','机械师：领特勤经验，已达标时先免费精二再领',{'attempt':False},
         '默认不战斗；仅明确允许时 attempt=true，缺通关才开至多一局黑流常规行动，保留旧档。不会切人、接受溢出或消耗普通培养材料。',
         ('机械师','机械师精二','特勤任务','特勤经验','机械师突破'),manual='roguelike-rewards.md',phase='testing'),
    Goal('daily', '完成默认日常或按所选模块、参数和顺序执行自定义日常', {},
         '空参数沿原默认日常；自定义用modules数组，例如["base","recruit","mall","award"]，不夹带未选业务',
         ('日常','跑日常','帮我跑日常','做日常'),manual='entrypoints-v125.md'),
    Goal('annihilation', '通过已有代理补齐本周剿灭奖励', {}, '当前公共绑定不含新剿灭自动找作业首通链；遇到未400交AI，不冒称已接通'),
    Goal('event', '推进当前活动已开放关卡和附加内容，最后领奖',
         {'event': '', 'include_challenge': True}, '可省略活动名让脚本发现；不自动把推图目标替换成芯片',manual='continuity-and-signin.md'),
    Goal('farm', '刷指定活动材料或明确指定的资源关',
         {'kind': 'event', 'event': ''}, '资源关使用kind=resource，并填写stage和times'),
    Goal('activity-rewards', '领取当前活动签到、许愿墙和任务奖励',
         {'event': ''}, '只处理当前有效活动；没有活动不阻塞，不开始战斗，不兑换商店',
         ('领活动奖励','活动领奖','活动签到'),manual='continuity-and-signin.md'),
    Goal('activity-store', '活动商店：有限库存优先，再用当期活动币补缺少的无限材料', {},
         '新玩家标准日常默认自动兑换，已有设置照旧。关卡开放末日或只剩商店开放时，用买完材料后的余币换龙门币。已提交的先核账，不重买。没有独立搬店命令，不为进店重跑日常。',
         ('搬活动商店','活动商店','活动商店搬运','星光集市','兑换活动商店'),
         'MAA 桌面版「活动商店」：识别本期店铺后由 MAA 选购有限商品，买后核余额和数量',
         manual='continuity-and-signin.md',
         parts=(('verified','官方 GUI 有限库存扣款与商品回读；仅限当期适配'),
                ('planned','公开接收包独立自动搬店命令未接入'))),
    Goal('base', '按本机方案管理基建、生产和轮班',
         {'action': 'routine'}, '动态333玩家在接入确认单选择trade_first=true，优先贸易站，条件不足才用制造站；不改旧选择。action也可为trust或drones。',
         ('基建','贸易站优先','交易站优先','无人机优先交易站')),
    Goal('sss', '完成保全派驻和本周期奖励', {},
         '独立保全模块；按本机作业内部串联编队、战斗、结算和周期领奖',manual='sss-formation-bridge.md'),
    Goal('roguelike', '肉鸽刷经验并在结算后领奖加点，或只处理已有奖励/加点',
         {'theme': 'Sami', 'mode': 'rewards'},
         'mode为experience/rewards/growth；银凇持续刷经验需core_char、squad、roles、deadline。先核主题与目标，不把非银凇请求套到默认刷分。',
         ('肉鸽','肉鸽加点','肉鸽领奖','结算后继续刷肉鸽','黑流加点','黑流树海加点'),manual='roguelike-rewards.md'),
    Goal('blackflow', '沉沦者的黑流树海：区分新开、结算服务和未结旧档', {},
         '公开持续刷分命令未接黑流，不用银凇替代；旧档未结不自动重开、放弃或试验性接战。',
         ('黑流','黑流树海','刷黑流树海','沉沦者的黑流树海'),
         '新开局按本机 MAA 黑流常规探索；已有同主题旧档只保留，等待已验证的续打入口或玩家决定。',
         manual='roguelike-mode-and-extension.md',
         parts=(('verified','无旧档的正常 MAA 探索已实机核过开场、结算'),
                ('verified','黑流独立加点：指定 roguelike、theme=BlackFlow、mode=growth；按分支核对节点点亮'),
                ('testing','工程端实测每五局检查加点、收菜后续刷；公开包未开放黑流连续宿主'),
                ('planned','未结旧档的安全续打，见 blackflow-resume'))),
    Goal('blackflow-resume', '同一黑流存档安全续打', {},
         '未有已验入口，不用普通新开流程接旧档。',
         ('黑流旧档续打','接着打黑流旧档'),
         '只读当前存档及原回执；不提交探索、开始新局或自动放弃',
         manual='roguelike-mode-and-extension.md',phase='planned'),
    Goal('reclamation', '生息演算刷分或领取已有繁荣奖励',
         {'mode': 'rewards'}, '刷分mode=score并指定cycles；未覆盖兑换选择交AI',manual='progress-modules.md',
         phase='testing',parts=(('verified','已验奖励页读取及空待领，不冒报有新增兑换'),)),
    Goal('stronghold-badges','卫戍协议刷策略角标（使用 MAA 桌面版）',{},'小工具 → 牛杂 → 卫戍协议 → 刷角标；接收端自动执行尚未放行',
         manual='stronghold-protocol.md',
         parts=(('verified','默认终端主题、官方 GUI 规程序列Ⅰ个人极速模拟金标'),
                ('testing','接收端自动提交；暂不放行直连核心替代 GUI'))),
    Goal('stronghold', '卫戍协议刷积分（使用 MAA 桌面版）', {}, '小工具 → 牛杂 → 卫戍协议 → 刷分；不自动清店',
         manual='stronghold-protocol.md',phase='testing'),
    Goal('paradox', '打一个未通过的悖论模拟，或盘点本账号并连续清理', {}, '默认一次；--all 清已开放未通，--all --limit 3 核实三名。只看真实账号状态，不自动练级。',
         ('悖论模拟','打悖论','打未通过的悖论模拟'),manual='paradox-simulation.md',phase='testing',
         parts=(('verified','有适配作业的单人及具名批量通关，不证明全账号已清'),)),
    Goal('training', '按指定干员和顺序完成技能专精培养', {},
         '已有会话先读 status；用本机培养计划时先查训练室：本人同技能已有正计时就等；他人在训不替换；开训不等于专三。Beta',
         ('技能专精','专精续训'),manual='operator-and-voucher-interfaces.md',phase='testing',
         parts=(('verified','本人、同技能及实图正计时可证开训，不报已专三'),)),
    Goal('training-status', '只查专精计划或本次训练状态，不开训', {},
         '本机计划说明排了谁，不证明游戏里已开训。',
         ('查专精队列','查看专精队列','专精进度'),
         '有原会话用 ark.py status --output 原目录；只查计划读本机 runtime_state/operator_training_plan.json，没有实况就说明未核',
         manual='operator-and-voucher-interfaces.md'),
    Goal('module', '处理指定干员模组任务、解锁和目标等级',
         {}, '无参数看计划；--action inspect 盘点本人持有和模组条件；--operator 点名按 --level 1/2/3 验收。--all 批量排除已开者；--preset zizai 可按挂机流优先；--prepare 才补精英等级，--missions 才执行已适配任务。',
         ('干员模组','开模组','检查模组','批量检查模组'),manual='operator-and-voucher-interfaces.md',phase='testing',
         parts=(('verified','已适配的具名分支开通、升级及批量去重'),
                ('testing','新分支及缺材链须按原作业与目标阶数单独核验'))),
    Goal('vouchers', '凭证商店观察、整套黄票规划或具名红票兑换',
         {'action': 'inspect'}, 'action 为 inspect/plan-yellow/chip-catalyst/material-routes/gui-plan；gui-plan 只列官方工具、货币和条件，不购买',
         manual='operator-and-voucher-interfaces.md',
         parts=(('verified','查看和预算规划与购买分开'),
                ('testing','具名红票芯片助剂需要明确授权和同次账单'),
                ('planned','接收包通用绿票、黄票自动购买未接入'))),
    Goal('mainline', '推进用户指定的主线目标关卡',
         {'stage': '', 'layer': 'normal', 'max_attempts': 5},
         '第1至9章点名普通单关。若只检查高章地图，用 inspect_stages 指定同章可见关号，按标准→磨难核对详情后恢复原环境，不开战。',
         parts=(('verified','第1至9章普通单关'),('testing','第10至14章均已实测代表节点切换，仅核对同章可见节点，不含高章战斗'))),
)
BY_GOAL = {g.id: g for g in GOALS}
BY_GOAL['module-queue']=BY_GOAL['module']  # accepted for old callers, not advertised
EXECUTABLE_CHOICES=tuple(k for k,g in BY_GOAL.items() if not g.guide and g.phase!='planned')


def resolve_name(query):
    """Exact aliases only; this lookup never fills inputs or dispatches."""
    def key(s):
        return unicodedata.normalize('NFKC',s).strip().casefold().strip(' ?!。！？，,')
    wanted=key(query)
    direct=BY_GOAL.get(wanted)
    if direct:return direct.id
    found=[g.id for g in GOALS if any(wanted==key(a) for a in g.aliases)]
    if len(found)==1:return found[0]
    return None


def menu():
    return [{k:r[k] for k in ('id','summary','phase','callable','next') if k in r}
            for r in describe() if r['phase']!='planned']


def describe(goal=None):
    rows = GOALS if goal is None else (BY_GOAL[goal],)
    output = [dict(asdict(g), command='python ark.py run ' + g.id +
        (' --inputs <目标参数JSON>' if g.template else ''),
        internal_steps='脚本自行安排；截图/OCR/准备/返回/提交/核验不是用户任务') for g in rows]
    for row in output:
        row['manual']='references/'+row['manual']  # relative to Skill root
        row['parts']=[dict(phase=phase,scope=scope) for phase,scope in row['parts']]
        guide=row.pop('guide')
        if guide:
            row.update(command=None,callable=False,next=guide)
            row.pop('internal_steps')
            if row['id'] in ('activity-store','blackflow'):row['backend']='maa_gui'
        if row['id'] in ('stronghold','stronghold-badges'):
            row.update(locate='python ark.py locate '+row['id'],scope='只定位已打开的空闲 MAA，未提交战斗或兑换')
        if row['id'] == 'stronghold-badges':
            row.update(command=None, callable=False, backend='maa_gui', next='MAA.exe → 小工具 → 牛杂 → 卫戍协议 → 刷角标（完整通关）')
        if row['id'] == 'daily':
            row.update(custom_command='python ark.py run daily --inputs <日常模块JSON>',
                selectable_modules=[k for k in DAILY_MODULES if k!='module-queue'],
                custom_example={'modules': ['base', 'recruit', 'mall', 'award']},
                module_parameters='每项可为task字符串或{task,inputs,enabled}；只执行启用项并保留数组顺序。默认MAA参数沿本机配置，不默默忽略未支持的临时参数。',
                finish='首次交接配置的自选日常成功后自动补收并退出；显式留场或旧配置用finish收尾')
        if row['id'] == 'stronghold':
            row.update(command=None, callable=False, backend='maa_gui', next='MAA.exe → 小工具 → 牛杂 → 卫戍协议 → 刷分')
            row['unsupported_options'] = '当前宿主未接入自定义干员/难度；带此类参数会明确拒绝，不执行默认策略替代'
        if row['id']=='module':
            row['examples']={'只查账号，不消费':'python ark.py run module --action inspect',
                 '点名做任务并开三级':'python ark.py run module --operator 娜仁图亚 --level 3 --missions --prepare',
                 '只处理点名的两人':'python ark.py run module --operators 干员甲 干员乙 --level 1 --missions',
                 '挂机阵容优先，至多三名开一阶':'python ark.py run module --all --preset zizai --limit 3 --missions --prepare'}
            row['verify']='按玩家所选等级验收。普通等级、精英阶段及模组阶数是三种数值；待核不等于未开。'
        if row['id']=='paradox':
            row['examples']={'一个未通':'python ark.py run paradox','清理已开放未通':'python ark.py run paradox --all',
                 '先核三名':'python ark.py run paradox --all --limit 3',
                 '明确为一人补开通条件':'python ark.py run paradox --operator 暗索 --prepare'}
            row['verify']='以真实账号、未通状态和结算为准；请求三名不代表全清。不会按模组门槛为悖论升到50或60。'
    return output


def compile_goal(goal, inputs):
    """Translate intent to existing operations, without asking AI to assemble."""
    if goal not in BY_GOAL or not isinstance(inputs, dict):
        raise ValueError('请选择list中的业务目标，参数为JSON对象')
    if BY_GOAL[goal].guide or BY_GOAL[goal].phase=='planned':
        raise ValueError('此目标只有入口说明；用 ark.py describe 查询，不会改跑其他目标')
    value = dict(inputs)
    if goal=='mechanist':
        return 'goal.mechanist', value
    if goal == 'daily':
        if not value:
            return 'daily.full', {}
        if set(value) != {'modules'}:
            raise ValueError('自定义日常使用modules数组；每项可为任务名或{task,inputs,enabled}，不回退完整日常')
        daily_steps(value['modules'])
        return 'daily.custom', value
    if goal == 'stronghold' and value:
        raise ValueError('当前卫戍单轮宿主尚未接入自定义阵容/难度参数；不丢弃用户选择后执行默认策略')
    direct = {'stronghold-badges':'spa.badges', 'module-queue':'operator.modules', 'paradox': 'operator.paradox', 'annihilation': 'weekly.annihilation',
              'stronghold': 'spa.trial', 'training': 'operator.training', 'mainline': 'mainline.stage'}
    if goal=='paradox' and ('operator' in value or 'prepare' in value):
        if set(value)!={'operator','prepare'} or value.get('prepare') is not True or not isinstance(value.get('operator'),str) or not value['operator'].strip():
            raise ValueError('点名补悖论门槛须同时指定 --operator 干员 --prepare；不与 --all 混用')
        return 'operator.paradox.prepare',value
    if goal=='mainline' and 'inspect_stages' in value:
        return 'mainline.inspect',value
    if goal in direct:
        return direct[goal], value
    if goal == 'event':
        return 'goal.event', value
    if goal == 'activity-rewards':
        return 'goal.activity_rewards', value
    if goal == 'base':
        action = value.pop('action', 'routine')
        task = {'routine': 'goal.base', 'trust': 'base.room.trust', 'drones': 'base.drones'}.get(action)
        if not task:
            raise ValueError('基建目标为routine/trust/drones；整套活动室升级仍为扩展接口')
        return task, value
    if goal == 'sss':
        if value.pop('formation_only', False) is not False:
            raise ValueError('仅编队为内部调试接口，不自动把旧仅编队请求改成战斗；公共sss执行完整保全流程')
        return 'periodic.sss', value
    if goal == 'farm':
        kind = value.pop('kind', 'event')
        if kind not in ('event', 'resource'):
            raise ValueError('刷取kind为event或resource')
        return ('goal.event_farm' if kind == 'event' else 'resource.farm'), value
    if goal == 'roguelike':
        mode = value.pop('mode', 'experience')
        if mode == 'experience':
            if value.pop('theme', 'Sami') != 'Sami':
                raise ValueError('当前公共持续刷分宿主适配Sami；其他主题通过已有原生接口/AI扩展，不擅自换主题')
            return 'roguelike.long', value
        if mode not in ('rewards', 'growth'):
            raise ValueError('肉鸽mode为experience/rewards/growth')
        return 'roguelike.' + mode, value
    if goal == 'reclamation':
        mode = value.pop('mode', 'rewards')
        if mode not in ('rewards', 'score'):
            raise ValueError('生息演算mode为rewards或score')
        return ('reclamation.rewards' if mode == 'rewards' else 'reclamation.run'), value
    if goal == 'module':
        from player_module_v1 import route
        return route(value)
    if goal == 'vouchers':
        action = value.pop('action', 'inspect')
        if action=='gui-plan':
            if set(value)-{'feature'}:raise ValueError('gui-plan 只接受 feature，不执行购买或培养')
            return 'vouchers.gui.plan',{'feature':value.get('feature','all')}
        task = {'inspect': 'vouchers.inspect', 'plan-yellow': 'vouchers.yellow.plan','material-routes':'vouchers.material.plan',
                'chip-catalyst': 'goal.red_catalyst'}.get(action)
        if not task:
            raise ValueError('凭证目标为inspect/plan-yellow/chip-catalyst/material-routes')
        return task, value
    raise ValueError('业务目标尚未接入')


DAILY_MODULES = {
    'paradox': (None, 'paradox'),
    'module': ('operator.modules', None),
    'module-queue': ('operator.modules', None),
    'startup': ('daily.startup', None),
    'annihilation': ('weekly.annihilation', None),
    'event': (None, 'event'),
    'farm': (None, 'farm'),
    'activity-rewards': (None, 'activity-rewards'),
    'base': (None, 'base'),
    'recruit': ('daily.recruit', None),
    'mall': ('daily.mall', None),
    'award': ('daily.award', None),
    'sss': ('periodic.sss', None),
    'training': ('operator.training', None),
}


def daily_steps(modules, prefix='requested'):
    """Compile player module choices, not a second daily business algorithm."""
    from receiver_catalog_v1 import validate
    if not isinstance(modules, list) or not modules:
        raise ValueError('自定义日常modules须为非空数组；不自动补成默认日常')
    result = []
    for index, item in enumerate(modules):
        row = {'task': item} if isinstance(item, str) else item
        if not isinstance(row, dict) or set(row) - {'task', 'inputs', 'enabled'}:
            raise ValueError('日常模块使用任务名或{task,inputs,enabled}')
        if type(row.get('enabled', True)) is not bool:
            raise ValueError('enabled须为true或false')
        name = row.get('task')
        if name not in DAILY_MODULES:
            raise ValueError('该任务不在可组合日常模块中：' + str(name))
        if row.get('enabled', True) is False:
            continue
        params = row.get('inputs', {})
        if not isinstance(params, dict):
            raise ValueError('模块inputs须为JSON对象')
        task, public_goal = DAILY_MODULES[name]
        if name=='module' and params:public_goal='module'
        if public_goal:
            task, params = compile_goal(public_goal, params)
        elif params:
            raise ValueError(name + '当前读取本机MAA/任务配置，不支持临时inputs；不静默忽略参数')
        validate(task, params)
        result.append(dict(key=f'{prefix}_{index + 1}', task=task, inputs=params))
    if not result:
        raise ValueError('没有启用任何日常模块；不自动启动默认日常')
    return result


def goal_steps(task, inputs, prefix='requested'):
    if task == 'daily.custom':
        return daily_steps(inputs['modules'], prefix)
    if task in ('base.infrast', 'daily.final'):
        return [dict(key=prefix + '_base_plan', task='base.prepare'),
                dict(key=prefix, task=task, inputs=inputs, requires=[prefix + '_base_plan'])]
    return [dict(key=prefix, task=task, inputs=inputs)]
