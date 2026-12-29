"""Explicit task dispatch; workers cannot implicitly advance or finalise a day.

This is an execution contract, not a scheduler or an authorization service.
The existing project handoff remains authoritative for real runs.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Mapping
import hashlib
import json
import os
import tempfile
import time


STATUSES = {"succeeded", "partial", "blocked", "failed", "interrupted", "unknown", "skipped"}


@dataclass(frozen=True)
class Result:
    status: str
    detail: str
    evidence: tuple[str, ...] = ()
    data: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError("invalid module status: " + self.status)
        if self.status == "succeeded" and not self.evidence:
            raise ValueError("success requires evidence, not a truthy return value")


@dataclass(frozen=True)
class Step:
    key: str
    module: str
    inputs: dict = field(default_factory=dict)
    requires: tuple[str, ...] = ()


@dataclass(frozen=True)
class Module:
    run: Callable[[dict], Result]
    # Reading a new screen can repeat; an uncertain mutation cannot.
    read_only: bool = False


def _revision(path):
    try:
        st=path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return None
    return st.st_dev,st.st_ino,st.st_mtime_ns,st.st_size


def atomic_json(path, data, *, durable=False):
    """Write once. Only retry the same rename, never the action or the transaction."""
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    before=_revision(path)
    text=json.dumps(data,ensure_ascii=False,indent=2)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,
                                     prefix='.'+path.name+'.',suffix='.tmp',delete=False) as stream:
        tmp=Path(stream.name)
        stream.write(text)
        if durable:
            stream.flush()
            os.fsync(stream.fileno())
    # Never delete the previous receipt. An unsuccessful, uniquely named
    # draft is recovery evidence, not a committed result or a pending command.
    for delay in (.004,.008,.016,.032,.064,None):
        try:
            tmp.replace(path)
            return
        except PermissionError as exc:
            if os.name!='nt' or delay is None or getattr(exc,'winerror',None) not in (5,32,33):
                raise
            time.sleep(delay)
            if _revision(path)!=before:
                raise RuntimeError(f'回执在等待写入时已变化，保留较新结果：{path}') from exc


class ReceiptStore:
    """One caller-owned run receipt; no second project state or scheduler."""
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else None

    def save(self, value):
        atomic_json(self.path, value, durable=True)


def batch_disposition(result):
    """Only explicit pre-action facts or verified effects can be skipped safely."""
    data=(result.get('data') if isinstance(result,dict) else result.data) or {}
    status=result.get('status') if isinstance(result,dict) else result.status
    if (status in ('unknown','interrupted') or data.get('needs_reconciliation') is True
            or status=='blocked' and data.get('submitted') is True
            or data.get('reconciliation_required') is True or data.get('next')=='reconcile_effect'):
        return 'reconcile_effect'
    if data.get('next')=='recover_current_page' or (status in ('partial','failed','blocked') and
            (data.get('preserve_scene') is True or data.get('worker_return') in ('manual_required','navigation_unverified')
             or data.get('reason') in ('navigation_failed','navigation_unverified','manual_required'))):
        return 'recover_current_page'
    if data.get('before_action') is True or data.get('next')=='continue_independent':return 'continue_independent'
    return 'record_result'


def meets_dependency(row):
    if row is None:return False
    if batch_disposition(row) in ('reconcile_effect','recover_current_page'):return False
    if not isinstance(row,dict):row=asdict(row)
    return bool(row.get('evidence')) and (row.get('status')=='succeeded' or
        row.get('status')=='skipped' and (row.get('data') or {}).get('skip_verified') is True)


class Dispatcher:
    """Only named steps run. No fallback, daily main(), popup or game cleanup."""
    def __init__(self, modules: Mapping[str, Module]):
        self.modules = dict(modules)

    def run(self, steps, *, store=None, on_result=None):
        steps = tuple(steps)
        keys = set()
        for step in steps:
            if not step.key or step.key in keys:
                raise ValueError("missing or duplicate step key")
            if step.module not in self.modules:
                raise ValueError("unknown module: " + step.module)
            if not set(step.requires) <= keys:
                raise ValueError("dependencies must name earlier explicit steps")
            keys.add(step.key)
        shape = [asdict(step) for step in steps]
        fingerprint = hashlib.sha256(json.dumps(shape, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        def snapshot():
            path=getattr(store,'path',None)
            return _revision(path) if isinstance(path,Path) else store.load()

        def persist():
            nonlocal expected
            if snapshot()!=expected:
                raise RuntimeError('原步骤回执已经变化，停止写回并核原任务')
            store.save(receipt)
            expected=snapshot()

        expected=snapshot() if store else None
        receipt = store.load() if store else None
        prior_journal = receipt is not None
        if receipt is not None and receipt.get("plan_sha256") != fingerprint:
            raise ValueError("receipt belongs to a different task plan; do not reuse it")
        receipt = receipt or {"schema_version": 1, "plan_sha256": fingerprint, "steps": {}}
        results = {};uncertain=None
        for step in steps:
            module = self.modules[step.module]
            old = receipt["steps"].get(step.key)
            if uncertain is not None and not (old and meets_dependency(old) and not module.read_only):
                result=Result('blocked','前项需要接回或对账，本项未启动',data={'before_action':True,'blocked_by':uncertain})
                results[step.key]=result
                # Persist the non-dispatch, never overwrite the original action
                # receipt when this is only recovery of an interrupted batch.
                if store and not prior_journal and old is None:
                    receipt['steps'][step.key]=asdict(result)
                    persist()
                if on_result:on_result(step.key,result)
                continue
            if old and not module.read_only and (
                    old["status"] != "blocked" or batch_disposition(old)=='reconcile_effect'):
                # A previous success is preserved as historical execution. All
                # uncertain mutations require reconciliation, never auto-retry.
                if old["status"] == "succeeded" and meets_dependency(old):
                    result = Result("succeeded", old["detail"], tuple(old["evidence"]),
                                    dict(old.get("data", {}), reused_previous_effect=True))
                elif old['status']=='skipped' and meets_dependency(old):
                    result=Result('skipped',old['detail'],tuple(old['evidence']),dict(old['data'],reused_previous_effect=True))
                elif old['status'] in ('failed','partial') and batch_disposition(old)=='continue_independent':
                    result=Result(old['status'],old['detail'],tuple(old.get('evidence',())),old.get('data') or {})
                else:
                    result = Result("unknown", "上次执行结果待对账，未重复操作", data={"previous": old})
                results[step.key] = result
                if batch_disposition(result) in ('reconcile_effect','recover_current_page'):uncertain=step.key
                if on_result: on_result(step.key, result)
                continue
            if any(not meets_dependency(results[key]) for key in step.requires):
                result = Result("skipped", "依赖任务尚未完成，本项未执行")
                # An unattempted dependency skip is not a mutation receipt.
                results[step.key] = result
                if on_result: on_result(step.key, result)
                continue
            receipt["steps"][step.key] = {"status": "running", "module": step.module}
            if store:
                persist()  # Persist before a possibly committing action.
            try:
                result = module.run(dict(step.inputs))
                if not isinstance(result, Result):
                    raise TypeError("module must return Result; bool/None is not completion")
            except (KeyboardInterrupt, SystemExit):
                receipt["steps"][step.key] = asdict(Result("interrupted", "任务被中断，现场未自动关闭"))
                if store:
                    if snapshot()==expected:
                        persist()
                raise
            except Exception as exc:
                # A thrown exception cannot prove that an external action failed
                # before taking effect. Preserve unknown for mutating modules.
                result = Result("failed" if module.read_only else "unknown",
                                type(exc).__name__ + ": " + str(exc))
            receipt["steps"][step.key] = asdict(result)
            if store:
                persist()
            results[step.key] = result
            if batch_disposition(result) in ('reconcile_effect','recover_current_page'):uncertain=step.key
            if on_result: on_result(step.key, result)
        return results


class DailyCoordinator:
    """Composition only; daily task semantics live in daily_tasks.py.

