"""Per-charId observed state in AccountProgress, never a goal or spend authority."""
from datetime import datetime, timezone
from pathlib import Path
import re

from account_progress_v1 import AccountProgress, digest, now

SCHEMA = 1
CHAR = re.compile(r'char_[0-9]+_[a-zA-Z0-9_]+\Z')
BRANCH = re.compile(r'[A-Z0-9]{2,6}-[A-ZΔ]\Z')


def store_for(app, identity):
    return AccountProgress(Path(app.BASE) / 'runtime_state/accounts', identity)


def _time(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError('operator evidence requires a timezone')
    return parsed.astimezone(timezone.utc)


def _valid_proofs(store, refs):
    try:
        if not refs:
            return False
        for ref in refs:
            path = (store.folder / ref['path']).resolve()
            path.relative_to(store.folder.resolve())
            if digest(path) != ref['sha256']:
                return False
        return True
    except (OSError, KeyError, ValueError, TypeError):
        return False


def _operators(data):
    block = data.setdefault('operator_progress', dict(schema_version=SCHEMA, operators={}))
    if block.get('schema_version') != SCHEMA:
        raise ValueError('operator progress schema mismatch')
    return block


def _origin(store, data, *, source, version, observed_at, evidence, identity_evidence):
    stamp = (_time(observed_at) if observed_at else _time(now())).isoformat()
    refs = store.evidence(evidence)
    id_refs = store.evidence(identity_evidence)
    # Indirection avoids repeating four home frames and one callback 431 times.
    from hashlib import sha256
    import json
    value = dict(source=source, source_version=version, observed_at=stamp,
                 evidence=refs, identity_evidence=id_refs)
    ref = sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    _operators(data).setdefault('observations', {})[ref] = value
    return ref


def _slot(data, char_id, name):
    if not isinstance(char_id, str) or not CHAR.fullmatch(char_id) or not isinstance(name, str) or not name.strip():
        raise ValueError('verified charId and name required')
    return _operators(data)['operators'].setdefault(char_id, dict(charId=char_id, name=name))


def _merge(data, subject, field, value, ref, *, rank=None):
    if value is None:
        return
    prev = subject.get(field)
    refs = _operators(data)['observations']
    if prev:
        older = _time(refs[ref]['observed_at']) < _time(refs[prev['observation']]['observed_at'])
        if older:
            return
        if rank and rank(value) < rank(prev['value']):
            return
    subject[field] = dict(value=value, observation=ref)


def record_box(store, packet, *, observed_at=None):
    """Called only after this native scan has verified the same account twice."""
    if packet['account'] != store.identity or not packet.get('own_opers'):
        raise ValueError('Box account mismatch or empty roster')
    rows = packet['own_opers']
    seen = set()
    for op in rows:
        cid = op.get('id')
        if (cid in seen or not isinstance(cid, str) or not CHAR.fullmatch(cid)
                or not isinstance(op.get('name'), str) or not op['name'].strip()
                or op.get('own') is not True):
            raise ValueError('Box row identity unverified')
        seen.add(cid)
    data = store.read()
    ref = _origin(store, data, source='MAA.OperBox', version=packet.get('source_version') or 'OperBoxInfo/v1',
                  observed_at=observed_at or packet.get('observed_at'), evidence=[packet['evidence']],
                  identity_evidence=packet['identity_evidence'])
    block = _operators(data)
    _merge(data, block, 'last_box', len(rows), ref)
    for op in rows:
        row = _slot(data, op['id'], op['name'])
        _merge(data, row, 'owned', True, ref)
        e, lv, p = op.get('elite'), op.get('level'), op.get('potential')
        if type(e) is int and 0 <= e <= 2 and type(lv) is int and 1 <= lv <= 90:
            _merge(data, row, 'growth', dict(elite=e, level=lv), ref, rank=lambda v: (v['elite'],v['level']))
        if type(p) is int and 1 <= p <= 6:
            _merge(data, row, 'potential', p, ref, rank=int)
    store.write(data)
    return str(store.path)


def record_growth(store, *, char_id, name, elite, level, evidence, identity_evidence, observed_at=None):
    """Read back an actual independently identified profile, never a target/quote."""
    if type(elite) is not int or not 0 <= elite <= 2 or type(level) is not int or not 1 <= level <= 90:
        raise ValueError('invalid actual elite/level')
    data = store.read()
    row = _slot(data, char_id, name)
    ref = _origin(store, data, source='operator.profile', version='operator-profile/v1',
                  observed_at=observed_at, evidence=evidence, identity_evidence=identity_evidence)
    _merge(data, row, 'owned', True, ref)
    _merge(data, row, 'growth', dict(elite=elite,level=level), ref, rank=lambda v: (v['elite'],v['level']))
    store.write(data)


def record_module(store, *, char_id, name, branch, title, level, evidence, identity_evidence, observed_at=None):
    if (not BRANCH.fullmatch(branch) or title is not None and (not isinstance(title, str) or not title.strip())
            or type(level) is not int or not 0 <= level <= 3):
        raise ValueError('verified named module branch and actual level required')
    data = store.read()
    row = _slot(data, char_id, name)
    ref = _origin(store, data, source='operator.module', version='named-branch/v1',
                  observed_at=observed_at, evidence=evidence, identity_evidence=identity_evidence)
    _merge(data, row, 'owned', True, ref)
    branch_rows=row.setdefault('modules', {})
    _merge(data, branch_rows, branch, dict(level=level,title=title), ref, rank=lambda v:v['level'])
    store.write(data)


def record_mastery(store, *, char_id, name, skill, mastery, evidence, identity_evidence, observed_at=None):
    if type(skill) is not int or not 1 <= skill <= 3 or type(mastery) is not int or not 0 <= mastery <= 3:
        raise ValueError('verified skill index and mastery required')
    data = store.read()
    row = _slot(data, char_id, name)
    ref = _origin(store, data, source='MAA.OperProgress', version='mastery-v1',
                  observed_at=observed_at, evidence=evidence, identity_evidence=identity_evidence)
    _merge(data, row,'owned',True,ref)
    _merge(data, row.setdefault('mastery', {}), f'S{skill}', mastery, ref, rank=int)
    store.write(data)


def read_operator_progress(store, *, name=None, char_id=None):
    """Verified persistent observations; old 0..2 are not today's exact state."""
    data = store.read()
    block = data.get('operator_progress', {})
    if block and block.get('schema_version') != SCHEMA:
        raise ValueError('operator progress schema mismatch')
    index = block.get('observations', {})
    verified_refs = {}
    def project(cell):
        if not cell:
            return None
        key = cell['observation']
        if key not in verified_refs:
            obs = index.get(key)
            verified_refs[key] = obs if (obs and _valid_proofs(store, obs['evidence'])
                                        and _valid_proofs(store, obs['identity_evidence'])) else None
        if obs := verified_refs[key]:
            return dict(value=cell['value'], observation=obs)
        return None
    queried = {}
    people = block.get('operators', {})
    name_count = {}
    for row in people.values():
        name_count[row['name']] = name_count.get(row['name'],0)+1
    legacy = {}
    for fact in data['facts'].values():
        if fact.get('theme') in ('Operators','OperatorProfile'):
            owner,_,tail = fact['capability'].rpartition(':')
            if owner and tail:
                legacy.setdefault(owner,[]).append((fact,tail))
    for cid,row in people.items():
        if (name and row['name'] != name) or (char_id and cid != char_id):
            continue
        owned = project(row.get('owned'))
        if not owned:
            continue
        growth = project(row.get('growth'))
        potential = project(row.get('potential'))
        skills = {f'S{v}':project(row.get('mastery',{}).get(f'S{v}')) for v in (1,2,3)}
        mods = {k:p for k,cell in row.get('modules',{}).items() if (p:=project(cell))}
        # Only unambiguous names can bind historical name-only facts. Keep the
        # original evidence, rather than making today's Box the age of mastery.
        for fact,tail in legacy.get(row['name'], ()) if name_count[row['name']]==1 else ():
            revision=fact['revision']
            if (fact['theme'],revision) not in {('Operators','mastery-v1'),('OperatorProfile','operator-detail-v1')}:
                continue
            proof=store.decision(theme=fact['theme'],capability=fact['capability'],revision=revision).get('fact')
            if not proof or fact['total']!=3 or proof.get('capability')!=fact['capability']:
                continue
            lv=fact['progress']
            obs=dict(source='AccountProgress.facts',source_version=revision,observed_at=fact['observed_at'],
                     evidence=fact['evidence'],identity_evidence=fact.get('identity_evidence') or data.get('identity_evidence'))
            if re.fullmatch(r'skill[123]',tail) and fact['theme']=='Operators':
                key='S'+tail[-1]
                if not skills[key] or lv>skills[key]['value']:skills[key]=dict(value=lv,observation=obs)
            elif fact['theme']=='OperatorProfile' and re.fullmatch(r'[A-Z0-9]{2,6}[A-ZΔ]',tail):
                key=tail[:-1]+'-'+tail[-1]
                if key not in mods or lv>mods[key]['value']['level']:
                    mods[key]=dict(value=dict(level=lv,title=mods.get(key,{}).get('value',{}).get('title')),observation=obs)
        for item in list(filter(None,skills.values()))+list(mods.values()):
            skill=type(item['value']) is int
            lv=item['value'] if skill else item['value']['level']
            item.update(state='maximum_verified' if lv==3 else 'known_minimum' if lv>0 else
                        'untrained_when_observed' if skill else 'unopened_when_observed',
                        current_exact=3 if lv==3 else None,minimum=lv if lv>0 else None)
        queried[cid]=dict(charId=cid,name=row['name'],owned=owned,growth=growth,potential=potential,
                          skill_mastery=skills,modules=mods,
                          missing_module_branch_state='unknown')
    return dict(account=store.identity,schema_version=SCHEMA,last_box=project(block.get('last_box')),
                operators=queried,evidence_store=str(store.path),game_actions=0)


def known_module(store, char_id, branch, title):
    """Only a same-charId, same-title positive observation can suppress work."""
    data=store.read()
    block=data.get('operator_progress', {})
    row=block.get('operators', {}).get(char_id, {})
    entry=row.get('modules', {}).get(branch)
    if not entry or entry['value'].get('title') not in (None,title) or not entry['value']['level']:
        return None
    obs=block.get('observations', {}).get(entry['observation'], {})
    if _valid_proofs(store,obs.get('evidence')) and _valid_proofs(store,obs.get('identity_evidence')):
        return entry['value']['level']
