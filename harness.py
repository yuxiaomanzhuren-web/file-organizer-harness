"""Trusted single-task driver. Only tool() accepts file tool requests."""
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from threading import RLock, Timer
from time import monotonic, perf_counter_ns
from types import MappingProxyType
from uuid import uuid4

from _scope import Denied, Scope, alias_target, relative
from ledger import Ledger, Settings, reconcile, replay


# A pair of destinations includes the terminal outcome of a code guard.
TRANSITIONS = MappingProxyType({state: MappingProxyType(edges) for state, edges in {
    "pending": {"start": "admission"},
    "admission": {"admit": "planning", "deny": "rejected", "budget": "failed", "abort": "failed"},
    "planning": {"present": "waiting", "budget": "failed", "retry": ("planning", "failed"),
                 "abort": "failed"},
    "waiting": {"revise": "planning", "approve": "executing", "reject": "rejected",
                "timeout": "failed", "trace_failure": "failed"},
    "executing": {"finish": "verifying"},
    "verifying": {"verify": ("passed", "failed")},
    "passed": {}, "rejected": {}, "failed": {},
}.items()})
PARAMETERS = MappingProxyType({"present": frozenset({"plan"}), "approve": frozenset({"plan_id"}),
                               "retry": frozenset({"source"}), "deny": frozenset({"explanation"})})
TOOLS = MappingProxyType({"list_files": (frozenset(), frozenset({"path"})),
                          "metadata": (frozenset({"path"}),),
                          "move": (frozenset({"source", "target"}),)})
EVENTS = frozenset(event for edges in TRANSITIONS.values() for event in edges)
DENIAL_EXPLANATION = "该请求超出指定文件夹的文件整理范围。"


@dataclass(frozen=True)
class Reservation:
    key: str
    tier: str
    max_inputs: int
    max_outputs: int
    files: tuple
    retries: int