Finalisation is explicit and separate. Calling a worker never calls this.
No result is upgraded to success because the environment was closed.
"""
    def __init__(self, dispatcher, finalise):
        self.dispatcher, self.finalise = dispatcher, finalise

    def run(self, steps, *, store, close_environment=False):
        results = self.dispatcher.run(steps, store=store)
        finalisation = None
        if close_environment:
            receipt = store.load()
            previous = receipt.get("finalisation")
            if previous is not None:
                finalisation = dict(previous, reused=True)
            else:
                # A crash after a popup/close must not replay it on resume.
                receipt["finalisation"] = {"status": "running"}
                store.save(receipt)
                try:
                    finalisation = self.finalise(results)
                    if not isinstance(finalisation, dict):
                        raise TypeError("finalisation must return an evidence record")
                    finalisation = dict(finalisation, status="returned")
                except (KeyboardInterrupt, SystemExit):
                    receipt["finalisation"] = {"status": "interrupted", "needs_reconciliation": True}
                    store.save(receipt)
                    raise
                except Exception as exc:
                    finalisation = {"status": "unknown", "needs_reconciliation": True,
                                    "detail": type(exc).__name__ + ": " + str(exc)}
                receipt["finalisation"] = finalisation
                store.save(receipt)
        return results, finalisation
