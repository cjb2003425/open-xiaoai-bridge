# Countdown Conversation Completion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** End the current conversation immediately after speaking a local countdown operation result.

**Architecture:** Both recognition paths return a dedicated completion result after a countdown is handled. The conversation loop performs existing cleanup without starting another listening turn or playing the continue-listening prompt. Countdown scheduling and normal AI conversation are unchanged.

**Tech Stack:** Python asyncio, pytest, existing bridge conversation controller.

**Spec:** `docs/superpowers/specs/2026-11-28-voice-countdown-design.md`

## Global Constraints

- Speak setting, query, cancellation and error results before ending the conversation.
- Preserve native wakeup, ordinary continuous conversation and independent countdown reminders.
- Do not play the continue-listening prompt or wait for another turn after a local countdown command.

## Review Focus

- Setting a countdown ends the local-ASR conversation without a notification or another turn.
- Query and cancellation produce the same completion behavior.
- Native-ASR cleanup stops native listening when a countdown command finishes.
- Storage errors are spoken once and end the conversation.
- Ordinary speech still reaches the AI backend and remains in continuous conversation.

## Task 1: End local-command conversations

**Files:**
- Modify: `core/external_conversation.py`
- Test: `tests/test_countdown_integration.py`

**Interfaces:** `_handle_local_countdown(text, vad)` returns whether a command was handled; both `_run_one_turn_with_local_asr()` and `_run_one_turn_with_xiaoai_asr()` return a conversation-loop result string.

- [ ] Add failing tests covering setting, query, cancellation, storage failure, both ASR paths, cleanup, and ordinary backend routing. Assert the confirmation is spoken once, notification and additional listening are absent, and native listening cleanup occurs.
- [ ] Run `.venv/bin/python -m pytest tests/test_countdown_integration.py -q`; expect the new behavior tests to fail before implementation.
- [ ] Modify the command handler to stop recording, speak the response, and restore background recording for the next wakeup without notification or waiting for silence. Return a dedicated completion result from both ASR paths, and have the conversation loop invoke its existing exit cleanup for that result.
- [ ] Run `.venv/bin/python -m pytest tests/test_countdown.py tests/test_countdown_integration.py -q` and `.venv/bin/python -m pytest -q`; expect all tests to pass.
- [ ] Restart the bridge and verify connection; ask the user to verify the physical speaker and an actual reminder.
