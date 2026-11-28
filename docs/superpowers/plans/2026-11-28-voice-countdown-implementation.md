# Voice Countdown Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Provide one persistent, locally controlled voice countdown with spoken confirmation, query, cancellation and expiry notification.

**Architecture:** Parse explicit timer commands before backend routing; an application-lifetime service owns the timer, persists its identity and wall-clock expiry, and announces an overdue timer when the speaker is usable. On expiry interrupt the active conversation or playback and serialize reminder playback with native-wake handoff.

**Tech Stack:** Python asyncio, local JSON state, existing speaker/TTS and VAD services, pytest.

**Spec:** `docs/superpowers/specs/2026-11-28-voice-countdown-design.md`

## Global Constraints

- A new timer replaces the only existing timer; support spoken start, query, and cancellation.
- Preserve native KWS, ASR/VAD settings, AI backend credentials, and existing user changes.
- Never let an unrelated question or generic exit word accidentally mutate a timer.
- Retain timer state over a Bridge restart; no credentials in the state file.

## Review Focus

- Replaced/cancelled timers cannot produce a late notification; verify generation checks.
- Restart with an overdue timer triggers one pending notification; verify recovery and durable state.
- Offline speaker does not silently discard the reminder; verify retry behavior.
- Natural language questions mentioning a timer are not interpreted as commands; verify strict parsing.
- A reminder during ongoing speech interrupts it and restores the native-wake path; verify coordination and live behavior.

### Task 1: Timer service and command parsing

**Files:** Create `core/services/countdown.py`; test `tests/test_countdown.py`.

**Interfaces:** Consume explicit recognized text and speaker availability; produce an optional local response and manage one persisted expiry.

- [ ] Test Chinese and numeric durations, compound units, invalid duration, non-command text, query and cancellation.
- [ ] Test replacement/cancellation races, persistence/restart, overdue recovery and failed/offline playback with controlled clocks and mocked speaker.
- [ ] Implement timer parser and one-owner scheduler; use atomic state writes, bounded retries and generation checks.
- [ ] Run `.venv/bin/python -m pytest tests/test_countdown.py -q` and require a pass.

### Task 2: Conversation and lifecycle integration

**Files:** Modify `core/external_conversation.py`, `core/app.py`, and relevant lifecycle/playback components; test `tests/test_countdown_integration.py`.

**Interfaces:** Consume Task 1's timer service and recognized ASR text; produce spoken local response and an independently scheduled reminder.

- [ ] Test timer commands are handled before generic exit keywords and never sent to AI; ordinary questions are unchanged.
- [ ] Test a timer survives conversation exit, new wakes, replacement and app restart; verify the reminder interrupts the active conversation before playback.
- [ ] Integrate initialization/shutdown and speaker delivery using the existing application loop and playback path.
- [ ] Run focused timer/conversation tests and `.venv/bin/python -m pytest -q`; inspect `git diff --check`.
- [ ] Restart only after automated verification; confirm speaker, ASR/VAD, native KWS and backend health, then live-test a short timer, query, cancellation and replacement.
