# 本地指令与事项提醒实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将自然表达的倒计时和带事项的相对时间提醒识别为本地指令，并在到期时播报事项。

**Architecture:** 本地解析器严格识别受支持的意图和参数，未匹配内容继续交给当前 AI。倒计时服务在现有单槽、原子持久化和到期调度基础上保存事项，播报回调接收该计时任务的事项快照。

**Tech Stack:** Python、asyncio、pytest、音箱现有 TTS。

**Spec:** `docs/superpowers/specs/2026-11-28-local-reminder-intent-design.md`

## Global Constraints

- 只保留一个倒计时或提醒，新设置替换旧的；相对时长范围 1 秒至 7 天。
- 本地指令播报后结束本轮，不播告别语；普通聊天、音箱唤醒和到期打断行为不变。
- 保持旧状态文件兼容，存储失败保留原状态；不将事项当作设备命令执行。
- 不支持绝对时间、重复提醒或静默丢弃附加条件；播报请求后的不确定结果不自动重播。

## Review Focus

- 含标点或礼貌词的明确指令仍应执行，但讨论性问题不得被执行。
- 无时长、零时长、超过七天和复杂条件不得意外替换现有提醒。
- 旧状态文件没有事项字段时应正常恢复和播报普通计时。
- 保存失败或新提醒替换旧提醒时，计时和事项必须作为整体回滚或替换。
- 播报中的旧提醒被取消、替换或打断时，不得将新事项播报为旧提醒。

## Task 1: 意图和参数解析

**Files:** Modify `core/services/countdown.py`; test `tests/test_countdown.py`.

**Interfaces:** `parse_countdown_command(text: str)` returns `None` for unrelated text, or a structured action containing seconds and optional subject for supported timer commands; update its existing callers and tests together.

- [ ] Add tests for “帮我倒计时五分钟”, “设置一个五分钟倒计时”, “五分钟后提醒我” and “五分钟后提醒我关火”, including punctuation and Chinese/Arabic numerals; assert the correct action, duration and optional subject.
- [ ] Add tests asserting concept questions remain unmatched, missing/invalid durations prompt locally, and absolute dates, recurring instructions and additional conditions are never silently converted to ordinary timers.
- [ ] Run `.venv/bin/python -m pytest tests/test_countdown.py -q`; expect new tests to fail.
- [ ] Implement conservative full-intent parsing and parameter validation, preserving existing supported commands and ordinary-question routing.
- [ ] Run `.venv/bin/python -m pytest tests/test_countdown.py -q`; expect all parser and existing service tests to pass.

## Task 2: 事项持久化与到期播报

**Files:** Modify `core/services/countdown.py` and `core/app.py`; test `tests/test_countdown.py` and `tests/test_countdown_integration.py`.

**Interfaces:** `CountdownService` owns an optional subject alongside its timer identity and expiry; its announcement callback receives the subject snapshot of the expiring timer. `MainApp._announce_countdown(subject)` speaks the supplied subject or the existing ordinary countdown message.

- [ ] Add tests for confirmation and query including “关火”, no-subject reminders, replacement and cancellation, old state file recovery, restored subject, save failures rolling back subject, and expiry passing the correct subject snapshot.
- [ ] Add integration tests asserting reminder speech is “时间到了，提醒你关火。” and ordinary expiry stays unchanged; verify active conversation interruption and local command completion on both recognition paths.
- [ ] Run `.venv/bin/python -m pytest tests/test_countdown.py tests/test_countdown_integration.py -q`; expect subject tests to fail.
- [ ] Implement atomic subject persistence, compatibility with old state, transactional replacement/cancel/expiry, query/confirmation speech, and subject-aware announcement; preserve existing retry and interruption behavior.
- [ ] Run `.venv/bin/python -m pytest tests/test_countdown.py tests/test_countdown_integration.py -q` and `.venv/bin/python -m pytest -q`; expect all tests to pass.
- [ ] Inspect the complete change for command injection and regressions, restart the service without discarding a pending timer, and confirm the speaker reconnects. Ask the user to verify a short reminder and its spoken item.
