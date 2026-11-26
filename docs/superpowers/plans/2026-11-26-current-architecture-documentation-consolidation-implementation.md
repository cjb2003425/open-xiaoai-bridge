# Current Architecture Documentation Consolidation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the repository's conflicting historical design material with one consistent documentation set for the current native-wake, Bridge VAD/Paraformer ASR, ChatGPT SIWC, and OpenAI-compatible architecture.

**Architecture:** Treat runtime code and active configuration as the implementation source of truth, and the approved consolidation spec as the product source of truth. Add executable documentation contracts first, then rewrite the operator guide and four maintained designs, rewrite the three still-relevant implementation plans, and delete every superseded plan, spec, benchmark, and progress ledger after migrating its current requirements.

**Tech Stack:** Markdown, Python 3.12 `unittest`/`pytest`, repository configuration contracts, Git.

**Spec:** `docs/superpowers/specs/2026-11-26-current-architecture-documentation-consolidation-design.md`

## Global Constraints

- The speaker owns native `小爱同学` KWS and the single firmware `我在` acknowledgement.
- The supported voice path uses Bridge PCM recording, Bridge VAD, and Paraformer ASR; Xiaomi ASR is not part of that path.
- Native wake routes directly to tool-free ChatGPT ordinary Q&A without another acknowledgement or ready sound.
- ChatGPT uses official SIWC and remains independent from the API-key OpenAI-compatible backend and TTS credentials.
- The OpenAI-compatible backend remains available for DeepSeek, Ollama, LM Studio, and similar services.
- Do not name or require a particular server CPU, machine model, operating system, IP address, or service-manager layout.
- Do not alter runtime behavior or stage ignored files under `data/`.
- Active defaults remain Paraformer, `sherpa-onnx-paraformer-zh-2024-03-09`, VAD 250/1200/0.1.

## Review Focus

- A reader must not infer that Bridge-side KWS detects the supported native wake; Task 1 pins the required wake-owner wording and Task 2 updates the operator flow.
- A reader must not select Xiaomi ASR for the current deployment; Task 1 forbids it in operator/current-architecture documents and Task 2 removes it from examples.
- A reader must not reuse ChatGPT credentials for TTS or compatible services; Task 1 requires explicit backend separation and Task 2 documents separate credentials.
- A reader must not add a second `我在`; Task 1 requires single-acknowledgement wording and Task 3 carries it into focused designs.
- Deleted experiments must not leave broken links or orphaned index entries; Task 4 runs link/name scans after deletion.

---

### Task 1: Define the Maintained Documentation Contract

**Files:**
- Create: `tests/test_documentation_contract.py`
- Test: `tests/test_documentation_contract.py`

**Interfaces:**
- Consumes: active `config.APP_CONFIG`, maintained document paths, and the approved consolidation spec.
- Produces: executable assertions defining the final document inventory and cross-document architecture invariants.

- [ ] **Step 1: Write failing inventory and content tests**

Create `DocumentationContractTest` with tests that assert:

- the final spec set is exactly the canonical design, three focused current designs, and the consolidation spec;
- the final plan set is exactly the three maintained implementation plans and this migration plan;
- README and canonical design contain native speaker KWS, one firmware-owned `我在`, Bridge VAD, Paraformer, SIWC, and API-key-compatible backend boundaries;
- README and canonical design do not contain the retired hardware name, `oauth_device`, or `xiaoai_asr`;
- `APP_CONFIG["asr"]` equals the Paraformer model/directory/INT8 contract and VAD equals 250/1200/0.1;
- ChatGPT and OpenAI-compatible configuration remain separate.

- [ ] **Step 2: Run the documentation tests and verify RED**

Run: `.venv/bin/python -m pytest -q tests/test_documentation_contract.py`

Expected: FAIL because the canonical/focused document inventory does not exist and obsolete documents remain.

- [ ] **Step 3: Commit the failing contract**

```bash
git add tests/test_documentation_contract.py
git commit -m "test: define current documentation contract"
```

### Task 2: Rewrite the Operator Guide and Canonical Architecture

**Files:**
- Rewrite: `README.md`
- Modify comments only: `config.py`
- Create: `docs/superpowers/specs/2026-11-26-current-voice-assistant-architecture-design.md`
- Test: `tests/test_documentation_contract.py`

**Interfaces:**
- Consumes: Task 1 contract; runtime entry points `main.py`, `scripts/start.sh`, `config.APP_CONFIG`, `core/wakeup_session.py`, `core/chatgpt_auth.py`, and `core/chatgpt.py`.
- Produces: the operator-facing guide and canonical wake-to-playback architecture referenced by all focused documents.

- [ ] **Step 1: Replace README with current deployment guidance**

Keep concise sections for architecture, installation, model files, configuration, native wake flow, ChatGPT browser login/SSH forwarding/smoke testing, OpenAI-compatible services, TTS separation, startup, troubleshooting, and security. Remove server-KWS and Xiaomi-ASR deployment alternatives, hardware-specific text, abandoned authentication paths, and stale diagrams.

- [ ] **Step 2: Align configuration comments without changing values or branches**

Describe `local_asr` as the supported mode in operator comments. Do not remove compatibility code or alter any `APP_CONFIG` runtime value.

- [ ] **Step 3: Write the canonical architecture specification**

Document the exact event and audio flow:

`speaker native KWS + firmware 我在 → native_kws handoff/suppression → continuous PCM → Bridge VAD → Paraformer → selected external backend → separate TTS → speaker`.

Define backend ownership, session lifecycle, failure behavior, security boundaries, current defaults, and live acceptance status.

