"""Presentation only: display evidence provided by the caller, never probe the game."""
from contextlib import contextmanager
from pathlib import Path
import os
import re
import subprocess
from datetime import datetime,timedelta
import json
from unittest.mock import patch


def launch(mode, path=None, *, pipe=False, env=None):
    shell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    cmd=[str(shell),'-NoLogo','-NoProfile','-NonInteractive','-STA','-ExecutionPolicy','Bypass',
         '-File',str(Path(__file__).with_name('ark_window_style.ps1')),mode]
    if path is not None:cmd.append(str(path))
    return subprocess.Popen(cmd,stdin=subprocess.PIPE if pipe else subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,env=env,text=True,encoding='utf-8')


def display_line(line):
    match=re.match(r'^\[(\d\d:\d\d:\d\d)\](?:\[(INFO|WARN|ERROR|DEBUG)\])?\s*(.*)$',line)
    stamp,level,body=match.groups() if match else ('','',line)
    counts=re.search(r"第(\d+)轮奖励增长:.*→\s*\{'strip': (\d+), 'device': (\d+)\}",body)
    if counts:body='第{}轮报酬　增补条 {}/60 · 增补仪 {}/24'.format(*counts.groups())
    elif (job:=re.search(r'作业路径已后台写入并校验:\s*SSS_([^_]+)_',body)):
        body=job[1]+'：保全作业已校验'
    elif 'SSS Copilot当前全阶段实体通关完成' in body:body='本轮保全全阶段通关'
    elif '终端已核验快捷卡' in body and '仍未找到明确保全入口' in body:body='保全入口未确认'
    elif '最终日常刷新边界：只接受' in body:body='转入最终日常收尾'
    return [stamp,level or 'INFO',body]


def report_sections(payload):
    """Every non-title prose line remains visible, including unknown modules."""
    groups={}
    def put(section,line):
        if line not in groups.setdefault(section,[]):groups[section].append(line)
    for line in str(payload.get('message') or '').splitlines():
        s=line.strip()
        if not s or s==payload.get('title'):continue
        if s.startswith(('时间：','签到活动已结束，跳过：')):continue
        # Remove only the historical enumeration, never this run's new clears or blockers.
        code=r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+'
        s=re.sub(r'已有(?:普通关|突袭关)?通关记录[：:]\s*'+code+r'(?:\s*(?:[、,，]|至)\s*'+code+r')*\s*(?:[；;]|(?=[。]?$))','',s)
        if s.startswith('活动') and s.endswith('：本轮没有新增首通记录。'):
            s='活动进展　'+s[2:].split('：',1)[0]+' · 本轮无新增首通'
        if s.startswith(('日常已做：','已核实：','已确认日常：')) and not any(x in s for x in ('没有可确认','尚未','暂无','未核验','待核验')):
            for label in s.split('：',1)[1].strip('。').split('、'):
                if label:
                    if label=='启动/签到':label='登录'
                    put('基建与收尾' if any(k in label for k in ('基建规划','补领','首页')) else '日常清单',label+'　已完成')
            continue
        if s.startswith(('待处理：','未完成或未核实：','仍在训练：','未完成/需要处理','需要处理：','下一关：','未执行：')):
            group='后续跟进'
        elif (s.startswith(('活动复刻：','活动进展　','余额实测于','最终余额实测于')) or any(x in s for x in ('理智','掉落','作战','刷取','材料到账','周剿灭'))) and not s.startswith('最终补领'):group='作战与资源'
        elif any(x in s for x in ('无人机','基建','关闭','收尾','生产线','搓玉')) and not s.startswith(('已核实：','日常已做：')):group='基建与收尾'
        else:group='日常清单'
        put(group,s)
    for section,lines in (payload.get('extra_sections') or {}).items():
        for s in lines:put(section,s)
    return [[k,groups[k]] for k in ('作战与资源','日常清单','基建与收尾','后续跟进') if groups.get(k)]


