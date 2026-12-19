# 第一关返工独立复审报告

- **复审对象**：`harness.py`、`ledger.py`、`_scope.py`、`config.toml`、`test_gate1.py`、`test_gate1_fix.py`、`README.md`、`reports/gate-1-fix/`
- **复审依据**：已冻结任务书 `AGENTS.md`（含 2026-12-18 第三节用户裁决修订）、首轮审查报告 `reports/gate-1-review/review.md`、施工返工报告 `reports/gate-1-fix/report.md`
- **复审时间**：2026-12-18
- **复审环境**：Windows 本地、NTFS（同时在 `D:` 工作盘与 `C:` 系统临时盘实测）、CPython 3.14.0
- **复审结论**：**通过（PASS）**。用户裁决的 8 项修复（`B-1`、`M-1`、`M-2`、`M-3`、`M-5`、`S-1`、`S-2`、`S-3` 含 4 子项）均经代码走查与独立对抗实测确认真解决；`M-4` 按用户裁决归第二关。本次复审新发现 **阻断 0 / 重要 0 / 建议 1**，第一关骨架可放行进入第二关。

---

## 一、独立重跑测试与数字核对

在项目根目录独立执行：

```powershell
Set-Location -LiteralPath 'D:\自建文件harness'
py -3.14 -B -X utf8 -m unittest -v
```

| 核对项 | 返工报告声称 | 独立复验结果 | 结论 |
|---|---:|---:|---|
| 全量单元测试 | 49/49（原有 22 + 新增 27） | **49/49** 通过（2.975s，0 失败 / 0 错误 / 0 跳过） | **属实** |
| 逐行日志审计 | 542 行（state 407 / tool 102 / usage 23 / reserve 10） | **542 行**（原有 331：state 240 / tool 83 / usage 8；新增 211：state 167 / tool 19 / usage 15 / reserve 10） | **属实** |
| 表外转移拦截 | 104/104 | **104/104**（9 状态 × 13 事件 − 13 合法边 = 104，全拒且留痕） | **属实** |
| 账本求和误差 | 金额 0 元，token 0 | **0**（49 项测试全量 `audit` + 独立复算 `reports/gate-1-fix/sample.jsonl`：17 行 / 26 token / 0.000045 元 / 前后状态连续 `True`） | **属实** |
| 无请求自动超时专项 | 5/5 | 独立循环复跑 `test_wait_expires_even_without_incoming_requests` **5/5** 通过（每次约 1.05s） | **属实** |
| 红线代码扫描 | 无删除/无网络/无密钥 | 正则全仓复扫：生产代码零 `unlink`/`rmtree`/`remove`/`rmdir`、零网络调用、零密钥与环境变量读取、零硬编码上限与单价 | **属实** |

---

## 二、8 项修复逐项核对与独立对抗实测