- [ ] **Step 4: Run Task 1 content tests**

Run: `.venv/bin/python -m pytest -q tests/test_documentation_contract.py`

Expected: inventory tests still FAIL until Task 3/4; README, config, and canonical-content assertions PASS.

- [ ] **Step 5: Commit operator and canonical documents**

```bash
git add README.md config.py docs/superpowers/specs/2026-11-26-current-voice-assistant-architecture-design.md
git commit -m "docs: describe current voice assistant architecture"
```

### Task 3: Rewrite the Focused Designs and Maintained Plans

**Files:**
- Rewrite: `docs/superpowers/specs/2026-11-20-native-wake-recording-handoff-design.md`
- Rewrite: `docs/superpowers/specs/2026-11-22-paraformer-large-promotion-design.md`
- Rewrite: `docs/superpowers/specs/2026-11-25-chatgpt-siwc-backend-design.md`
- Rewrite: `docs/superpowers/plans/2026-11-20-native-wake-recording-handoff-implementation.md`
- Rewrite: `docs/superpowers/plans/2026-11-22-paraformer-large-promotion-implementation.md`
- Rewrite: `docs/superpowers/plans/2026-11-25-chatgpt-siwc-backend-implementation.md`
- Modify: `docs/superpowers/specs/2026-11-26-current-architecture-documentation-consolidation-design.md`
- Test: `tests/test_documentation_contract.py`

**Interfaces:**
- Consumes: Task 2 canonical architecture and the current runtime/tests for native handoff, VAD/ASR, SIWC, Responses streaming, and compatible OpenAI chat.
- Produces: three non-overlapping focused designs and their implementation/verification records, each linking to the canonical design.

- [ ] **Step 1: Rewrite native wake and recording handoff documents**

Cover firmware-owned acknowledgement, suppression of Xiaomi conversation, `native_kws` validation/deduplication, no initial recorder restart, no ready sound, VAD capture transition, session reset, and error handling. Remove fixed IPs, old ASR selections, and service-manager instructions.

- [ ] **Step 2: Rewrite VAD and Paraformer documents**

Cover Bridge ownership of VAD/ASR, exact defaults 250/1200/0.1, explicit Paraformer directory and INT8 preference, model validation, audio capture boundaries, and rollback by configuration only. Remove machine benchmarks and SenseVoice promotion alternatives.

- [ ] **Step 3: Rewrite ChatGPT/backend-boundary documents**

Cover official SIWC browser login, loopback/SSH callback, PKCE/OIDC, `urn:uuid:` host-ID persistence before login, token exchange resource, refresh rotation, model discovery, tool-free Responses streaming, wake-session-only history, real smoke-test evidence, API-key-compatible backend separation, and independent TTS credentials.

- [ ] **Step 4: Update the consolidation spec to describe the resulting inventory**

Replace future-tense migration language with the maintained-document set and ongoing consistency rules. Avoid references that require deleted files to understand the current architecture.

- [ ] **Step 5: Run focused documentation and backend tests**

Run: `.venv/bin/python -m pytest -q tests/test_documentation_contract.py tests/test_native_kws_takeover.py tests/test_vad_capture_transition.py tests/test_chatgpt_auth.py tests/test_chatgpt.py tests/test_openai.py`

Expected: backend tests PASS; document inventory tests still identify only files scheduled for deletion in Task 4.

- [ ] **Step 6: Commit focused current documents**

```bash
git add docs/superpowers/specs docs/superpowers/plans
git commit -m "docs: align focused designs with current implementation"
```

### Task 4: Delete Superseded Material and Verify the Repository

**Files:**
- Delete: `.superpowers/`
- Delete: every plan in `docs/superpowers/plans/` except the three maintained implementation plans and `2026-11-26-current-architecture-documentation-consolidation-implementation.md`
- Delete: every spec in `docs/superpowers/specs/` except the canonical design, three maintained focused designs, and `2026-11-26-current-architecture-documentation-consolidation-design.md`
- Modify: `tests/test_documentation_contract.py` only if exact final paths need correction; do not weaken content assertions.

**Interfaces:**
- Consumes: current requirements migrated by Tasks 2 and 3.
- Produces: the exact maintained document inventory enforced by Task 1.

- [ ] **Step 1: Delete superseded files with explicit Git paths**

Use `git rm` on the reviewed obsolete path list. Do not use a recursive filesystem deletion command and do not touch ignored `data/` files.

- [ ] **Step 2: Scan maintained documents for stale references**

Run repository searches for deleted filenames, the retired hardware name, fixed IP addresses, `oauth_device`, `xiaoai_asr`, duplicate acknowledgement instructions, SenseVoice-as-active wording, and server-KWS-as-current wording.

Expected: no stale current-architecture statement or broken reference remains. Migration plans may name removed concepts only as explicit deletion criteria.

- [ ] **Step 3: Run the documentation contract GREEN**

Run: `.venv/bin/python -m pytest -q tests/test_documentation_contract.py`

Expected: PASS.

- [ ] **Step 4: Run full verification**

Run: `.venv/bin/python -m pytest -q`

Expected: all tests PASS, with only the repository's intentional skips.

Run: `uv lock --check && git diff --check`

Expected: dependency lock and whitespace checks PASS.

- [ ] **Step 5: Confirm credential exclusion and final inventory**

Run: `git status --short --ignored data` and list the final plan/spec filenames.

Expected: `data/` remains ignored; only the approved current document set exists.

- [ ] **Step 6: Commit and push the consolidation**

```bash
git add -A
git commit -m "docs: consolidate current architecture documentation"
git push origin codex/native-wake-recording-handoff
```