def compact_resources(lines, usage):
    stages={}
    drops=[]
    for s in lines:
        row=re.fullmatch(r'本轮实际刷取：([\w-]+)×(\d+)，消耗(\d+)理智。',s)
        if row:stages[row[1]]=(int(row[2]),int(row[3]))
        if s.startswith('结算掉落 · ') and '　' in s:drops.append(s.split('　',1)[1])
    known={re.sub(r'\s','',item) for batch in drops for item in batch.split('、')}
    main={re.sub(r'\s','',item) for line in lines if line.startswith('本轮主要材料到账：')
          for item in line.split('：',1)[1].strip('。').split('、')}
    stamps=[m[1] for line in lines if (m:=re.fullmatch(r'(?:最终)?余额实测于\d{4}-\d\d-\d\dT(\d\d:\d\d:\d\d)，之后(?:自然)?恢复不计入(?:本次|该)读数。',line))]
    balances=[m for line in lines if (m:=re.fullmatch(r'实时理智：\d+\s*→\s*(\d+/\d+)。',line))]
    result=[]
    for s in lines:
        replay=re.fullmatch(r'活动复刻：(.+)，本轮结算 (\d+) 场，消耗 (\d+) 理智。',s)
        if replay and usage and usage.split(' / ')[0]==replay[3]:
            s=f'复刻进度　{replay[1]} · 本轮结算 {replay[2]} 场'
        if len(balances)==1 and s.startswith('理智余额：') and (
                s.split('：',1)[1].replace(' ','')==balances[0][0].split('：',1)[1].replace(' ','')):continue
        row=re.fullmatch(r'本轮实际刷取：([\w-]+)×(\d+)，消耗(\d+)理智。',s)
        if row and usage and len(stages)==1 and usage.split(' / ')[0]==row[3]:
            s=f'本轮刷取　{row[1]} ×{row[2]}'
        duplicate=re.fullmatch(r'([\w-]+)：(\d+)次，扣除(\d+)理智。',s)
        if duplicate and stages.get(duplicate[1])==(int(duplicate[2]),int(duplicate[3])):continue
        total=re.fullmatch(r'本轮已核实作战合计：(\d+)次，净消耗(\d+)理智。',s)
        if total and stages and sum(n for n,_ in stages.values())==int(total[1]) and sum(c for _,c in stages.values())==int(total[2]):continue
        gate=re.fullmatch(r'([\w-]+)：详情已确认三星；单次(\d+)理智。',s)
        if gate and gate[1] in stages and stages[gate[1]][0]*int(gate[2])==stages[gate[1]][1]:continue
        subset=re.fullmatch(r'已识别掉落：(.+)。',s)
        if subset and all(re.sub(r'\s','',item) in known for item in subset[1].split('、')):continue
        if s.startswith('本轮主要材料到账：'):s='主要材料　'+s.split('：',1)[1].rstrip('。')
        if s.startswith('结算掉落 · ') and len(drops)==1 and '　' in s:
            rest=[v for v in drops[0].split('、') if re.sub(r'\s','',v) not in main]
            if not rest:continue
            s=('其他掉落' if main and main<=known else '结算掉落')+'　'+'、'.join(rest)
        if usage and len(balances)==1 and len(stamps)==1:
            if s==balances[0][0] and s.split('：')[1].split('→')[0].strip()==usage.split(' / ')[-1]:
                s='收尾理智　'+balances[0][1]+'（'+stamps[0]+' 实测）'
            if s.startswith(('余额实测于','最终余额实测于')) and any(x.startswith('收尾理智　') for x in result):continue
        result.append(s)
    rank=('本轮刷取','复刻进度','此前作战','理智消耗','收尾理智','主要材料','其他掉落','结算掉落','周剿灭','活动进展')
    return sorted(result,key=lambda s:next((i for i,k in enumerate(rank) if s.startswith(k)),len(rank)))


def opening_sanity(report,base=None):
    """Game day starts at 04:00 CN. An account limit or a later login is not the opening balance."""
    def measured(ledger):
        obs=(ledger.get('observations') or {}).get('start') or {}
        n=obs.get('value')
        return n if obs.get('verified') is True and type(n) is int and n>=0 else None
    ledger=report.get('execution_accounting') or {}
    run=ledger.get('run_id') or ''
    target=(report.get('run_summary') or {}).get('game_runtime_target') or {}
    match=re.fullmatch(r'daily-(\d{8})-(\d{6})-[\w-]+',run)
    if base and match:
        try:at=datetime.strptime(''.join(match.groups()),'%Y%m%d%H%M%S')
        except ValueError:return None
        day=(at-timedelta(hours=4)).replace(hour=4,minute=0,second=0)
        lo='daily-'+day.strftime('%Y%m%d-%H%M%S')
        folder=Path(base)/'outputs/run_manifests'
        paths={p for date in (day,at) for p in folder.glob('daily-'+date.strftime('%Y%m%d')+'-*.json') if lo<=p.stem<run}
        for path in sorted(paths):
            try:r=json.loads(path.read_text(encoding='utf-8-sig'))
            except (ValueError,OSError):return None
            if r.get('module_context') or not re.fullmatch(r'run_daily_v\d+\.py --mode full',r.get('entrypoint') or ''):continue
            other=(r.get('run_summary') or {}).get('game_runtime_target') or {}
            keys=('created_timestamp','package')
            if not all(target.get(k) and other.get(k) for k in keys):return None
            if any(target[k]!=other[k] for k in keys):continue
            old=r.get('execution_accounting') or {}
            return measured(old) if old.get('run_id')==r.get('run_id')==path.stem else None
    if report.get('same_day_continuation_source'):return None  # never substitute the resumed balance
    return measured(ledger)


