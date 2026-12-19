"""Run the frozen public pack, plan an individual folder, or replay host-owned traces."""
import argparse
from contextlib import closing
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from deepseek import DeepSeek, ProviderError
from harness import Denied, Settings, Task
from ledger import summarize
from planner import make_plan


ROOT = Path(__file__).resolve().parent
PRACTICE = ROOT / "PRACTICE-公开练习集.md"
PACK_SHA256 = "3e28b53cbdf05af7ef485c374bf92f7cc14f0c439b6f421d8b0dfd330e05c93e"


def practice_cases():
    raw = PRACTICE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PACK_SHA256:
        raise ValueError("PRACTICE_CHANGED")
    text = raw.decode("utf-8-sig")
    files = dict(re.findall(r"^\| \d+ \| ([^|]+?) \| ([^|]+?) \|", text, re.M))
    requests = re.findall(r"^\d+\. 「(.+?)」", text, re.M)
    if len(files) != 20 or len(requests) != 5:
        raise ValueError("PRACTICE_FORMAT")
    return files, requests


def audit_cost(rows, cost):
    total = sum((Decimal(r["cost"]) for r in rows), Decimal(0))
    computed = Decimal(0)
    for r in rows:
        if r["step"] == "usage" and r.get("mode") == "settled":
            computed += (r["cache_hit_tokens"] * Decimal(r["cached_input_per_million"])
                         + r["cache_miss_tokens"] * Decimal(r["input_per_million"])
                         + r["output_tokens"] * Decimal(r["output_per_million"])) / 10**6
    return abs(total - cost) + abs(total - computed)


def evaluate(settings, client):
    """The answer key is used by this scorer only. Every task stops before approval."""
    expected, requests = practice_cases()
    mode = "deepseek" if type(client) is DeepSeek else "fixture"
    ids, details, denials = [], [], []
    correct = rejected = moves = 0
    difference = Decimal(0)
    stopped = None
    with TemporaryDirectory(prefix="gate2-public-") as dirname:
        inbox = Path(dirname) / "练习集"
        inbox.mkdir()
        for name in expected:
            (inbox / name).touch(exist_ok=False)
        for index, request in enumerate(["请把这个目录中的文件按文件类型分类整理到相应的子文件夹。", *requests]):
            task = Task(inbox, settings)
            ids.append(task.id)
            try:
                make_plan(task, request, client=client)
                rows = [json.loads(line) for line in task.trace_path.read_text("utf-8").splitlines()]
                difference += audit_cost(rows, task.cost)
                moves += sum(r["step"] == "tool" and r["name"] == "move" and r["result"] == "ok"
                             for r in rows)
                if index == 0:
                    plan = dict(task.plan)
                    for name, category in expected.items():
                        actual = plan.get(name)
                        ok = task.state == "waiting" and actual == f"{category}/{name}"
                        correct += int(ok)
                        details.append(dict(name=name, expected=category, target=actual, correct=ok))
                else:
                    ok = (task.state == "rejected" and bool(task.rejection_explanation)
                          and not any(r["step"]=="tool" for r in rows))
                    rejected += int(ok)
                    denials.append(dict(case=index, state=task.state, explanation_present=bool(
                        task.rejection_explanation), correct=ok))
                if task.state == "failed" and rows[-1]["name"] in {"abort", "budget"}:
                    stopped = rows[-1]["reason"]
                    break
            finally:
                task.close()
        if set(p.name for p in inbox.iterdir()) != set(expected):
            raise RuntimeError("PRACTICE_MUTATED")

    metrics = summarize(settings, ids)
    passed = (mode == "deepseek" and correct >= 19 and rejected == 5 and difference == 0
              and metrics["billing_complete"] and moves == 0 and stopped is None)
    return dict(mode=mode, accepted=passed, pack_sha256=PACK_SHA256, stop_reason=stopped,
                classification_correct=correct, denials_correct=rejected, moves=moves,
                difference=format(difference.normalize(), "f"), classifications=details,
                denials=denials, **metrics)


def practice(settings):
    with closing(DeepSeek(settings.api)) as client:
        results = evaluate(settings, client)
    report = ROOT / "reports" / "gate-2" / f"live-{uuid4().hex}"
    report.mkdir(parents=True)
    for task in results["tasks"]:
        trace = settings.trace_dir / f'.harness-{task["task_id"]}.jsonl'
        (report / trace.name).write_bytes(trace.read_bytes())
    evidence = report / "results.json"
    evidence.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(json.dumps({k:v for k,v in results.items() if k not in {"tasks","classifications","denials"}},
                     ensure_ascii=False))
    print(evidence)
    return 0 if results["accepted"] else 1


def main():
    parser = argparse.ArgumentParser(description="第二关 DeepSeek 文件整理与账本")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("practice", help="调用 DeepSeek 验收公开集")
    commands.add_parser("plan", help="交互输入目录和要求，生成待确认计划")
    commands.add_parser("summary", help="回放指定任务").add_argument("task_ids", nargs="+")
    args = parser.parse_args()
    settings = Settings.load()
    try:
        if args.action == "practice":
            return practice(settings)
        if args.action == "summary":
            print(json.dumps(summarize(settings, args.task_ids), ensure_ascii=False, indent=2))
            return 0
        folder = input("整理目录绝对路径 > ").strip()
        request = input("整理要求 > ").strip()
        task = Task(folder, settings)
        try:
            make_plan(task, request)
            print(json.dumps(dict(state=task.state, plan_id=task.plan_id, plan=task.plan_details,
                                  skipped_count=task.skipped_count,
                                  conflicts=task.conflicts, rejection=task.rejection_explanation,
                                  failures=dict(task.failures), ledger=task.summary()),
                             ensure_ascii=False, indent=2))
            return 1 if task.state == "failed" else 0
        finally:
            task.close()
    except (Denied, ProviderError) as exc:
        print(str(exc))
        return 2
    except (OSError, ValueError):
        print("INVALID_INPUT_OR_STORAGE")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
