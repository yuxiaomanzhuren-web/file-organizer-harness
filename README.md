# 归序 · 本地文件整理 Harness

## 启动网页

在 Windows 上使用本机 NTFS 文件夹和 CPython 3.14。运行只需要 Python 标准库，无需安装前端依赖。真实分类使用 DeepSeek API。启动脚本优先读取 Windows 用户环境变量 `GENERATION_API_KEY`，为空时沿用当前终端的同名变量。密钥无需填入网页或配置文件。

将下面的 <项目目录> 替换为仓库所在目录。

```powershell
Set-Location -LiteralPath '<项目目录>'
.\start-web.ps1
```

看到启动地址后打开 [http://127.0.0.1:8766/](http://127.0.0.1:8766/)。服务只监听本机。若地址已经可用，直接打开即可。使用当前终端已继承的环境变量时也可运行 `py -3.14 -B -X utf8 server.py`。

1. 粘贴待整理文件夹的完整路径，例如 `D:\待整理`。空路径、无效路径和整盘根目录会被拦截。整理目录需与 [配置文件](config.toml) 指定的日志目录相互独立。
2. 填写整理要求，点击“生成整理计划”。程序递归扫描文件夹，按 [8 类扩展名规则](AGENTS.md#31-按文件类型分类用户裁决2026-12-18) 生成计划。准入会把整理要求发给 DeepSeek，分类只发送扩展名和固定规则。请勿在要求里填写敏感信息。生成计划会计费，拒绝后仍显示已发生的费用。
3. 核对每个文件的去向与理由。同名时逐一选“保留原名并移入”“加上序号后移入”或“留在原处”。同一目标最多保留一个原名，已存在的文件不会被覆盖。点“更新计划”后重新核对，旧版批准编号随即失效。
4. 点“批准并移动”才会执行，点“拒绝计划”则保留原文件。结果显示位置与数量核对、失败明细、本次费用、升级率和返工率。已归位文件自动跳过。按冻结规则，非空目录无可移动项时会提示空计划，空目录可点“批准并验证”。

任务串行运行。前一项等待确认时，后续任务排队。可用“任务记录”切回，刷新网页也可找回。确认默认等待 24 小时。等移动和核对完成后，在启动终端按 `Ctrl+C` 停止。服务重启会清空内存中的队列、计划和网页记录，独立的本机账本仍保留，未批准的任务不会自动执行。

## 整理中断后如何核对

**先保存完整任务编号、文件夹路径和结果清单。** 有对账清单时，结果页显示完整的 32 位任务编号，可以复制，或连同清单一起截图。“任务记录”中的 8 位短号仅供辨认。使用接口时保存提交返回的 `id`。若服务已经停止，可在配置的独立日志目录中找 `.harness-<32 位任务编号>.jsonl`，按时间和计划中的文件名核实任务，不能仅凭短号猜测。

- 批准时发现源文件变化，且拒绝记录写入正常时，旧计划仍待确认。请拒绝旧计划，检查目录，再重新生成计划。若连拒绝记录也无法写入，本任务立即失败，取消计时器并释放队列，文件不移动。
- 重名改选或重新展示计划时写日志失败，任务终止，旧计划失效。用户拒绝后写入失败仍按已拒绝处理，等待超时后写入失败仍按超时失败处理。以上情况都不移动文件。操作请求如返回 `500 TRACE_UNAVAILABLE`，先查看任务结果，避免重复提交。查询结果中的 `ledger.trace_complete=false` 和 `ledger.trace_error` 标明记录不完整。
- 移动前写入或同步意图失败，本次移动不会开始。移动后写账失败，或者没收到移动结果又无法确认原文件仍完好留在原处，程序立即停下本计划的后续移动并只读核对。任务结束后队列可以处理下一项。请先核对再批准涉及同一目录的其他计划。
- 程序只会自动推进队列和核对当前计划。重启不会恢复待确认任务、沿用旧批准、补移、重移或自动撤销已移动的文件。确认在移动前就失败的文件会单独列出原因，程序可以继续处理其余文件。

结果页箭头左侧是原位置，右侧是计划目标。两者都相对于本次指定的文件夹。请逐项比对文件名、大小、修改时间和必要的身份信息。

| 清单 | 人工核对方法 |
|---|---|
| 已移动 `moved` | 检查原位置已无该文件，目标位置的文件与原记录一致。若不一致，暂停并保留两处现状。 |
| 未执行 `not_executed` | 程序未发起这项移动。核查文件仍在原处，目标是否已有同名文件。需要整理时另出计划。 |
| 待核对 `unknown` | 可能已移动，也可能未移动。分别检查原位置和目标位置。两边都有、两边都没有或身份无法确认时，保留现场，找文件所有者核实。不要覆盖、删除或按旧清单再移一次。 |

已确认失败的尝试另列原因。例子中计划 3 个，首项移动后回执缺失，其余 2 个未执行。结果为确认移动 0、失败 2（含未执行 2）、待核对 1，合计 3。实际移动总数仍未知，接口的 `verification.moved` 为 `null`。请用 `verification.outcomes` 查看三项计数，避免把待核对项算成成功，或把未执行项重复相加。

在项目根目录可只读回放已有日志。按提示粘贴完整任务编号。回放不调用模型，不扫描整理目录，也不会重新执行。

```powershell
$taskId = Read-Host '请输入完整任务编号'
py -3.14 -B -X utf8 gate2.py summary $taskId
```

在输出的 `tasks` 数组中按 `task_id` 找到对应任务。若有对账清单，源文件到目标位置的映射在该任务的 `reconciliation.targets` 内。例如第一项的映射路径为 `tasks[0].reconciliation.targets`。

回放只读取以换行结束的完整记录。若末行截断，程序保留原文件，按前面完整记录汇总费用，并标记 `trace_complete=false`、`truncated_tail=true`。若最后能核实的状态仍在处理中，`state=null` 表示终态未知，`last_recorded_state` 是最后一条完整记录的状态。若故障发生在写入任何字节之前，磁盘上也可能只见历史 `waiting` 或 `planning`。它们不能证明任务仍在运行或仍可批准。旧版没有移动意图的日志也可能无法判定哪些文件尚未尝试。

`trace_complete=false` 表示操作记录不完整。持续不可写时，终态与现场清单可能只保存在内存中，回放能确认的项目可能更少。日志完整也可能明确记录了“移动结果未知”。`billing_complete=true` 只说明已知模型调用的费用结算情况。日志缺失、不可读或与现场不符时，停止操作并人工核实。核实后仍需整理的文件必须重新生成计划并再次批准。

## 本机 HTTP 接口

所有 POST 使用 `Content-Type: application/json`。路径、要求和决定放在请求体。错误统一返回 HTTP 状态码和 `{"code":"业务码","message":"中文说明"}`。接口遵循 [任务书第六节](AGENTS.md#6-接口契约)。

| 请求 | JSON 请求体 | 成功结果 |
|---|---|---|
| `POST /api/tasks` | `{"folder":"D:\\待整理","request":"按文件类型整理"}` | 202，返回 `id` 和 `state`，初始为 `pending` |
| `GET /api/tasks/{id}` | 无 | 200，返回状态、计划、计划编号、重名项、失败说明、验证结果和账本汇总 |
| `POST /api/tasks/{id}/approve` | `{"plan_id":"当前计划编号"}` | 202，已接受批准。继续查询任务，直到出现终态 |
| `POST /api/tasks/{id}/reject` | `{"plan_id":"当前计划编号"}` | 200，状态为 `rejected` |

网页复用 `POST /api/tasks` 完成以下两种操作，均不创建任务，也不调用模型。

- 路径预检发送 `{"folder":"D:\\待整理","check_only":true}`。成功返回 200 和 `{"valid":true}`，正式提交时还会再检查。
- 处理重名发送 `{"task_id":"任务编号","plan_id":"当前计划编号","choices":{"甲/a.txt":"keep","乙/a.txt":"rename","丙/a.txt":"stay"}}`。键须覆盖 `conflicts` 中全部源文件，值依次表示保留原名、自动加序号、留在原处。成功返回 200 和新版计划。客户端不能指定任意目标路径。未处理的冲突、旧版批准和重复批准会返回 409。

第三关记录见 [验收报告](reports/gate-3/report.md)、[确认前的计划](reports/gate-3/06-review.png) 和 [验证结果](reports/gate-3/08-result.png)。

## 全量测试与第二关命令行

在项目根目录运行以下命令。原有测试使用项目下的临时目录，返工测试使用系统临时目录。B-1 用例在 C 盘核对 NTFS 实际生成的短文件名。所有样本均由测试创建并清理。

```powershell
Set-Location -LiteralPath '<项目目录>'
py -3.14 -B -X utf8 -m unittest -v
```

单元测试使用离线回执。真实调用固定使用 `https://api.deepseek.com/chat/completions`，密钥只读 `GENERATION_API_KEY`。[启动脚本](run-gate2.ps1) 优先将 Windows 用户级同名变量传给本次 Python 进程。若用户级为空，则沿用启动终端已继承的同名变量。

```powershell
Set-Location -LiteralPath '<项目目录>'
.\run-gate2.ps1 practice
```

- `practice` 校验 [冻结练习集](PRACTICE-公开练习集.md) 的 SHA-256，按表中名称创建 20 个空文件。1 个整理任务和 5 个非整理请求逐一执行。真实模型评分、各题状态与日志副本保存在 `reports/gate-2/live-<编号>/`。
- `.\run-gate2.ps1 plan` 在本机交互输入路径和要求。准入向 DeepSeek 发送整理要求，逐文件分类只发送扩展名和固定分类规则。文件已在规范的“类别目录/文件名”位置时跳过逐文件调用和移动，计划旁的 `skipped_count` 单列数量。其他来源指向同一位置时仍报重名。命令展示待确认计划并关闭本次任务，移动需要宿主在同一活跃任务上另行取得用户批准。
- `py -3.14 -B -X utf8 gate2.py summary <任务编号> [其他任务编号 ...]` 回放账本。用实际编号替换占位内容，回放过程无需密钥。
- 正常结束返回 0，业务失败或公开集未达标返回 1，缺密钥或输入错误返回 2。缺密钥提示 `MISSING_API_KEY`。

## 账本汇总

Python 宿主可用 `planner.make_plan(task, request)`，读取 `task.plan_details` 和 `task.summary()`。任务关闭后用 `ledger.replay(settings, task_id)` 按编号回放，或用 `ledger.summarize(settings, task_ids)` 合并多个任务。汇总按任务编号去重，金额以十进制字符串表示，空分母返回 `null`。

| 字段 | 计算方法 |
|---|---|
| `cost` | 日志每行金额之和，按各次结算写下的单价和用量核算 |
| `calls` | 按预留编号完成结算处理的调用次数，扣除未计费失败与被拒请求 |
| `skipped_count` | 已归位并跳过分类的文件数。目录联接等非法条目单独记在列文件日志中 |
| `success_rate` | 最终通过扩展名校验的文件数 ÷ 已发起分类的文件数 |
| `upgrade_rate` | 调用过强档的文件数 ÷ 已发起分类的文件数 |
| `rework_rate` | 获准返工的文件数 ÷ 已发起分类的文件数。另报总次数 `retry_count` |
| `task_success_rate` | 汇总中通过任务数 ÷ 已通过和已失败任务总数 |
| `billing_complete` | 预留均已处理且没有待核实的回执时为真。为假时金额仅包含已知费用 |

逐文件指标在单个任务内按相对路径去重，跨任务按文件数加权。`unbilled` 和 `denied` 用量行从调用、分类、升级统计中排除，所有行的 token 和金额照常求和。已授权的返工仍按事件计数。公开集正确率另外使用冻结清单逐项核对，分母固定为 20。

## 调用边界

- 可信宿主通过 `Task(绝对目录, Settings.load())` 建立单个任务，在 `finally` 中调用 `close()`。任务和定时器在进程内存中，不提供重启恢复。
- 宿主调用 `dispatch(event, **args)`。模型仅返回准入判断或分类标签，宿主校验后产生事件，批准或拒绝计划仅由用户操作产生。
- 准入拒绝可用 `dispatch("deny", explanation="要求编写代码，超出文件整理范围。")`。`task.rejection_explanation` 供界面显示，日志使用固定拒绝码和通用说明，自由文本仅保存在任务内存中。
- 文件分类和级联升级归入出计划阶段。宿主在规则验证要求重判时发送 `dispatch("retry", source=文件名)`。返工按文件身份计数，改名和修改计划均保留次数。超限的文件进入失败清单，其余文件仍可提交批准。全部候选文件耗尽时直接报告失败。
- `present` 接收 `plan=[("a.txt", "文档/a.txt")]` 形式的相对路径对，返回当次 `plan_id`。用 `task.plan` 和 `task.conflicts` 查看计划和重名，用户决定后经 `revise` 重新提交。无冲突且批准编号匹配才允许执行。拒绝或改变计划后旧编号失效。
- 工具统一走 `task.tool`。出计划和待验证可以调用 `list_files` 和 `metadata`。列举结果可迭代读取普通文件，`result.as_dict()` 返回可序列化的 `files`、`directories`、`skipped`，后者按路径给出跳过原因。执行中仅开放 `move(source, target)`，目标须位于批准的子目录，按需在移动时创建目录。工具拒绝会抛出 `Denied` 并记录原因。
- 宿主在批准时递归保存目录清单。待验证阶段重新扫描，对照已批准的目标、文件身份、安全文件总数、跳过条目和实际移动记录。计划外普通文件应保持原位。核对失败直接进入 `failed`，原因可在 `task.failures` 查看。
- `state`、`failures`、`tokens`、`cost`、`trace_path` 分别提供状态、失败文件及原因、累计 token、累计金额和日志路径。

## 参数与记录

两档均使用 `deepseek-flash`。弱档配置为 `thinking.type = "disabled"`，沿用 `[api].max_output_tokens` 的 160 上限。强档配置为 `thinking.type = "enabled"` 和 `reasoning_effort = "high"`，独立的 `[strong].max_output_tokens` 为 2,048。Pro 仅作注释保留。强档升级仍以 `tier=strong` 计数。[思考参数](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)

回执的总输出已包含思考 token，按 Flash 输出单价一次结算。日志中 `reasoning_tokens` 为输出明细，供应商省略明细时为 `null`。本次诊断的响应正文仅保留 `category`。[强档切换报告](reports/gate-2-fix2/report.md)

[config.toml](config.toml) 的 `limits` 设置返工次数、确认等待秒数、单任务 token 与金额上限。`weak` 和 `strong` 设置模型和每百万 token 的人民币高峰单价。`pricing` 设置北京时间高峰范围、空闲折扣及年度假期。使用 API 回执的 `created` 判定时段，分别核算缓存命中、未命中与输出。费率按 [DeepSeek 官方价目](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 配置，2026 年假期参考 [国务院放假安排](https://www.beijing.gov.cn/zhengce/zhengcefagui/202511/t20251104_4258873.html)。变更配置后重新加载并创建任务。

`[storage].trace_dir` 指定宿主的独立日志目录，默认位于配置文件旁的 `.harness-traces`。可指定其他绝对路径，或相对配置文件的路径。宿主按目录身份检查两棵目录树是否分离，重叠则返回 `INVALID_TRACE_DIR`。无效整理目录和整盘根目录返回 `INVALID_ROOT`。每个任务独占创建一份 JSONL，逐行追加。旧版遗留在整理目录中的 Trace 继续受保护。

准入和出计划共享单任务预算。`api` 控制建连超时、建连次数、响应超时、输出上限和对话模板预留量。客户端复用 HTTPS 连接，重试只发生在 HTTP 请求发出前的建连阶段。每次调用前使用请求体 UTF-8 字节数加模板余量估算输入上界，以高峰全未命中单价和最大输出预留。实际用量按 [Chat Completions 回执](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/) 一次结算，随后检查预算。已扣费的异常超限回执仍会全额入账并停止。请求发出后网络中断或用量缺失会终止任务，标记待核实费用，避免自动重复扣费。

收到 `will_close` 的响应时，客户端先读取回执，再关闭连接。复用前检查空闲连接上的关闭信号。调用 `Task.settle()` 缺失 `pricing` 时返回 `MISSING_PROVIDER_SETTINGS`，保留待结算预留以供核对。

测试证据见 [第二关返工报告](reports/gate-2-fix/report.md)、[第二关报告](reports/gate-2/report.md)、[第一关返工报告](reports/gate-1-fix/report.md) 和 [第一关独立复审](reports/gate-1-rereview/rereview.md)。
