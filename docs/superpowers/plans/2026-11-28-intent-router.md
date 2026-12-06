# 本地 Intent Router 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将现有提醒和退出的意图判断统一到独立本地路由层，同时保持 ChatGPT 普通聊天与 DeepSeek 工具兜底行为。

**Architecture:** `core/services/intent_router.py` 提供不可变路由结果、匹配及经验证的分发；现有倒计时服务仍负责唯一计时器和持久化。两个 ASR 路径共用同一结果处理；DeepSeek 的模型工具只产生提案，由路由层校验原文和参数后分发。音频、网络及会话生命周期仍由原控制器管理。

**Tech Stack:** Python 3.12、asyncio、pytest、现有本地 ASR、ChatGPT 和 DeepSeek 后端。

**Spec:** `docs/superpowers/specs/2026-11-28-intent-router-design.md`

## Global Constraints

- 本期不新增模型、网络请求、语音功能或同音词自动替换；不修改现有计时状态文件格式。
- 本地提醒优先于退出，指令执行和澄清播报后结束本轮；普通聊天保留连续对话。
- 保留 ChatGPT 的普通聊天行为和 DeepSeek 单次请求工具兜底；不向其他后端新增工具能力。
- 参数不完整、含否定或多意图、模型响应无效、用户中断时不改变提醒状态。
- 保留现有未提交的 ChatGPT 播报兼容修复与耗时记录；不将其擅自并入提交。

## Review Focus

- “停止倒计时”必须取消提醒，而“如何停止倒计时”不得取消或退出。
- “不要取消提醒”“十秒后提醒我关火还是喝水”和同音误识别不能擅自修改已有提醒。
- 两次工具调用、异常 JSON、额外字段和时长与原文不一致必须拒绝且不执行。
- 用户打断后的迟到结果、取消过程及持久化失败不得造成延迟执行或状态丢失。
- ChatGPT、本地及原生 ASR、其他后端必须保留原有对话、播报和清理行为。

## Task 1: 统一本地识别与执行

**Files:** Create `core/services/intent_router.py`; modify `core/services/countdown.py` only where required to avoid duplicate parsing; test `tests/test_intent_router.py` and existing `tests/test_countdown.py`.

**Interfaces:** `IntentResult` is an immutable typed result containing `status`, `intent`, `arguments`, `original_text`, and `source`; `IntentRouter.match(text: str, exit_keywords: list[str]) -> IntentResult` performs pure matching; `await IntentRouter.execute(result, countdown) -> str` executes a validated reminder intent and returns its spoken result. Status values: `unmatched`, `command`, `clarify`, `exit`.

- [ ] Add tests showing `停止倒计时` → `command/cancel`, `如何停止倒计时` → `unmatched`, `退出` → `exit`, `提醒我` without duration → `clarify`, and empty text → `unmatched`.
- [ ] Add tests for existing duration/subject examples, conflict, negation, discussion, multiple actions and unrecognized homophones; confirm `execute` never calls `countdown.execute` on invalid or ambiguous results and preserves the original text.
- [ ] Run `.venv/bin/python -m pytest tests/test_intent_router.py tests/test_countdown.py -q`; expect the new router tests to fail.
- [ ] Implement the router using the existing `parse_countdown_command` and `CountdownService.execute`, explicit matching precedence and safe rejection; do not duplicate timer state or introduce global text correction.
- [ ] Re-run the same command; expect all tests to pass.

## Task 2: 两条 ASR 路径共用路由

**Files:** Modify `core/external_conversation.py`; test `tests/test_countdown_integration.py` and `tests/test_chatgpt.py`.

**Interfaces:** Both `_run_one_turn_with_local_asr()` and `_run_one_turn_with_xiaoai_asr()` call one shared local routing handler; its completion maps to existing `local_done`, `exit`, or backend continuation behavior.

- [ ] Add integration tests for both recognition paths: set/query/cancel, clarification, normal chat, explicit exit and discussion; assert exactly one response, no continue-listening prompt or farewell for local commands, and correct native listening cleanup.
- [ ] Run `.venv/bin/python -m pytest tests/test_countdown_integration.py tests/test_chatgpt.py -q`; expect new integration tests to fail before migration.
- [ ] Replace duplicated countdown and exit routing with the shared handler, retaining stop/start recording, interruption, ChatGPT speaker fix and timing instrumentation.
- [ ] Re-run those tests; expect them to pass. Verify other backend tests and existing local command behavior remain unchanged.

## Task 3: DeepSeek 工具结果共用校验

**Files:** Modify `core/openai_conversation.py`, `core/openai.py`, `core/services/intent_router.py` as needed; test `tests/test_reminder_tools.py` and `tests/test_intent_router.py`.

**Interfaces:** `IntentRouter.from_tool(name, arguments, original_text) -> IntentResult` produces a validated command or clarification without executing it; `IntentRouter.execute(...)` from Task 1 performs the only reminder dispatch.

- [ ] Add tests for valid set/query/cancel, duplicate or unknown tools, malformed JSON, extra fields, altered seconds/subject, decimal, negation, conditional and multi-action input; assert invalid proposals leave an existing timer unchanged.
- [ ] Add cancellation/interruption tests that deliver a valid tool proposal after the controller has stopped and assert no execution; verify DeepSeek uses one model request and ChatGPT/other backends do not receive tool definitions.
- [ ] Run `.venv/bin/python -m pytest tests/test_reminder_tools.py tests/test_intent_router.py -q`; expect new tests to fail.
- [ ] Move existing tool validation and dispatch into the router, preserve the existing single-request and cancellation behavior; never execute inside a detached model request task.
- [ ] Re-run the same tests; expect all to pass.

## Task 4: 全量验证与文档

**Files:** Modify `README.md`; test the full suite.

- [ ] Run `.venv/bin/python -m pytest -q` and `git diff --check`; expect all tests to pass and no whitespace errors.
- [ ] Review the complete diff, confirm no credentials or countdown state are staged, and preserve pre-existing ChatGPT fixes. Do not commit unrelated changes.
- [ ] Update `README.md` with routing order, backend-specific fallback, supported reminders and ASR/ambiguity limitations.
- [ ] Restart the bridge only after confirming persisted timer state is preserved; verify ChatGPT remains selected and the speaker reconnects. With the user, test a short timer, query, cancellation, expiry and ordinary chat. Report actual results and any unverified behavior.
