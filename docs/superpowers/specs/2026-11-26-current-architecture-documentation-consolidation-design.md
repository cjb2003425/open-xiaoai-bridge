# Current Architecture Documentation Consolidation Design

## Goal

Make every maintained project document describe the current architecture. Remove
obsolete design alternatives instead of leaving historical files that can be
mistaken for supported behavior. Git history remains the record of superseded
experiments and decisions.

## Current Architecture Baseline

The rewritten documentation must consistently state all of the following:

- The speaker's native KWS detects `小爱同学` and the speaker firmware owns the
  single `我在` acknowledgement.
- The native Xiaomi conversation after wake is suppressed. It is not a supported
  question-answering path.
- The Bridge receives the `native_kws` handoff, records PCM audio, uses its own
  VAD, and transcribes speech with the configured Paraformer model.
- Xiaomi ASR is not used by the current voice-question path.
- A native wake starts the configured external conversation without another
  acknowledgement or ready sound.
- The ChatGPT backend is a tool-free, text-only ordinary Q&A backend. It uses
  official Sign in with ChatGPT, browser authorization, a loopback callback,
  PKCE/OIDC validation, a stable `urn:uuid:` host identifier, refresh-token
  rotation, model discovery, and the official Responses API.
- ChatGPT credentials are separate from TTS credentials and from the
  OpenAI-compatible backend.
- The OpenAI-compatible backend remains available for services such as DeepSeek,
  Ollama, and LM Studio. It uses API-key-compatible configuration only and does
  not implement Device OAuth.
- The architecture does not require or name a particular server CPU, machine
  model, or operating system.
- The active defaults are Paraformer, the explicit
  `sherpa-onnx-paraformer-zh-2024-03-09` model directory, VAD minimum speech
  250 ms, minimum silence 1200 ms, and threshold 0.1.

## Documentation Structure

The maintained documentation set will contain:

1. `README.md` as the operator-facing installation, configuration, login, and
   usage guide.
2. One canonical current-system architecture specification covering the complete
   wake-to-playback data flow and backend boundaries.
3. Three focused specifications:
   - native wake and recording handoff;
   - VAD and Paraformer ASR;
   - ChatGPT SIWC and OpenAI-compatible backend separation.
4. Corresponding implementation plans only where they describe the code that is
   still present and supported.

Obsolete design and plan files will be deleted after their still-relevant facts
are incorporated into this maintained set. This includes Device OAuth, server
KWS/custom wake-word alternatives, Xiaomi-ASR paths, superseded SenseVoice model
selection, hardware-specific benchmarks, and abandoned backend experiments.

## README and Configuration Contract

The README will present the current native-wake flow first. It must not imply
that Bridge-side KWS or Xiaomi ASR is required for the supported deployment.
Configuration examples must match `config.py`, including Paraformer and the
1200 ms silence window. ChatGPT instructions must document browser login, SSH
port forwarding, credential/host-ID persistence, model selection, smoke testing,
and `CHATGPT_ENABLE=1` startup.

Legacy configuration branches may remain in code for compatibility only when
they are still tested, but maintained documentation must label them compatibility
paths rather than the current design. Removed or rejected authentication schemes
must not appear as selectable configuration.

## Consistency Enforcement

Automated documentation contracts will scan maintained README, configuration,
specification, and plan files. They will fail if maintained documentation:

- contains the retired hardware name;
- presents `oauth_device` or Device OAuth as supported;
- presents Xiaomi ASR as the current voice-question path;
- says Bridge-side KWS supplies the native `小爱同学` wake;
- adds a second `我在`; or
- contradicts the active Paraformer/VAD configuration.

The final verification will run the focused documentation tests, the complete
test suite, `git diff --check`, and an explicit repository text scan.

## Migration and Deletion Rules

Before deleting an obsolete document, copy any still-current requirement or
operational instruction into the canonical or focused current document. Do not
copy benchmark results, machine-specific paths, IP addresses, service-manager
state, or temporary investigation notes into the maintained design.

The rewrite must not change runtime behavior. Credential files under `data/`
remain ignored and must never be opened, staged, or quoted during documentation
work.

## Acceptance Criteria

- Every maintained design and plan describes only the current architecture.
- The README, configuration comments, canonical design, focused designs, and
  implementation plans agree on wake ownership, VAD/ASR ownership, backend
  authentication, acknowledgement behavior, and active defaults.
- Obsolete design and plan files are removed after consolidation.
- Documentation contracts and the complete automated test suite pass.
- The documentation-only commit contains no runtime credentials or unrelated
  runtime changes.
