# 混合提醒指令实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 本地规则优先，未命中的提醒指令由 DeepSeek 工具调用识别，本地严格校验并执行。

**Architecture:** 扩展现有本地查询规则；倒计时服务提供结构化、统一校验的操作入口；OpenAI 兼容后端的语音会话请求可返回普通文本或单个提醒工具调用；对话控制器播报本地操作结果并结束本轮。其他调用路径及其他后端保持原行为。

**Tech Stack:** Python asyncio、OpenAI 兼容 Chat Completions API、pytest。

**Spec:** `docs/superpowers/specs/2026-11-28-hybrid-reminder-tools-design.md`

## Global Constraints

- 不启动 xiaozhi-server；不改变当前唤醒、语音识别、计时器持久化和到期播报方式。
- 本地优先；设置只接受 1–604800 整数秒及有限长度事项；一次最多执行一个允许的工具。
- 失败或参数不明确时不改变已有计时，不编造结果；本地成功后按原单槽语义执行。
- 本地工具播报结束后不继续对话、不播告别；普通聊天保持原行为及历史。
- 不改动其他服务供应商的接口行为；不输出密钥或将事项作为 shell 命令执行。

## Review Focus

- 模型返回多个工具、非法 JSON、未知工具或多余字段时必须拒绝，不能执行任何动作。
- 布尔值、负数、浮点、超限秒数、超长事项和缺失参数都不能改变已有计时。
- 网络失败、请求超时、对话被中断时不能在后台延迟执行旧指令。
- 普通回答及其他后端的历史、超时和连续对话不发生回归。
- 重启、替换、持久化失败以及定时到期与工具调用竞争时不能损坏或重复执行提醒。

## Task 1: 本地查询与结构化提醒操作

**Files:** Modify `core/services/countdown.py`; test `tests/test_countdown.py`.

**Interfaces:** `parse_countdown_command(text)` 保持现有三元组结果；新增 `CountdownService.execute(action, seconds=None, subject=None)` 返回本地播报文本，供现有文字处理和远程工具共用。

- [ ] 补充测试：`定时器还剩多长时间`、`查看定时器剩余时间`、`倒计时还剩多长时间` 应为查询，`如何查看定时器剩余时间` 应交给聊天。
- [ ] 补充测试：结构化设置、查询、取消、替换及保存失败回滚；错误 action、bool/浮点/超限 seconds、额外字段及非法 subject 不能改变已有状态。
- [ ] 运行 `.venv/bin/python -m pytest tests/test_countdown.py -q`，确认新增测试失败。
- [ ] 实现精确查询表达、严格结构化校验，以及文字和结构化入口复用相同业务操作；不复制持久化逻辑。
- [ ] 重新运行相同测试，确认全部通过。

## Task 2: 单次请求与本地工具执行

**Files:** Modify `core/openai.py`, `core/openai_conversation.py`, `core/external_conversation.py`; test `tests/test_openai.py`, `tests/test_countdown_integration.py` and a focused new test module if needed.

**Interfaces:** 新增仅供 OpenAI 语音控制器使用的结构化结果类型，明确区分 `chat`、`tool`、`error`；保留现有 `send`、`_send_and_track`、`_wait_response` 面向其他调用方的字符串契约。工具执行通过 `CountdownService.execute`，不让后台请求任务自行修改状态。

- [ ] 模拟 API 增加失败测试：普通回答仍正确记录历史；合法的设置/查询/取消返回单个工具结果，工具与普通聊天共用一次请求；无效 JSON、未知/多个工具、额外字段拒绝执行。
- [ ] 模拟本地及原生语音识别路径：工具结果经本地操作后只播报一次并结束，不调用退出告别；普通结果保留连续对话；非 OpenAI 后端路径不变。
- [ ] 增加超时、中断、请求失败和迟到响应测试：不会执行过期结果或修改计时，且失败不声称成功。
- [ ] 运行 `.venv/bin/python -m pytest tests/test_openai.py tests/test_countdown.py tests/test_countdown_integration.py -q`；确认新增测试失败。
- [ ] 为语音控制器添加结构化单次聊天请求和工具定义，在控制器任务内校验并执行单个工具；普通调用保留旧接口。拒绝歧义及不支持的时间条件。
- [ ] 运行上述测试及 `.venv/bin/python -m pytest -q`，确认通过；审查密钥、命令注入和历史管理。
- [ ] 不清除现有计时状态地重启服务，确认音箱重新连接；测量本地和远程请求延迟，邀请用户使用短计时完成实机验证。