| 条目 | 首轮级别 | 返工核对结论 | 代码依据与独立对抗验证记录 |
|---|---|---|---|
| **B-1** | 阻断 | **已解决** | 1. Trace 目录独立配置（`config.toml` `[storage].trace_dir`，`ledger.py:57-65`），`Scope.__init__`（`_scope.py:114-151`）按 `(st_dev, st_ino)` 拦截同址、父子重叠、盘符根、目录联接及 8.3 短路径重叠（`INVALID_TRACE_DIR`）。<br>2. `Scope.snapshot`（`_scope.py:171-180`）以 `path.resolve(strict=True).relative_to(self._canonical_root).as_posix()` 校验真实规范路径，彻底封死 8.3 短名别名。<br>3. **C 盘实测复现**（`C:\Users\...\Temp`）：构造真实 NTFS 短名 `HARNES~1.JSO`（独立目录旧日志、根目录遗留旧日志）及嵌套长子目录遗留日志 `VERYLO~1/HARNES~1.JSO`，并以 `root` 自身 8.3 短路径构造 `Task`；上述全部 9 组 `metadata` 与 `present` 攻击均被 `UNSAFE_PATH` 拦截；`VERYLO~1/real.txt` 短路径访问普通文件亦被拦截，而规范长路径正常读取；目录内含遗留 Trace 时 `list_files → present → approve → move → verify` 仍可正常 `passed`。 |
| **M-1** | 重要 | **已解决** | `_scope.py:123-128` 强制要求 `len(path.parts) >= 2` 并对盘符锚点执行 `_safe_stat`，所有异常统一转业务错误 `Denied("INVALID_ROOT")`。独立对抗测试 12 组非法根路径（`""`、`"   "`、`"C:"`、`"C:\\"`、`"D:/"`、`"Z:\\"`、`"C:\\."`、`\\?\D:\x`、`\\host\share\box`、含 `..` 路径、不存在目录、普通文件），经 `Scope` 与 `Task` 共 24 次调用全部稳定返回 `INVALID_ROOT`，无原生 `FileNotFoundError` 泄漏。 |
| **M-2** | 重要 | **已解决** | `harness.py:240-241,273-284,313-370`：批准时递归采集 `_baseline` 与 `_skipped`，验证时重扫并核对文件身份、目标位置、计划数、全目录安全文件总数、计划外新增/消失/多移及跳过条目变更。独立对抗实测：<br>• 空目录批准空计划后在 `executing` 新增空子目录 → `failed`（`".": "EMPTY_PLAN"`）；<br>• 计划移动完成后在原路径新建同名文件 → `failed`（`"a.txt": "UNPLANNED_FILE"`）；<br>• 共享大小写变体目标目录（`doc/a.txt` + `DOC/b.png`）→ 正常 `passed`；<br>• 跳过条目（硬链接）在执行期被外部删除 → `failed`（`"hl.txt": "SKIPPED_ENTRY_CHANGED"`）；<br>• 叠加原有新增用例确认数量不变的多移、嵌套新增、消失、非空目录空计划、复扫失败均正确落入 `failed`。 |
| **M-3** | 重要 | **已解决** | `harness.py:17,26,204-205,220-229,427`：`admission` 新增 `budget → failed` 边，`charge`/`reserve`/`settle` 开放 `admission` 且与 `planning` 共用预算；`deny` 支持可选 `explanation`（缺省为 `DENIAL_EXPLANATION`，空白/非字符串报 `BAD_ARGUMENTS`），自由文本仅存 `task.rejection_explanation`，日志只记固定通用说明与业务码 `NOT_ORGANIZATION`，不落不可信自由文本。 |
| **M-4** | 重要 | **延后（用户裁决归第二关）** | 按用户裁决未在第一关实现汇总查询接口；同时本轮已在 `charge`/`reserve`/`settle` 补齐 `source` 与 `retries` 日志字段（见 `reports/gate-1-fix/sample.jsonl:7-11`），为第二关指标聚合打好基础。 |
| **M-5** | 重要 | **已解决** | 对照 2026-12-18 修订版 `AGENTS.md` 第三节：`retry` 迁至 `planning`（`retry → (planning, failed)`），返工计数与耗尽集合绑定文件 `(st_dev, st_ino)` 且同时校验路径名；`executing` 仅开放 `finish` 与已批准 `move`（禁止 `retry`/`revise`/`charge`/`reserve`/`list_files`/`metadata`）。独立对抗实测：文件耗尽返工后被删除并在同路径新建不同 inode 文件，提交计划仍被 `FILE_FAILED` 拦截。 |
| **S-1** | 建议 | **已解决** | `_scope.py:26-35,182-221`：`list_files` 返回可迭代的 `Listing(list)`，附带 `.directories`、`.skipped` 与可序列化的 `.as_dict()`；硬链接、目录联接、遗留日志按项跳过并记原因，不中断其余文件扫描；不可读子目录不影响其他文件处理，但在 `verify` 阶段 fail-closed 报告 `VERIFY_UNAVAILABLE`。 |
| **S-2** | 建议 | **已解决** | 独立 `trace_dir` 下，被拒（`deny`/`reject`）、预算失败、超时及通过任务均在整理目录内新增 0 个 Trace 文件；遗留日志受 `B-1` 保护不被读取或移动。 |
| **S-3** | 建议 | **已解决（4/4）** | 1. **深度冻结**：`TRANSITIONS`（内外层）、`PARAMETERS`、`TOOLS`、`EVENTS` 全部冻结为 `MappingProxyType`/`frozenset`（`harness.py:15-30`）。<br>2. **定时器防早醒**：`_wake(plan_id)` 校验状态与 `plan_id`，早醒按剩余时间重设，旧计划回调不干扰新计划；独立复跑 5/5 通过。<br>3. **预留与实结**：`reserve`/`settle` 实现单任务单一在途预留与实结；独立对抗实测负数结算保持预留不释放、`0/0` 结算干净释放、超预留回执（token 与金额）如实记账（误差 0）并立即转 `failed`（`BILLED_OVERRUN`）。<br>4. **8.3 目标预检**：`alias_target` 在 `_present` 与 `Scope.move` 双重拦截；独立实测小写 `doc/verylo~1.txt` 及 C 盘点文件 `.a` 实际生成的短名 `A67ED~1` 均被正确识别为 `True` 并拦截。 |

---

## 三、本轮新发现

- **阻断**：0 项
- **重要**：0 项
- **建议（1 项，面向第二关接入提醒）**：
  - **[R2-S-1] 宿主在 `settle()` 后需显式检查终态并在异常路径兜底结算**（`harness.py:456-473`）：当 `settle()` 触发 `BILLED_OVERRUN` 或恰好触顶 `BUDGET_LIMIT` 时，方法返回 `None` 并将任务转为终态 `failed`（不抛异常）；此外若真实网络请求在发往 DeepSeek 前或连接中断后未产生计费，宿主须在 `finally` 中调用 `settle(key, 0, 0)` 释放唯一在途预留，避免后续状态转移一直被 `USAGE_PENDING` 阻塞。此项不影响第一关放行，仅作第二关接入约束记录。

---

## 四、只读边界确认

本次复审未修改任何施工方代码、配置、测试或 `HANDOFF-施工.md`、`reports/gate-1/`、`reports/gate-1-fix/`；所有对抗测试均在临时目录执行并自动清理，未在项目根目录生成 `.harness-traces` 或残留缓存。
