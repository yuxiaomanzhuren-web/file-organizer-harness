"""Single-worker, in-memory queue for the local HTTP host."""
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from queue import Queue
from threading import Event, Lock, Thread

from _scope import Scope, alias_target
from deepseek import ProviderError
from harness import Task, Denied
from planner import make_plan


TERMINAL = frozenset({"passed", "rejected", "failed"})


class Problem(Exception):
    def __init__(self, status, code, message):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


def bad_request():
    return Problem(400, "BAD_ARGUMENTS", "请检查提交的内容。")


def check_path(folder, trace_dir):
    if not isinstance(folder, str) or not folder.strip():
        raise Problem(400, "EMPTY_PATH", "请填写文件夹路径。")
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in folder):
        raise bad_request()
    with closing(Scope(folder)) as scope:
        scope.check_trace_dir(trace_dir)


def _options(task):
    """Offer choices for this version only. All destinations are constructed locally."""
    if not task.conflicts:
        return []
    names = set(task.conflicts)
    options = []
    for source, target in task.plan:
        if target not in names:
            continue
        taken = task._scope.occupied(target)
        options.append(dict(source=source, target=target,
                            can_keep=not taken and not alias_target(target), occupied=taken))
    return options


def _numbered(task, target, reserved):
    path = PurePosixPath(target)
    number = 2
    while True:
        suffix = f" ({number}){path.suffix}"
        # Keep the complete extension and fit the NTFS component limit.
        stem = path.stem
        while stem and len((stem + suffix).encode("utf-16-le")) > 510:
            stem = stem[:-1]
        if not stem:
            raise Denied("UNSAFE_PATH")
        candidate = str(path.with_name(stem + suffix))
        if candidate.casefold() not in reserved and not task._scope.occupied(candidate):
            reserved.add(candidate.casefold())
            return candidate
        number += 1


@dataclass
class Job:
    task: Task
    folder: str
    request: str
    wake: Event = field(default_factory=Event)
    left: list = field(default_factory=list)
    options: list = field(default_factory=list)
    error: str | None = None
    finished: dict | None = None

    def _require_current(self, version):
        self.task.poll()
        if self.error or self.task.state != "waiting":
            raise Problem(409, "NOT_WAITING", "当前任务已不在等待确认，请刷新状态。")
        if not isinstance(version, str) or self.task.plan_id != version:
            raise Problem(409, "STALE_PLAN", "计划已经更新，请重新查看后再确认。")

    def _resolve(self, choices):
        t = self.task
        options = {entry["source"]:entry for entry in self.options}
        if not options or type(choices) is not dict or choices.keys() != options.keys():
            raise Problem(400, "CHOICES_REQUIRED", "每个重名文件都需要选择处理方式。")
        targets = dict(t.plan)
        reserved = {target.casefold() for target in targets.values()}
        left = []
        for source, option in options.items():
            action = choices[source]
            if action == "stay":
                left.append(source)
                del targets[source]
            elif action == "rename":
                targets[source] = _numbered(t, option["target"], reserved)
            elif action == "keep":
                if not option["can_keep"]:
                    raise Denied("CONFLICT")
            else:
                raise bad_request()
        if not targets:
            raise Problem(409, "NO_MOVES", "全部留在原处时，请直接拒绝计划。")
        if len({p.casefold() for p in targets.values()}) != len(targets):
            raise Denied("CONFLICT")
        for source, (original, _) in t._plan.items():
            try:
                current = t._planning_file(source)
            except (FileNotFoundError, NotADirectoryError):
                raise Denied("SOURCE_CHANGED") from None
            except OSError:
                raise Denied("IO_ERROR") from None
            if current != original:
                raise Denied("SOURCE_CHANGED")
        # The old version is invalidated. A separate approval is required for the new one.
        t.dispatch("revise")
        try:
            t.dispatch("present", plan=list(targets.items()))
        except Denied as exc:
            if t.state == "planning" and not t._closed:
                t._stop("abort", str(exc))
            raise
        self.left.extend(left)
        self.options = _options(t)

    def decide(self, action, version, choices=None):
        t = self.task
        if t.state != "waiting":
            raise Problem(409, "NOT_WAITING", "当前任务不在等待确认。")
        with t._lock:
            try:
                self._require_current(version)
                if action == "revise":
                    self._resolve(choices)
                elif action == "approve":
                    t.dispatch("approve", plan_id=version)
                else:
                    t.dispatch("reject")
                return self._snapshot()
            except Denied as exc:
                if action == "approve" and str(exc) == "CONFLICT" and t.state == "waiting":
                    self.options = _options(t)
                raise
            finally:
                if t.state in TERMINAL or t.state == "executing":
                    self.wake.set()

    def _snapshot(self):
        t = self.task
        return dict(id=t.id, folder=self.folder, state="failed" if self.error else t.state,
                    plan_id=t.plan_id, plan=t.plan_details, skipped_count=t.skipped_count,
                    conflicts=list(self.options) if t.state == "waiting" else [],
                    left_in_place=list(self.left), failures=dict(t.failures),
                    reason=self.error or t.failure_reason, verification=t.verification,
                    reconciliation=t.reconciliation,
                    explanation=t.rejection_explanation, ledger=t.summary())

    def read(self):
        if self.finished is not None:
            return self.finished.copy()
        t = self.task
        # Network calls hold the task lock. A poll must not wait for the provider.
        if t._lock.acquire(blocking=False):
            try:
                t.poll()
                return self._snapshot()
            finally:
                t._lock.release()
        state = t.state
        if state in TERMINAL or state == "waiting":
            with t._lock:
                return self._snapshot()
        return dict(id=t.id, folder=self.folder, state=state, ledger=dict(
            cost=format(t.cost, "f"), tokens=t.tokens), plan=[], plan_id=None,
            skipped_count=t.skipped_count, conflicts=[], failures={}, verification=None)


