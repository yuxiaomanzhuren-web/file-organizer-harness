# 第二关 · Flash 强档切换与单次诊断

2026-12-19，按用户裁决，弱档和强档均使用 `deepseek-flash`。单次真实诊断成功，格式和类别校验均通过，账本差额 0 元。全量离线回归 108/108 通过，待独立复审。

## 真实诊断

| 核对项 | 实测结果 |
|---|---|
| 请求 | 强档 1 次，弱档 0 次，建连 1 次 |
| 模型和参数 | 回执模型名 `deepseek-flash`，请求 `thinking.type=enabled`，`reasoning_effort=high` |
| 分类 | 输入 `.txt`，返回“文档”。JSON 仅含一个字符串字段 `category`，通过任务书 3.1 的扩展名校验 |
| 输入 | 197 token，缓存命中 0，未命中 197 |
| 输出 | 49 token，含思考 43、其余输出 6 |
| 合计 | 246 token，账本入账 0.000393 元，复算差额 0 元 |
| 状态 | 8 行 Trace，1 笔预留、1 笔结算、0 笔待结算。计划停在待确认，移动 0 次 |

[类别字段原始值](strong/response.json) · [诊断结果](strong/result.json) · [Trace](strong/.harness-f3610a06fb3646b5ad6188ca6048a360.jsonl) · [独立复算](audit.json)

诊断使用临时空文件 `a.txt`，宿主直接进入出计划阶段。为核对实际分类路径，本次采用 [正式分类提示词](../../planner.py)，模型收到固定的 8 类规则及扩展名。回执正文只保存返回的类别字段，思考文本未落盘。上一轮使用 Pro 和简短提示词，两个条件都发生了变化，本轮结果仅说明当前方案通过了该样例。

## 配置与计费

| 档位 | 模型 | thinking.type | reasoning_effort | 输出上限 |
|---|---|---|---|---:|
| 弱档 | deepseek-flash | disabled | 省略 | 160 |
| 强档 | deepseek-flash | enabled | high | 2,048 |

[配置文件](../../config.toml) 中 Pro 及其单价保留为注释。弱档沿用原有输出上限，强档单独设置 2,048 token，为思考和最终 JSON 留出空间。请求和预留采用相同的输出上限。单任务预算仍为 50,000 token 和 1 元。[思考参数说明](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)

按回执创建时刻计算，此次为北京时间周六空闲时段。输入未命中每百万 1 元，输出每百万 4 元，费用为 (197 × 1 + 49 × 4) ÷ 1,000,000 = 0.000393 元。采用 `completion_tokens` 作为输出总量，`completion_tokens_details.reasoning_tokens` 是其中的明细，只计一次。明细缺失时留空，仍按完整输出结算。金额依据已配置单价和真实 token 用量计算。[官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) · [用量字段](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/)

单任务及跨任务指标继续按档位事件和文件计数。历史完整轮 6 个任务回放后原有汇总字段全部一致，上一轮 Pro 的 69 token、0.0003555 元也可按原日志复现。本次直接指定强档的连通核对独立归档，公开集成绩沿用 [原始验收记录](../gate-2/live-6ae4fea0978e4afca2e5809b9263f4a2/results.json)。

## 离线回归与交接

- 全量 108/108，失败 0、错误 0、跳过 0。原 98 个测试名称全部保留，新增 10 项。[全量测试输出](tests.txt) · [新增测试](../../test_gate2_fix2.py)
- 既有测试同步调整了级联思考开关、Flash 离线费率、错误模型名及换价回放夹具。新增覆盖配置切换、强档预算预留、思考数量边界、单次计费、类别原值保存和多余字段拒绝。
- 项目根目录执行 `py -3.14 -B -X utf8 -m unittest -v` 复跑离线测试。[单次诊断脚本](../../strong_check.py) 独立于测试发现，已有证据目录保护可避免重复扣费。
- 日本时间 13:26 开始，13:29 完成真实诊断，13:30 完成全量复测和复算，含归档约 5 分钟。本轮为第二关第 2 轮调整。
