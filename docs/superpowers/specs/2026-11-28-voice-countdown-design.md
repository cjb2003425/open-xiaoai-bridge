# Voice Countdown Design

The Bridge handles one local countdown independently of the active AI backend. A user can say “倒计时五分钟” to create a timer, “倒计时还剩多久” to query it, or “取消倒计时” to cancel it. A new timer replaces the previous timer and the spoken confirmation says so. The timer survives the end of a conversation and Bridge restarts; an expired timer remains pending after restart until the speaker is available.

Recognize only unambiguous timer commands, not ordinary questions mentioning countdowns. Support Arabic and common Chinese numerals, seconds, minutes, hours and combined durations; reject zero or malformed durations without silently creating a timer. Local timer handling precedes generic exit-keyword matching so “停止倒计时” cancels rather than exiting. Ordinary speech continues to the configured backend.

Persist only the expiry and timer identity in a dedicated file under `data/`; write atomically and preserve credentials and other configuration. Use a monotonic deadline while running, a wall-clock expiry for restart recovery, and a unique generation to prevent replaced or cancelled timers from firing. Do not expose credentials. Retry while the speaker is unavailable before dispatch; once playback has been attempted, avoid automatic replay because the speaker's result can incorrectly report failure after audible playback.

At expiry, interrupt the active conversation or playback before announcing, as requested by the user. Serialize the reminder and native-wake session handoff; a later native wake can interrupt the reminder. An ambiguous playback result is logged and treated as complete, so an actual playback failure after dispatch can be missed. A crash between audible playback and persisting completion may cause a repeated reminder after restart. The native speaker KWS, existing ASR/VAD, direct backend routing, and wake interruption remain unchanged. Include automated coverage for parsing, replacement, cancellation, restart recovery, no-speaker delivery, and conversation routing; perform live speaker verification with a short countdown.

## End the conversation after local countdown commands

For setting, querying, or cancelling a countdown, speak the operation result and then end the current conversation immediately, without the continue-listening prompt or another listening turn. This also applies when the operation fails and an error is spoken. The countdown continues independently after the conversation ends. Subsequent native wakeups and ordinary AI conversations retain their existing behavior.

Apply the same handling to both local and native speech recognition paths. Reuse the existing conversation cleanup so recording and native listening are left in the appropriate state, while preserving the ability to interrupt playback. Automated tests must cover all three countdown operations, failure handling, both recognition paths, and unchanged ordinary conversation routing; verify the result on the speaker when available.