class TaskQueue:
    def __init__(self, settings, client_factory):
        self.settings = settings
        self.factory = client_factory
        self._jobs = {}
        self._lock = Lock()
        self._queue = Queue()
        self._stop = Event()
        self._worker = Thread(target=self._run, daemon=True, name="file-organizer")
        self._worker.start()

    def ids(self):
        with self._lock:
            return list(self._jobs)

    def submit(self, folder, request):
        if type(request) is not str or not request.strip():
            raise Problem(400, "EMPTY_REQUEST", "请填写整理要求。")
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in request):
            raise bad_request()
        check_path(folder, self.settings.trace_dir)
        with self._lock:
            if self._stop.is_set():
                raise Problem(503, "STOPPING", "服务正在关闭。")
            task = Task(folder, self.settings)
            job = Job(task, folder, request.strip())
            self._jobs[task.id] = job
            self._queue.put(job)
        return dict(id=task.id, state="pending")

    def lookup(self, key):
        with self._lock:
            job = self._jobs.get(key)
        if job is None:
            raise Problem(404, "TASK_UNKNOWN", "找不到此任务，服务可能已重启。")
        return job

    def read(self, key):
        job = self.lookup(key)
        data = job.read()
        with self._lock:
            jobs = list(self._jobs.values())
        if data["state"] == "pending":
            data["queue_position"] = 1 + sum(j.task.state == "pending" and not j.error
                                             for j in jobs[:jobs.index(job)])
        data["history"] = [{"id":j.task.id, "folder":j.folder,
                            "state":"failed" if j.error else j.task.state} for j in jobs]
        return data

    def _process(self, job):
        t = job.task
        if self._stop.is_set():
            job.error = "STOPPING"
            return
        with t._lock:
            try:
                make_plan(t, job.request, client=self.factory() if self.factory else None)
                if t.state == "waiting":
                    job.options = _options(t)
            except (ProviderError, Denied) as exc:
                if t.state == "pending":
                    t.dispatch("start")
                if t.state in {"admission", "planning"}:
                    t._stop("abort", str(exc))
                else:
                    raise
            finally:
                job.request = ""
        while True:
            # Never observe the transient planning state in the middle of a revision.
            with t._lock:
                if t.state == "executing":
                    t.execute_approved()
                    return
                if t.state != "waiting" or self._stop.is_set():
                    return
            job.wake.wait(0.25)

    def _run(self):
        while True:
            job = self._queue.get()
            if job is None:
                return
            t = job.task
            try:
                self._process(job)
            except Exception:
                if t.reconciliation is None:
                    job.error = "TASK_ERROR"
            finally:
                with t._lock:
                    try:
                        job.finished = job._snapshot()
                    except Exception:
                        job.finished = dict(id=t.id, folder=job.folder, state="failed", plan=[],
                                            reason="TRACE_UNAVAILABLE", ledger=None)
                    finally:
                        t.close()

    def close(self):
        with self._lock:
            self._stop.set()
            for job in self._jobs.values():
                job.wake.set()
            self._queue.put(None)
        self._worker.join()