def presentation(payload):
    original=str(payload.get('message') or '')
    marker='—— Skill 更新提示（不影响今日结果）——'
    body,sep,notice=original.partition(marker)
    update=None
    if sep:
        v=re.search(r'方舟自动化 Skill 有新版本：\s*(v?\d+\.\d+\.\d+)\s*→\s*(v?\d+\.\d+\.\d+)。',notice)
        if v:
            url=f'https://github.com/EagleRanger/maa-arknights-ai-automation/releases/tag/{v[2]}'
            if notice.strip().endswith('更新说明：'+url):
                update=dict(installed=v[1],version=v[2],url=url)
    sections=report_sections(dict(payload,message=body if update else original))
    if 'sanity_usage' in payload and '作战与资源' not in dict(sections):sections.insert(0,['作战与资源',[]])
    completed={s.split('　',1)[0] for _,items in sections for s in items if s.endswith('　已完成')}
    headline='常规日常已完成' if all(completed & aliases for aliases in
        ({'登录','启动/常规登录','启动/签到'},{'基建换班'},{'招募','公开招募'},{'信用商店'},{'任务领奖','任务奖励领取'})) else ''
    follow=dict(sections).get('后续跟进',[])
    if len(follow)>1 and '待处理：无已知未完成项' in follow:follow.remove('待处理：无已知未完成项')
    # One line may aggregate multiple problems; do not invent a count for it.
    badge='有后续事项' if follow and not all('无已知未完成项' in s for s in follow) else ''
    if badge and all(s.startswith(('未完成或未核实：','仍在训练：')) for s in follow):
        items=[i for s in follow for i in s.split('：',1)[1].split('，')[0].strip('。').split('、') if i]
        if items:badge=f'{len(set(items))} 项跟进'
    footer=''
    for group,lines in sections:
        for s in lines[:]:
            if s=='基建已换班。' and '基建换班' in completed:
                lines.remove(s)
            elif s in ('游戏、MAA 和模拟器已关闭。','游戏和自动化已关闭。'):
                footer=s.rstrip('。');lines.remove(s)
            elif s.startswith('上一段已核实作战：'):
                lines[lines.index(s)]='此前作战　'+s.split('：',1)[1].replace('（不重复计数）。','')
        if group=='作战与资源':
            lines[:]=compact_resources(lines,payload.get('sanity_usage'))
            # Only place the cost alongside the stage if both refer to the same single stage.
            prior=[s for s in lines if s.startswith('此前作战　')]
            cost=[s for s in lines if s.startswith('此前理智消耗　')]
            if len(prior)==len(cost)==1:
                match=re.fullmatch(r'此前作战　([A-Za-z0-9-]+)×\d+',prior[0])
                amount=re.fullmatch(r'此前理智消耗　([A-Za-z0-9-]+) · (\d+)',cost[0])
                if match and amount and match[1]==amount[1]:
                    lines.remove(cost[0])
                    if 'sanity_usage' not in payload:lines.insert(lines.index(prior[0])+1,'理智消耗　'+amount[2])
            if 'sanity_usage' in payload:
                lines.insert(1 if lines else 0,'理智消耗　'+payload['sanity_usage'])
    details=payload.get('details') or original
    if update and marker not in details:details+='\n\n'+marker+notice
    audit=[]
    for group,prefixes in [('关卡核验',('详情已确认三星',)),('作战对账',('本轮已核实作战合计：','已识别掉落：')),
                           ('理智读数',('余额实测于','最终余额实测于','实时理智：'))]:
        rows=[s for s in original.splitlines() if any(p in s for p in prefixes)]
        if rows:audit.append([group,rows])
    return dict(payload,sections=[s for s in sections if s[1]],detail_groups=audit,headline=headline,badge=badge,footer_status=footer,
                update_notice=update,details=details)