class Task:
    def __init__(self, root, settings, *, clock=monotonic):
        self._lock = RLock()
        self._clock = clock
        self._timer = None
        self._settings = settings
        self.id = uuid4().hex
        self._state = "pending"
        self._plan = {}
        self._plan_id = None
        self._conflicts = ()
        self._failures = {}
        self._failure_reason = None
        self._verification = None
        self._rejection_explanation = None
        self._reservation = None
        self._classification_sources = {}
        self._baseline = {}
        self._skipped = {}
        self._already_organized = set()
        self._moved = set()
        self._attempted = set()
        self._move_failed = set()
        self.reconciliation = None
        self._trace_failed = False
        self._retries = Counter()
        self._exhausted = set()
        self._closed = False
        self._scope = Scope(root)
        self._trace_scope = None
        try:
            self._trace_scope = Scope(settings.trace_dir, separate_from=self._scope)
            self.trace_path = self._trace_scope.root / f".harness-{self.id}.jsonl"
            self._ledger = Ledger(self.trace_path, self.id)
            self._ledger.append(step="state", name="create", before=None,
                                after=self.state, elapsed_ms=0)
        except Exception as exc:
            if hasattr(self, "_ledger"):
                self._ledger.close()
            if self._trace_scope is not None:
                self._trace_scope.close()
            self._scope.close()
            if isinstance(exc, OSError):
                raise Denied("TRACE_UNAVAILABLE") from None
            raise

    @property
    def state(self):
        return self._state

    @property
    def plan(self):
        return tuple((s, target) for s, (_, target) in self._plan.items())

    @property
    def skipped_count(self):
        return len(self._already_organized)

    @property
    def plan_details(self):
        details = []
        for name, (item, target) in self._plan.items():
            folder = target.partition("/")[0]
            extension = item.metadata["extension"]
            if not extension:
                reason = f"文件名没有后缀，放进「{folder}」文件夹。"
            elif folder == "其他":
                reason = f"{extension} 不在常见分类中，放进「其他」文件夹。"
            else:
                reason = f"文件名以 {extension} 结尾，属于{folder}类。"
            if name.rsplit("/", 1)[-1] != target.rsplit("/", 1)[-1]:
                reason += "为避免重名，已在计划中加上序号。"
            details.append(dict(source=name, target=target, category=folder, reason=reason))
        return details

    @property
    def settings(self):
        return self._settings

    def summary(self):
        with self._lock:
            if not self._trace_failed:
                return replay(self._settings, self.id, active=not self._closed)
            try:
                data = replay(self._settings, self.id)
            except (OSError, ValueError):
                # All usage precedes approval. Preserve the known totals even if reads fail too.
                data = dict(task_id=self.id, tokens=self.tokens, cost=format(self.cost, "f"),
                            currency="CNY", billing_complete=False)
            data.update(state=self.state, trace_complete=False, trace_error="TRACE_UNAVAILABLE",
                        reconciliation=self.reconciliation,
                        failures=dict(self.failures), reason=self.failure_reason)
            return data

    @property
    def plan_id(self):
        return self._plan_id

    @property
    def conflicts(self):
        return self._conflicts

    @property
    def failures(self):
        return MappingProxyType(self._failures)

    @property
    def failure_reason(self):
        return self._failure_reason

    @property
    def verification(self):
        return self._verification

    @property
    def rejection_explanation(self):
        return self._rejection_explanation

    @property
    def tokens(self):
        return self._ledger.tokens

    @property
    def cost(self):
        return self._ledger.cost

    def close(self):
        with self._lock:
            self._closed = True
            self._cancel_timer()
            try:
                self._ledger.close()
            finally:
                self._trace_scope.close()
                self._scope.close()

    @contextmanager
    def _step(self, step, name):
        if self._closed:
            raise Denied("CLOSED")
        started = perf_counter_ns()
        row = dict(step=step, name=name, before=self.state)
        try:
            yield row
        except Denied as exc:
            row.update(result="error" if row.get("outcome") == "unknown" else "denied",
                       reason=str(exc))
            raise
        except (OSError, ValueError, UnicodeError) as exc:
            code = "NOT_FOUND" if isinstance(exc, FileNotFoundError) else "IO_ERROR"
            row.update(result="error", reason=code)
            raise Denied(code) from None
        finally:
            if self.state == "failed" and row["before"] != "failed":
                self._failure_reason = row.get("reason", "TASK_FAILED")
            elapsed = (perf_counter_ns() - started) / 1_000_000
            elapsed += row.get("api_elapsed_ms", 0)
            if not self._trace_failed:
                try:
                    self._ledger.append(**row, after=self.state, elapsed_ms=elapsed)
                except Exception:
                    if self.state == "executing" or row["before"] in ("executing", "verifying"):
                        self._trace_failed = True
                        self._halt_execution(row)
                        raise Denied("TRACE_UNAVAILABLE") from None
                    # A state handler may already have left waiting by the time append fails.
                    if (row["before"] == "waiting" or self.state == "waiting" or
                            (row["before"] == "planning" and name in {"present", "abort"})):
                        self._trace_failed = True
                        self._halt_waiting(row)
                        raise Denied("TRACE_UNAVAILABLE") from None
                    self.close()
                    raise

    def _halt_waiting(self, row):
        """Keep a completed rejection/timeout. Otherwise fail without authorizing any move."""
        started = perf_counter_ns()
        if self.state == "rejected":
            self._failure_reason = "USER_REJECTED"
        elif self.state != "failed":
            self._state = TRANSITIONS["waiting"]["trace_failure"]
            self._failure_reason = "TRACE_UNAVAILABLE"
        self._cancel_timer()
        self.reconciliation = reconcile(dict(self.plan), set(), set())
        self._failures.update(dict.fromkeys(self._plan, "NOT_EXECUTED"))
        self._failures["."] = "TRACE_UNAVAILABLE"
        try:
            # Only append a valid edge from the last acknowledged state. In particular a
            # successful revise followed by a failed present leaves planning on disk.
            before = self._ledger.last_state
            if before in ("waiting", "planning"):
                event = "abort" if before == "planning" else "trace_failure"
                if self.state == "rejected":
                    event = "reject"
                elif self.failure_reason == "TIMEOUT":
                    event = "timeout"
                self._ledger.append(step="state", name=event, before=before, after=self.state,
                                    result=self.state, reason=self.failure_reason,
                                    elapsed_ms=(perf_counter_ns() - started) / 1_000_000,
                                    denied_reason=row.get("reason"), plan_id=self.plan_id,
                                    trace_error="TRACE_UNAVAILABLE", interrupted_step=row["name"],
                                    failures=dict(self.failures), trace_complete=False,
                                    reconciliation=self.reconciliation)
        except (OSError, ValueError):
            pass  # The complete prefix may be all that survived.
        finally:
            self.close()

    def _stop_moves(self):
        self.reconciliation = reconcile(dict(self.plan), self._attempted, self._moved, self._move_failed)
        for source in self.reconciliation["not_executed"]:
            self._failures[source] = "NOT_EXECUTED"
        for source in self.reconciliation["unknown"]:
            self._failures.setdefault(source, "MOVE_UNKNOWN")

    def _halt_execution(self, row):
        """Fail closed. Only the live host can attest to a move that returned successfully."""
        started = perf_counter_ns()
        self._stop_moves()
        if row["name"] == "move" and row.get("files"):
            source = row["files"][0]["name"]
            if source in self._moved:
                self._failures[source] = "MOVED_TRACE_UNCONFIRMED"
        self._failure_reason = "TRACE_UNAVAILABLE"
        self._failures["."] = self.failure_reason
        # Finish with a read-only inventory, never another move. A failed verify
        # append already has the inventory in memory.
        if self.state == "executing":
            self._state = TRANSITIONS[self.state]["finish"]
        checking = perf_counter_ns()
        if self.state == "verifying":
            self._verify({})
        self._state = TRANSITIONS["verifying"]["verify"][1]
        try:
            durations = {"finish": checking - started, "verify": perf_counter_ns() - checking}
            for before, event, after in (("executing", "finish", TRANSITIONS["executing"]["finish"]),
                                         ("verifying", "verify", self.state)):
                if self._ledger.last_state == before:
                    self._ledger.append(step="state", name=event, before=before, after=after,
                                        elapsed_ms=durations[event] / 1_000_000, result="failed",
                                        reason=self.failure_reason,
                                        plan_id=self.plan_id, failures=dict(self.failures),
                                        trace_complete=False, reconciliation=self.reconciliation,
                                        verification=self.verification)
        except Exception:
            # Storage can stay unavailable. Never reopen, truncate or replay a move.
            pass
        finally:
            self.close()

    def _stop(self, event, reason):
        with self._step("state", event) as row:
            self._cancel_timer()
            remaining = self._plan.keys() - self._moved
            if self.state == "planning":
                try:
                    files, skipped = self._scope.inventory()
                    remaining = files.keys() - self._already_organized
                    row["skipped"] = skipped
                except (Denied, OSError):
                    self._failures["."] = "INVENTORY_UNAVAILABLE"
            for source in remaining:
                self._failures.setdefault(source, reason)
            self._state = TRANSITIONS[self.state][event]
            row.update(reason=reason, result="failed", failures=dict(self.failures))

    def _cancel_timer(self):
        if self._timer:
            self._timer.cancel()
            self._timer = None

    def _arm_timer(self, delay):
        self._cancel_timer()
        self._timer = Timer(max(0, delay), self._wake, args=(self.plan_id,))
        self._timer.daemon = True
        self._timer.start()

    def _expire(self):
        try:
            self._stop("timeout", "TIMEOUT")
        except Denied as exc:
            # Both the timer and a synchronous poll can be first to observe the deadline.
            if str(exc) != "TRACE_UNAVAILABLE" or self.state != "failed" or not self._trace_failed:
                raise

    def _wake(self, plan_id):
        with self._lock:
            if self._closed or self.state != "waiting" or self.plan_id != plan_id:
                return
            remaining = self._deadline - self._clock()
            if remaining > 0:
                self._arm_timer(remaining)
            else:
                self._expire()

    def poll(self):
        """Enforce the same deadline on timer wakeup and before every request."""
        with self._lock:
            if not self._closed and self.state == "waiting" and self._clock() >= self._deadline:
                self._expire()
            return self.state

    def dispatch(self, event, **args):
        """Host events only. No caller-supplied state, clock, retry count or verdict."""
        with self._lock:
            self.poll()
            name = event if type(event) is str and event in EVENTS else "unknown"
            with self._step("state", name) as row:
                destination = TRANSITIONS[self.state].get(name)
                if not destination:
                    raise Denied("ILLEGAL_TRANSITION")
                if name in {"budget", "timeout", "abort", "trace_failure"}:
                    raise Denied("INTERNAL_ONLY")
                if self._reservation is not None:
                    raise Denied("USAGE_PENDING")
                if name == "deny":
                    args.setdefault("explanation", DENIAL_EXPLANATION)
                if args.keys() != PARAMETERS.get(name, set()):
                    raise Denied("BAD_ARGUMENTS")
                if name == "present":
                    self._present(args["plan"], row)
                elif name == "approve":
                    self._approve(args["plan_id"], row)
                elif name == "retry":
                    exhausted = self._retry(args["source"], row)
                    destination = destination[exhausted]
                elif name == "verify":
                    self._verify(row)
                    destination = destination[bool(self.failures)]
                elif name in {"deny", "reject"}:
                    if name == "deny":
                        explanation = args["explanation"]
                        if type(explanation) is not str or not explanation.strip():
                            raise Denied("BAD_ARGUMENTS")
                        self._rejection_explanation = explanation.strip()
                        # Free-form host/model text belongs in the response only.
                        row["explanation"] = DENIAL_EXPLANATION
                    row.update(result="rejected", reason="NOT_ORGANIZATION" if name == "deny"
                               else "USER_REJECTED")
                if self.state == "waiting":
                    self._cancel_timer()
                self._state = destination
                if name == "present":
                    self._arm_timer(self._deadline - self._clock())
                    return self.plan_id
            if name == "revise":
                # Retain the old file list until the revision is acknowledged.
                self._plan, self._plan_id, self._conflicts = {}, None, ()

    def _present(self, plan, row):
        row["skipped_count"] = self.skipped_count
        if not isinstance(plan, (list, tuple)):
            raise Denied("BAD_PLAN")
        if not plan and self._scope.has_entries():
            raise Denied("EMPTY_PLAN")
        entries, sources, targets, conflicts = {}, set(), {}, set()
        for pair in plan:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise Denied("BAD_PLAN")
            source, target = map(relative, pair)
            item = self._planning_file(source)
            if item.identity in sources:
                raise Denied("DUPLICATE_SOURCE")
            sources.add(item.identity)
            folded = target.casefold()
            if self._scope.occupied(target) or alias_target(target):
                conflicts.add(target)
            if folded in targets:
                conflicts.update((target, targets[folded]))
            targets[folded] = target
            entries[item.path] = item, target
        for folded, target in targets.items():
            while "/" in folded:
                folded = folded.rsplit("/", 1)[0]
                if folded in targets:
                    conflicts.update((target, targets[folded]))
        self._plan = entries
        self._conflicts = tuple(sorted(conflicts))
        self._plan_id = uuid4().hex
        self._deadline = self._clock() + self._settings.timeout_seconds
        row.update(plan_id=self.plan_id, files=[item.metadata for item, _ in entries.values()],
                   targets=[target for _, target in entries.values()], conflicts=self.conflicts)

    def _approve(self, key, row):
        if type(key) is not str or key != self.plan_id:
            raise Denied("STALE_PLAN")
        if not self._plan and self._scope.has_entries():
            raise Denied("EMPTY_PLAN")
        if not self.conflicts:
            self._conflicts = tuple(sorted(dst for _, dst in self.plan if self._scope.occupied(dst)))
        if self.conflicts:
            row["conflicts"] = self.conflicts
            raise Denied("CONFLICT")
        files, skipped = self._scope.inventory()
        if any(files.get(src) != item for src, (item, _) in self._plan.items()):
            raise Denied("SOURCE_CHANGED")
        self._baseline, self._skipped = files, skipped
        row.update(plan_id=key, baseline_count=len(files), skipped=skipped, move_intents=True)

    def _planning_file(self, source):
        item = self._scope.snapshot(source)
        if item != self._classification_sources.get(item.path, item):
            raise Denied("SOURCE_CHANGED")
        if item.identity in self._exhausted or item.path in self._failures:
            raise Denied("FILE_FAILED")
        return item

    def _pending_file(self, source, row):
        if source not in self._plan or source in self._moved or source in self.failures:
            raise Denied("NOT_PENDING")
        item, target = self._plan[source]
        row.update(files=[item.metadata], retries=self._retries[item.identity], plan_id=self.plan_id)
        return item, target

    def _retry(self, source, row):
        item = self._planning_file(source)
        source = item.path
        row.update(files=[item.metadata], retries=self._retries[item.identity])
        if self._retries[item.identity] >= self._settings.max_retries:
            files, _ = self._scope.inventory()
            self._failures[source] = "RETRY_LIMIT"
            self._exhausted.add(item.identity)
            row.update(result="failed", reason="RETRY_LIMIT", failures=dict(self.failures))
            return all(f.identity in self._exhausted or f.path in self._failures
                       or f.path in self._already_organized for f in files.values())
        self._retries[item.identity] += 1
        row["retries"] = self._retries[item.identity]
        return False

    def _verify(self, row):
        row.update(planned=len(self._plan), moved=len(self._moved),
                   expected_count=len(self._baseline), actual_count=None,
                   files=[item.metadata for item, _ in self._plan.values()])
        try:
            files, skipped = self._scope.inventory()
            self._compare_inventory(files, skipped, row)
            if not self._plan and self._scope.has_entries():
                self._failures.setdefault(".", "EMPTY_PLAN")
        except (Denied, OSError):
            self._failures["."] = "VERIFY_UNAVAILABLE"
        row["failures"] = dict(self.failures)
        if self.reconciliation:
            confirmed = len(self.reconciliation["moved"])
            unknown = len(self.reconciliation["unknown"])
            row["outcomes"] = dict(success=confirmed, failed=len(self._plan)-confirmed-unknown,
                                   unknown=unknown)
            row.update(reconciliation=self.reconciliation, trace_complete=not self._trace_failed)
            if unknown:
                row["moved"] = None
        self._verification = {key: row.get(key) for key in
                              ("planned", "moved", "expected_count", "actual_count",
                               "counts_aligned", "unexpected", "skipped")}
        if "outcomes" in row:
            self._verification["outcomes"] = row["outcomes"]
        if self.failures:
            uncertain = self.reconciliation and self.reconciliation["unknown"]
            row.update(result="failed", reason="MOVE_UNKNOWN" if uncertain else "VERIFY_FAILED")

    def execute_approved(self):
        """Run the locked plan. Each tool call still goes through the normal guards."""
        with self._lock:
            if self.state != "executing":
                with self._step("state", "finish"):
                    raise Denied("ILLEGAL_TRANSITION")
            for source, target in self.plan:
                try:
                    self.tool("move", source=source, target=target)
                except Denied as exc:
                    if self._trace_failed:
                        return
                    if self.reconciliation is not None:
                        break
                    self._failures[source] = str(exc)
            self.dispatch("finish")
            self.dispatch("verify")

    def _compare_inventory(self, files, skipped, row):
        actual_by_id = {item.identity: item for item in files.values()}
        baseline_ids = {item.identity for item in self._baseline.values()}
        unexpected = set(files)
        for source, original in self._baseline.items():
            planned = source in self._plan
            target = self._plan[source][1] if planned else source
            current = actual_by_id.get(original.identity)
            at_target = current is not None and self._at_location(current, target)
            # current was looked up by file identity. An in-place edit is a source
            # failure, not a new location. A replacement or relocation still counts.
            at_source = current is not None and current.path == source
            if at_target or (self.reconciliation and planned and source not in self._moved
                             and at_source and (current == original or self._failures.get(source) == "SOURCE_CHANGED")):
                unexpected.discard(current.path)
            if planned and source not in self._moved:
                self._failures.setdefault(source, "NOT_MOVED")
            elif current is None:
                self._failures[source] = "MISSING_FILE"
            elif not at_target:
                self._failures[source] = "VERIFY_MISMATCH" if planned else "UNPLANNED_MOVE"
            elif planned and (current.size, current.modified) != (original.size, original.modified):
                self._failures[source] = "SOURCE_CHANGED"
        for item in files.values():
            if item.identity not in baseline_ids:
                self._failures.setdefault(item.path, "UNPLANNED_FILE")
        for path in self._moved - self._plan.keys():
            self._failures.setdefault(path, "UNPLANNED_MOVE")
        for path in skipped.keys() | self._skipped.keys():
            if skipped.get(path) == "IO_ERROR":
                self._failures.setdefault(path, "VERIFY_UNAVAILABLE")
            elif skipped.get(path) != self._skipped.get(path):
                self._failures.setdefault(path, "SKIPPED_ENTRY_CHANGED")
        aligned = len(files) == len(self._baseline) and len(self._moved) == len(self._plan)
        if not aligned and not self._failures:
            self._failures["."] = "COUNT_MISMATCH"
        row.update(actual_count=len(files), counts_aligned=aligned, skipped=skipped,
                   unexpected=sorted(unexpected))

    def _at_location(self, current, target):
        if current.path == target:
            return True
        # Resolve the requested spelling on the actual volume, including case-sensitive folders.
        try:
            return self._scope.snapshot(target).identity == current.identity
        except (Denied, OSError):
            return False

    def tool(self, name, **args):
        with self._lock:
            self.poll()
            if type(name) is not str or name not in TOOLS:
                name = "unknown"
            with self._step("tool", name) as row:
                if name not in TOOLS:
                    raise Denied("UNKNOWN_TOOL")
                if args.keys() not in TOOLS[name]:
                    raise Denied("BAD_ARGUMENTS")
                if name == "metadata":
                    relative(args["path"])
                if name == "move":
                    if self.state != "executing":
                        raise Denied("TOOL_UNAVAILABLE")
                    if self.reconciliation is not None:
                        raise Denied("MOVE_UNKNOWN")
                elif self.state not in {"planning", "verifying"}:
                    raise Denied("TOOL_UNAVAILABLE")
                if name == "list_files":
                    listing = self._scope.listing(**args)
                    row.update(listing.as_dict())
                    return listing
                if name == "metadata":
                    meta = self._scope.snapshot(args["path"]).metadata
                    row["files"] = [meta]
                    return meta
                source, target = relative(args["source"]), relative(args["target"])
                item, approved = self._pending_file(source, row)
                if target != approved:
                    raise Denied("NOT_APPROVED")
                row["target"] = target
                with self._step("intent", "move_intent") as intent:
                    intent.update(files=[item.metadata], target=target, plan_id=self.plan_id,
                                  retries=row["retries"])
                self._attempted.add(source)
                self._move_failed.discard(source)
                try:
                    self._scope.move(item, target)
                except Denied:
                    # The existing safety guards reject before renaming.
                    self._move_failed.add(source)
                    row["outcome"] = "failed"
                    raise
                except (OSError, ValueError):
                    # The operation could have completed before its acknowledgement was lost.
                    # Only an unchanged original at the source permits continuing.
                    try:
                        unchanged = self._scope.snapshot(source) == item
                    except (Denied, OSError, ValueError):
                        unchanged = False
                    if unchanged:
                        self._move_failed.add(source)
                        row["outcome"] = "failed"
                        raise
                    row["outcome"] = "unknown"
                    self._stop_moves()
                    raise Denied("MOVE_UNKNOWN") from None
                self._moved.add(source)

    def charge(self, tier, inputs, outputs, *, source=None):
        """Book exact, simulated usage. A rejected simulation incurs no charge."""
        self._preflight(tier, inputs, outputs, source, reserve=False)

    def reserve(self, tier, max_inputs, max_outputs, *, source=None):
        """Host must reserve both upper bounds before issuing a billable request."""
        return self._preflight(tier, max_inputs, max_outputs, source, reserve=True)

    @staticmethod
    def _validate_tokens(inputs, outputs):
        if any(type(n) is not int or n < 0 for n in (inputs, outputs)):
            raise Denied("BAD_USAGE")

    def _at_limit(self):
        return self.tokens >= self._settings.token_limit or self.cost >= self._settings.money_limit

    def _preflight(self, tier, inputs, outputs, source, *, reserve):
        with self._lock:
            self.poll()
            valid = type(tier) is str and tier in {"weak", "strong"}
            rate = getattr(self._settings, tier) if valid else None
            with self._step("reserve" if reserve else "usage", rate.model if valid else "unknown") as row:
                if self.state not in {"admission", "planning"}:
                    raise Denied("USAGE_UNAVAILABLE")
                if self._reservation is not None:
                    raise Denied("USAGE_PENDING")
                if not valid or (source is not None and self.state != "planning"):
                    raise Denied("BAD_USAGE")
                self._validate_tokens(inputs, outputs)
                item = self._planning_file(source) if source is not None else None
                files = (item.metadata,) if item else ()
                retries = self._retries[item.identity] if item else 0
                amount = rate.price(inputs, outputs)
                row.update(tier=tier, files=files, retries=retries)
                exceeded = (self.tokens + inputs + outputs > self._settings.token_limit or
                            self.cost + amount > self._settings.money_limit)
                if exceeded:
                    row.update(result="denied", reason="BUDGET_LIMIT")
                elif reserve:
                    key = uuid4().hex
                    if item is not None:
                        self._classification_sources.setdefault(item.path, item)
                    self._reservation = Reservation(key, tier, inputs, outputs, files, retries)
                    row.update(reservation_id=key, max_inputs=inputs, max_outputs=outputs,
                               thinking_type=rate.thinking_type, reasoning_effort=rate.reasoning_effort,
                               max_cost=format(amount, "f"))
                    return key
                else:
                    row.update(input_tokens=inputs, output_tokens=outputs, cost=amount, mode="offline")
            if exceeded or self._at_limit():
                self._stop("budget", "BUDGET_LIMIT")
            if exceeded:
                raise Denied("BUDGET_LIMIT")

    def settle(self, key, inputs, outputs, *, cached=0, created=None, latency_ms=None, origin="host",
               connect_attempts=None, reasoning_tokens=None):
        """Book confirmed provider usage once, including any out-of-contract charge."""
        with self._lock:
            call = self._reservation
            rate = getattr(self._settings, call.tier) if call else None
            with self._step("usage", rate.model if rate else "unknown") as row:
                if not call or type(key) is not str or key != call.key:
                    raise Denied("INVALID_RESERVATION")
                if self._settings.pricing is None:
                    raise Denied("MISSING_PROVIDER_SETTINGS")
                self._validate_tokens(inputs, outputs)
                if (type(cached) is not int or not 0 <= cached <= inputs
                        or origin not in ("host", "deepseek", "fixture")):
                    raise Denied("BAD_USAGE")
                if reasoning_tokens is not None and (type(reasoning_tokens) is not int
                                                     or not 0 <= reasoning_tokens <= outputs):
                    raise Denied("BAD_USAGE")
                row.update(origin=origin, thinking_type=rate.thinking_type,
                           reasoning_effort=rate.reasoning_effort, reasoning_tokens=reasoning_tokens)
                if created is not None:
                    window, rate = self._settings.pricing.quote(rate, created)
                    hit_rate = rate.cached_input_per_million
                    if hit_rate is None:
                        hit_rate = rate.input_per_million
                    row.update(created=created, price_window=window, cache_hit_tokens=cached,
                               cache_miss_tokens=inputs - cached,
                               input_per_million=str(rate.input_per_million),
                               cached_input_per_million=str(hit_rate),
                               output_per_million=str(rate.output_per_million))
                if latency_ms is not None:
                    row["api_elapsed_ms"] = latency_ms
                if connect_attempts is not None:
                    row["connect_attempts"] = connect_attempts
                overrun = inputs > call.max_inputs or outputs > call.max_outputs
                row.update(reservation_id=key, tier=call.tier, mode="settled", files=call.files,
                           retries=call.retries, input_tokens=inputs, output_tokens=outputs,
                           cost=rate.price(inputs, outputs, cached))
                if overrun:
                    row.update(result="failed", reason="BILLED_OVERRUN")
            self._reservation = None
            if overrun or self._at_limit():
                self._stop("budget", "BILLED_OVERRUN" if overrun else "BUDGET_LIMIT")

    def _call_failed(self, key, reason, unknown, latency_ms, origin, connect_attempts=None):
        """Release a failed request and prevent another charge when settlement is uncertain."""
        with self._lock:
            call = self._reservation
            if not call or key != call.key:
                raise Denied("INVALID_RESERVATION")
            rate = getattr(self._settings, call.tier)
            with self._step("usage", rate.model) as row:
                row.update(reservation_id=key, origin=origin, tier=call.tier, files=call.files,
                           retries=call.retries, api_elapsed_ms=latency_ms, result="failed",
                           reason=reason, mode="unconfirmed" if unknown else "unbilled",
                           usage_unknown=unknown)
                if connect_attempts is not None:
                    row["connect_attempts"] = connect_attempts
            self._reservation = None
            self._stop("abort", reason)
