"""CNY rates, append-only task traces and read-only per-task replay."""
import json
import os
import re
import tomllib
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True)
class Rate:
    model: str
    input_per_million: Decimal
    output_per_million: Decimal
    cached_input_per_million: Decimal | None = None
    thinking_type: str | None = None
    reasoning_effort: str | None = None
    max_output_tokens: int | None = None

    def __post_init__(self):
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("model")
        for n in (self.input_per_million, self.output_per_million):
            if not n.is_finite() or n <= 0:
                raise ValueError("rate")
        hit = self.cached_input_per_million
        if hit is not None and (not hit.is_finite() or not 0 <= hit <= self.input_per_million):
            raise ValueError("cached_input_per_million")
        if self.thinking_type not in (None, "enabled", "disabled"):
            raise ValueError("thinking.type")
        if self.thinking_type == "enabled":
            if self.reasoning_effort not in ("low", "high", "max"):
                raise ValueError("reasoning_effort")
        elif self.reasoning_effort is not None:
            raise ValueError("reasoning_effort")
        if self.max_output_tokens is not None and (type(self.max_output_tokens) is not int
                                                   or self.max_output_tokens <= 0):
            raise ValueError("max_output_tokens")

    def price(self, inputs, outputs, cached=0):
        hits = self.cached_input_per_million
        if hits is None:
            hits = self.input_per_million
        return (cached * hits + (inputs - cached) * self.input_per_million
                + outputs * self.output_per_million) / 10**6


@dataclass(frozen=True)
class APISettings:
    connect_timeout_seconds: int
    connect_attempts: int
    timeout_seconds: int
    max_output_tokens: int
    protocol_allowance: int

    def __post_init__(self):
        if any(type(n) is not int or n <= 0 for n in
               (self.connect_timeout_seconds, self.connect_attempts, self.timeout_seconds,
                self.max_output_tokens, self.protocol_allowance)):
            raise ValueError("api")


@dataclass(frozen=True)
class Pricing:
    peak_hours: tuple
    off_peak_factor: Decimal
    holidays: tuple

    def __post_init__(self):
        if not self.off_peak_factor.is_finite() or not 0 < self.off_peak_factor <= 1:
            raise ValueError("off_peak_factor")
        if any(type(a) is not int or type(b) is not int or not 0 <= a < b <= 24
               for a, b in self.peak_hours):
            raise ValueError("peak_hours")
        if any(type(a) is not date or type(b) is not date or a > b for a, b in self.holidays):
            raise ValueError("holidays")

    def quote(self, rate, created):
        local = datetime.fromtimestamp(created, timezone(timedelta(hours=8)))
        if (local.weekday() < 5 and any(start <= local.hour < end for start, end in self.peak_hours)
                and not any(a <= local.date() <= b for a, b in self.holidays)):
            return "peak", rate
        factor = self.off_peak_factor
        cached = rate.cached_input_per_million
        return "off_peak", replace(rate, input_per_million=rate.input_per_million * factor,
                                   output_per_million=rate.output_per_million * factor,
                                   cached_input_per_million=cached * factor if cached is not None else None)


@dataclass(frozen=True)
class Settings:
    max_retries: int
    timeout_seconds: int
    token_limit: int
    money_limit: Decimal
    weak: Rate
    strong: Rate
    trace_dir: Path
    api: APISettings | None = None
    pricing: Pricing | None = None

    def __post_init__(self):
        for n in (self.max_retries, self.timeout_seconds, self.token_limit):
            if type(n) is not int or n < 0:
                raise ValueError("limits")
        if (not self.timeout_seconds or not self.token_limit or
                not self.money_limit.is_finite() or self.money_limit <= 0):
            raise ValueError("limits")

    @classmethod
    def load(cls, path=Path(__file__).with_name("config.toml")):
        with open(path, "rb") as f:
            data = tomllib.load(f, parse_float=Decimal)
        limits = data["limits"]
        limits["money_limit"] = Decimal(limits["money_limit"])

        def rate(tier):
            r = data[tier]
            thinking = r.get("thinking", {}).get("type")
            if "api" in data and thinking is None:
                raise ValueError(f"{tier} requires thinking.type")
            return Rate(r["model"], Decimal(r["input_per_million"]), Decimal(r["output_per_million"]),
                        Decimal(r.get("cached_input_per_million", r["input_per_million"])),
                        thinking, r.get("reasoning_effort"),
                        r.get("max_output_tokens", data.get("api", {}).get("max_output_tokens")))

        folder = data["storage"]["trace_dir"]
        if not isinstance(folder, str) or not folder.strip():
            raise ValueError("trace_dir")
        folder = Path(folder)
        if folder.anchor and not folder.is_absolute():
            raise ValueError("trace_dir")
        log_root = Path(os.path.abspath(Path(path).absolute().parent / folder))
        pricing = None
        if "pricing" in data:
            p = data["pricing"]
            pricing = Pricing(tuple(map(tuple, p["peak_hours"])), Decimal(p["off_peak_factor"]),
                              tuple(map(tuple, p["holidays"])))
        return cls(**limits, weak=rate("weak"), strong=rate("strong"), trace_dir=log_root,
                   api=APISettings(**data["api"]) if "api" in data else None, pricing=pricing)


class Ledger:
    def __init__(self, path, task_id):
        self.task_id = task_id
        self.cost = Decimal(0)
        self.tokens = 0
        fd = os.open(path, os.O_APPEND | os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_BINARY)
        # Avoid a buffered close silently retrying a failed result write.
        self._file = os.fdopen(fd, "ab", buffering=0)
        self.last_state = None
        self._end = 0

    def append(self, *, step, name, before, after, elapsed_ms, result="ok", reason="",
               retries=0, files=(), input_tokens=0, output_tokens=0, cost=Decimal(0), **details):
        row = dict(time=datetime.now(timezone.utc).isoformat(), task_id=self.task_id,
                   step=step, name=name, before=before, after=after,
                   elapsed_ms=elapsed_ms, result=result, reason=reason,
                   retries=retries, files=files, input_tokens=input_tokens,
                   output_tokens=output_tokens, cost=format(cost, "f"), **details)
        data = (json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        # Never append a recovery record to a torn line or retry a partial write.
        recovering = details.get("trace_complete") is False
        if recovering and os.fstat(self._file.fileno()).st_size != self._end:
            raise OSError("TRACE_UNAVAILABLE")
        if self._file.tell() != self._end or self._file.write(data) != len(data):
            raise OSError("TRACE_UNAVAILABLE")
        if step == "intent" or recovering:
            os.fsync(self._file.fileno())
        self._end += len(data)
        self.last_state = after
        self.tokens += input_tokens + output_tokens
        self.cost += cost

    def close(self):
        self._file.close()


def reconcile(targets, attempted, moved, failed=()):
    failed = set(failed) - moved
    return dict(targets=dict(targets), moved=sorted(moved), failed=sorted(failed),
                not_executed=sorted(targets.keys() - attempted),
                unknown=sorted(attempted - moved - failed))


def replay(settings, task_id, *, active=False):
    """Replay one host-owned trace without consulting today's tariff or the user folder."""
    if not isinstance(task_id, str) or not re.fullmatch("[0-9a-f]{32}", task_id):
        raise ValueError("INVALID_TASK_ID")
    path = settings.trace_dir / f".harness-{task_id}.jsonl"
    if path.is_symlink() or path.stat().st_nlink != 1:
        raise ValueError("INVALID_TRACE")
    inputs = outputs = calls = 0
    cost = Decimal(0)
    classified, upgraded, reworked = set(), set(), set()
    already_organized = set()
    outcomes, pending = {}, set()
    retries = 0
    complete = True
    state = None
    targets, attempted, moved, failed = {}, set(), set(), set()
    recovery = {}
    with path.open("rb") as stream:
        for line in stream:
            # An append is a record only after its newline. Never decode or repair
            # an unterminated suffix, even if the bytes happen to form valid JSON.
            if not line.endswith(b"\n"):
                if state is None:
                    raise ValueError("INVALID_TRACE")
                recovery.update(trace_complete=False, truncated_tail=True,
                                last_recorded_state=state)
                break
            row = json.loads(line)
            if row["task_id"] != task_id or row["before"] != state:
                raise ValueError("INVALID_TRACE")
            state = row["after"]
            event = row["step"], row["name"]
            if event == ("state", "present") and row["result"] == "ok":
                targets = dict(zip((f["name"] for f in row["files"]), row["targets"], strict=True))
            if event == ("state", "approve") and row["result"] == "ok" and not row.get("move_intents"):
                # Pre-intent traces cannot prove which outstanding moves were never started.
                attempted.update(targets)
            if event == ("intent", "move_intent") and row["result"] == "ok":
                source = row["files"][0]["name"]
                attempted.add(source)
                failed.discard(source)
            if event == ("tool", "move") and row["result"] == "ok":
                moved.add(row["files"][0]["name"])
            if event == ("tool", "move") and row.get("outcome") == "failed":
                failed.add(row["files"][0]["name"])
            if "reconciliation" in row:
                recovery.update(trace_complete=row["trace_complete"], reconciliation=row["reconciliation"],
                                failures=row["failures"], reason=row["reason"])
                if "trace_error" in row:
                    recovery["trace_error"] = row["trace_error"]
                if "outcomes" in row:
                    recovery["outcomes"] = row["outcomes"]
            inputs += row["input_tokens"]
            outputs += row["output_tokens"]
            cost += Decimal(row["cost"])
            if row["step"] == "reserve" and row["result"] == "ok":
                pending.add(row["reservation_id"])
            if row["step"] == "usage":
                key = row.get("reservation_id")
                if key is not None:
                    if key not in pending:
                        raise ValueError("INVALID_SETTLEMENT")
                    pending.remove(key)
                if row.get("usage_unknown"):
                    complete = False
                # Counters are filtered only after preserving metering and reservation state.
                if row["result"] == "denied" or row.get("mode") == "unbilled":
                    continue
                if key is not None:
                    calls += 1
            if not row["files"]:
                continue
            name = row["files"][0]["name"]
            if row["step"] == "usage" and row["before"] == "planning" and "tier" in row:
                classified.add(name)
                if row["tier"] == "strong":
                    upgraded.add(name)
            elif row["step"] == "validation":
                outcomes[name] = row["result"] == "ok"
            elif row["step"] == "planning" and row["name"] == "already_organized":
                already_organized.add(name)
            elif row["step"] == "state" and row["name"] == "retry" and row["result"] == "ok":
                reworked.add(name)
                retries += 1
    if state is None:
        raise ValueError("EMPTY_TRACE")
    if not active and state in ("executing", "verifying"):
        # No terminal receipt. A replay is read-only and never resumes execution.
        recovery.setdefault("reconciliation", reconcile(targets, attempted, moved, failed))
        recovery.update(last_recorded_state=state, trace_complete=False)
        state = None
    elif recovery.get("truncated_tail") and state not in ("passed", "failed", "rejected"):
        # Report the verified prefix separately, without inventing a final decision.
        state = None
    count = len(classified)
    successful = sum(outcomes.get(name, False) for name in classified)
    return dict(task_id=task_id, state=state, input_tokens=inputs, output_tokens=outputs,
                tokens=inputs + outputs, cost=format(cost, "f"), currency="CNY",
                billing_complete=complete and not pending, pending_reservations=len(pending),
                calls=calls, classified_files=count, successful_files=successful,
                skipped_count=len(already_organized),
                upgraded_files=len(upgraded), reworked_files=len(reworked & classified), retry_count=retries,
                success_rate=successful / count if count else None,
                upgrade_rate=len(upgraded) / count if count else None,
                rework_rate=len(reworked & classified) / count if count else None, **recovery)


def summarize(settings, task_ids):
    """Combine a selection of tasks, weighting file rates by the number of files."""
    tasks = [replay(settings, key) for key in dict.fromkeys(task_ids)]
    finished = [t for t in tasks if t["state"] in {"passed", "failed"}]
    files = sum(t["classified_files"] for t in tasks)
    def ratio(field):
        return sum(t[field] for t in tasks) / files if files else None
    return dict(tasks=tasks, cost=format(sum((Decimal(t["cost"]) for t in tasks), Decimal(0)), "f"),
                tokens=sum(t["tokens"] for t in tasks), billing_complete=all(t["billing_complete"] for t in tasks),
                task_success_rate=(sum(t["state"] == "passed" for t in finished) / len(finished)
                                   if finished else None),
                success_rate=ratio("successful_files"), upgrade_rate=ratio("upgraded_files"),
                rework_rate=ratio("reworked_files"))
