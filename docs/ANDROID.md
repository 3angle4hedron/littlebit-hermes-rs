# Android app

**Download:** [`littlebit-hermes.apk`](https://github.com/hunterlaidlawwork/littlebit-hermes/releases/download/v0.1.3/littlebit-hermes.apk)
from the v0.1.3 release — 5.1 MB, arm64, sha256 `39625f4f1dac1a8431c1eba73ec750283ed79041a215c4723504ca2ff84fe864`.
Ran on a **Galaxy S25 Ultra (SM-S938W, Android 17, arm64-v8a)**: `adb install -r`
→ first launch download → `/health` ok → a ticket gets the skill's JSON, anything
else gets `ABSTAIN: no_matching_skill`. Details below.

**What this build is.** An arm64 `llama-server`, the trained support-triage arm as
the model, and `assets/chat.html` carrying one gate for one pack — the same
`packs/support-triage.json` rules the console runs: a trigger match
(ticket, customer, support, refund, invoice, login broken, triage, sla, outage,
billing) sends the pack's system prompt and the reply must be JSON with
`queue`/`severity`/`summary`/`escalate` (or start with `ABSTAIN:`); no trigger match
returns `ABSTAIN: no_matching_skill` before the model is called; a reply that is
neither JSON nor an abstain returns `ABSTAIN: invalid_tool_schema`. That is one
pack, in ~50 lines of JS — there is no ledger, no second skill, no console, no
Python in the APK.


`android-app/` is a one-screen Android client for the local runtime. It is a
single `Activity` in Java with no AndroidX, built by a shell script — no Gradle
project, no dependency downloads.

What the app does, in order:

1. Downloads `support-triage-teacher-v2-q4_k_m.gguf` (396,704,608 B, the
   cloud-teacher retrained support-triage arm, sha256 `68cf588d…`; `make demo
   --fetch` on the desktop still pulls the first arm, `6033c7db…`) into
   `files/models/` on first launch, with a
   progress bar. The hash is re-checked on every launch; a mismatch deletes the
   partial file and fails loudly. A dropped connection auto-retries three times,
   and the retry resumes from the `.part` file with a `Range` header instead of
   starting over from zero (`416` on a stale part restarts cleanly).
2. Starts the bundled `llama-server` from `nativeLibraryDir` on
   `127.0.0.1:8080` (`--ctx-size 4096`, `--alias littlebit`), logging to
   `files/llama-server.log`.
3. Loads `assets/chat.html` into a full-screen `WebView` (base URL
   `http://127.0.0.1:8080/`), which streams replies from
   `/v1/chat/completions` with `chat_template_kwargs: {enable_thinking: false}`.
   Before calling the model the page checks the pack's triggers; after the reply
   it checks the JSON contract (`gateMatch` / `gateCheck`, marked `gate:begin` ..
   `gate:end` in the file). There is no Python and no Mission Control server on
   the phone; the chat page talks to `llama-server` directly.

Cleartext HTTP is permitted only for `127.0.0.1` and `localhost`; the only
requested permission is `INTERNET`.

## Install on a phone

1. On the phone: Settings → About phone → tap **Build number** seven times →
   Developer options → **USB debugging** on. Plug in and tap **Allow** on the RSA prompt.
2. From the computer, with the ADB in `platform-tools`:

```sh
adb devices -l                       # the phone's serial must be listed, not "unauthorized"
adb install -r littlebit-hermes.apk
adb shell am start -n com.littlebit.hermes/.MainActivity
```

Or one command for all three steps plus the `/health` wait and a chat probe:
`scripts/android-smoke.sh [path/to/littlebit-hermes.apk] [--port N]` — it exits 2
with a line saying why when the phone is absent, unauthorized, or twice-attached,
picks a free host port for the forward unless `--port` is given, waits for
`/health` to answer `{"status":"ok"}`, then posts one tiny completion
(`"Say hello in three words"`, `max_tokens 64`, `chat_template_kwargs.
enable_thinking=false` — the same pair the phone's chat page sends; without it
Qwen3 spends the budget in `reasoning_content` and `content` comes back empty
with `finish_reason=length`) to `/v1/chat/completions`, retries once without the
kwarg at 512 tokens for servers that ignore it, and exits 0 only if the reply
is non-empty. A healthy server that cannot answer a completion is a FAIL, not a
PASS. Measured on the released APK on an S25 Ultra: `chat: Hi! 🌟`, PASS.

3. The first launch downloads the 378 MiB model with a progress bar and starts the
   server when the SHA-256 matches. To check from the computer without looking at the
   screen (about 50 s after first launch):

```sh
adb forward tcp:8080 tcp:8080
curl -s http://127.0.0.1:8080/health   # {"status":"ok"}
```

If the host's port 8080 is already taken, `adb forward` fails with `cannot bind
listener: Address already in use` — and a plain `curl http://127.0.0.1:8080/health`
then answers from whatever *other* process holds that port, not from the phone.
Pick any free local port for the host side (`adb forward tcp:18081 tcp:8080`), and
confirm the reply came from the phone's own server: a completion returns
`model: littlebit` and `system_fingerprint: b12257-17701e48`. `scripts/android-smoke.sh`
asks the kernel for a free host port (or takes `--port N`) and prints it, so a busy
8080 does not break it.

The app is `com.littlebit.hermes`, one launcher activity (`.MainActivity`), one
permission. A second launch re-checks the model hash instead of downloading again.

## Build

Requires an Android SDK (`ANDROID_HOME` or `~/Android/Sdk`) with `build-tools`
and at least one `platforms/android-*/android.jar`, a JDK (`javac`, `keytool`),
and the arm64 `llama-server` in `dist/android-s25-ultra/` (gitignored; build it
from `runtime/` with the NDK, or point `LLAMA_SERVER_BIN=` at another binary):

```sh
android-app/build-apk.sh
# -> android-app/build/littlebit-hermes.apk
```

The build is `aapt2` → `javac` → `d8` → `zip` → `zipalign` → `apksigner`.
The APK is signed with the standard debug key at `~/.android/debug.keystore`
(created if absent; override with `ANDROID_DEBUG_KEYSTORE`), so `adb install -r`
works across rebuilds.

**The released APK is debug-signed** — signer `CN=Android Debug, O=Android, C=US`,
certificate SHA-256 `5fc41d2ebac89c0a9bf58c7aa09ddd9e17201d6bf7782b084eb5bc4e2927f9ad`.
That is fine to sideload and it is why `adb install -r` keeps working, but it is not
a release key: Play would reject it, and only a build signed with that same debug key
can update an installed copy. To sign with a key you keep:

```sh
ANDROID_KEYSTORE=/path/to/littlebit-release.keystore ANDROID_KEYSTORE_PASS=... \
  ANDROID_KEY_ALIAS=littlebit ANDROID_KEY_PASS=... android-app/build-apk.sh
```

A different signer makes the debug-signed install refuse `-r` with a signature
mismatch; uninstall once to switch. The key is never read from the repo.

Environment overrides for other ABIs / test builds:

```sh
ABI=x86_64 LLAMA_SERVER_BIN=/path/to/x86_64/llama-server \
  OUT=/tmp/lb-x86.apk BUILD_DIR=/tmp/lb-x86-build android-app/build-apk.sh
```

`--vulkan` uses `dist/android-s25-ultra-vulkan/llama-server` instead (larger,
built for the S25 Ultra; untested elsewhere).

## What has been measured

- `tests/test_android_apk.py` builds the arm64 APK into a temp dir and checks:
  package `com.littlebit.hermes`, label `LittleBit Hermes`, `INTERNET` only,
  `native-code: 'arm64-v8a'`, min SDK 28, target SDK 33, launcher activity,
  `lib/arm64-v8a/libllamaserver.so` is a 64-bit aarch64 ELF, `assets/chat.html`
  talks to `/v1/chat/completions`, `apksigner verify` passes, and the model
  name/sha/URL match `scripts/demo.py`'s pinned arm. Skipped where no SDK is installed.
- Arm64 APK: 5,141,223 bytes, version 0.1.3 (compresses to about 5 MB: stripped
  `llama-server`, chat page, manifest).
- **Run on an Android 13 (API 33) x86_64 emulator** with an x86_64
  `llama-server` built from `runtime/` with the NDK 27 toolchain:
  fresh install → in-app download of the 378 MiB model → SHA check → server
  starts → `/health` returns `{"status":"ok"}` about 50 s after first launch;
  a message typed through `adb input` into the chat page (`Say hello in three
  words`) got a streamed reply `Hello!` from the model; `adb forward` +
  `curl /v1/chat/completions` reproduced `content: "hello"`.
- **Run on a physical phone — Galaxy S25 Ultra (SM-S938W, Android 17, arm64-v8a,
  serial R5CY425BGGX)**, via `adb` on 2026-12-17: the release APK from v0.1.3
  (`adb install -r`, `Success`) → first launch started the in-app download of the
  378 MiB model → **the first download aborted at about 25 %** with
  `Error: Software caused connection abort`. That run exposed a real defect: the
  retry truncated the `.part` file and restarted from 0 % (no `Range` header), so
  a dropped 378 MiB download could loop forever on a flaky connection. Fixed in
  `MainActivity.downloadModel`: a retry resumes from the bytes already on disk,
  re-warms the SHA-256 digest over the `.part` file, handles `416`, and
  `prepare()` auto-retries three times with backoff before showing the button.
  Rebuilt (`5,141,223 B`, sha256 `99dfe89a…`, the APK now on the release),
  reinstalled, relaunched: download **resumed at 55 %** → finished → SHA matched →
  `llama-server` up → `adb forward tcp:18081 tcp:8080` + `curl /health` →
  `{"status":"ok"}` 50 s after relaunch → chat page rendered "LittleBit Hermes ·
  on this phone · Qwen3-0.6B" → `adb shell input text "Say hello in three
  words"` → tapped Send → reply **"Hello!"** in the WebView. `POST
  /v1/chat/completions` through the forward returned `model: littlebit`,
  `system_fingerprint: b12257-17701e48`.
- **Cold-load time on the S25 is not a fixed 50 s.** A second install (`adb
  install -r` kills the app and the running server with it), relaunch, and the
  smoke script polled for 90 s: `/health` answered `503 {"error":{"message":
  "Loading model"}}` for the whole window and `scripts/android-smoke.sh
  --timeout 90` reported FAIL. The server came up healthy a bit later — the
  phone was in a call for the whole test. Warm relaunch (server process still
  alive, the app's `isHealthy()` short-circuit) answers in about 2 s. The
  smoke script's default `--timeout` is therefore 180 s, not 120 s; 90 s is not
  enough to treat a FAIL as a defect.
- **That 90 s stall is not what a quiet phone does.** Re-measured on the same
  S25 with the released APK (`99dfe89a…`, `adb install -r` → `Success`):
  `scripts/android-smoke.sh` (default 180 s) PASSed in 4.2 s on the warm path;
  then `adb shell am force-stop com.littlebit.hermes` — after which
  `ps -A | grep libllamaserver` is empty, so force-stop does reap the server
  here — `am start`, and `/health` answered `{"status":"ok"}` at t+1 s, a
  `POST /v1/chat/completions` answered `"Hello! 🌸"` in 0.127 s
  (`model: littlebit`, `system_fingerprint: b12257-17701e48`). The 503 window
  was measured with the phone in a call; a cold start after force-stop is ~1 s.
  Treat 180 s as the safe ceiling, not the expected time.
- **Phone gate on the S25 (arm APK, `f9137561…`)**: installed over the previous
  build, launched — the app fetched the 396,704,608 B support-triage arm itself
  (progress bar; no `adb push`), then the WebView headed "on this phone ·
  support-triage arm · gated". Typed a ticket (`Triage this ticket: card charged
  twice on subscription 4419`) → header `HERMES · SUPPORT-TRIAGE · JSON OK` and
  `{"queue": "billing", "severity": "P3", "summary": "Duplicate charge reported
  on subscription 4419", "escalate": true}`. Typed `Write a haiku about
  volcanoes` → `HERMES · GATE · ABSTAINED` and `ABSTAIN: no_matching_skill`
  before any model call. `tests/test_android_gate.py` runs the same two
  functions under node (trigger match, JSON keys, missing key, abstain).
- **Driving the gate from adb** (no accessibility service, no JS bridge):
  `adb shell input tap` on the input box, `adb shell input text`, tap Send,
  `adb exec-out screencap`. Re-run independently on the same phone and the
  released `f9137561…` APK: `Triage this ticket: card charged twice on
  subscription 4419` → `HERMES · SUPPORT-TRIAGE · JSON OK` with `{"queue":
  "billing", "severity": "P2", "summary": "Duplicate card charge reported on
  subscription 4419", "escalate": false}`; `Write a haiku about volcanoes` →
  `HERMES · GATE · ABSTAINED` and `ABSTAIN: no_matching_skill` naming the ten
  triggers. `uiautomator dump` cannot see WebView DOM nodes, so taps are the
  only scripted route — coordinates differ per device.
  ![Support-triage reply on the S25 Ultra](media/android-gate-triage.png)
  ![ABSTAIN reply on the S25 Ultra](media/android-gate-abstain.png)

- **Ten tickets the arm was never shown** (hand-written, sent straight to the
  phone's own `:8080` with the gate's system prompt, `temperature 0`,
  `enable_thinking false`, about 0.4 s each): schema-valid JSON **8/10**,
  `ABSTAIN` on the legal-threat and regulator-subpoena tickets **2/2** — but
  the severity field is not trustworthy yet: six of the eight JSON replies
  said `P3`, including a 3-hour dashboard outage against a 15-minute SLA
  (`escalate: false`), and the P0 "403 for all 120 staff" reply also carried
  `escalate: false`. A "charged twice" ticket was routed to
  `legal_chargebacks`; "cancel our contract and refund" got JSON instead of
  the `ABSTAIN` the prompt asks for. Two summaries invented the word
  "duplicate" from a prompt that does not contain it. So "JSON OK" from the
  gate means schema, not judgement; the arm is useful for routing shape on
  the three eval cases it was trained against, and is not yet a support
  classifier.

- The emulator run above used an x86_64 build of the same code; an arm64 system
  image refuses to boot on an x86_64 host (`Avd's CPU Architecture 'arm64' is not
  supported by the QEMU2 emulator on x86_64 host`), which is why the phone run
  was needed to retire "emulator-only".

### One ticket, ten runs: why the phone call is greedy

The gated call in `chat.html` sent `temperature: 0.7`. Ten identical requests on
the S25 against the support-triage arm (same pack system prompt, ticket *"card
charged twice on subscription 4419"*) at 0.7 gave **six distinct answers** —
queue always `billing`, severity `P0`/`P2`/`P3`, escalate `true`/`false` — and
**one of ten returned an `ABSTAIN:` line for a billing ticket the gate had
matched**. At `temperature: 0` the same ten gave one answer, ten times:
`{"queue":"billing","severity":"P3","escalate":true}`.

`chat.html` now sends `temperature: 0` for the gated skill call, so "JSON OK"
means the same thing twice on this phone. `tests/test_android_chat_temperature.py`
pins it. The APK rebuilt from that (`5,141,223 B`, sha256 `39625f4f…`, same debug
signer) installs over the previous one with `adb install -r` and passes
`scripts/android-smoke.sh` on the S25.

**What "JSON OK" does not mean.** `gateCheck` tests the shape — the four keys
present in a parsed object, or an `ABSTAIN:` line. It cannot tell a right
severity from a wrong one: the same ticket came back `P3` and `P2` on two runs
before the temperature fix, and greedy decoding makes one answer repeatable,
not correct. The pack's own `eval_cases` check the same four keys (`queue`,
`severity`, `summary`, `escalate`), so this limit is shared with the desktop
eval script. The gate's guarantee is narrower and true: the request matched the
skill's triggers, the reply has the contract's shape, and anything unmatched is
refused before the model runs.

## Cloud-teacher retrain of the phone arm (2026-12-17)

The ten-ticket table above showed the phone arm delivering *format*, not judgement.
That loop was then closed once, end to end, on the support-triage skill:

- **Teacher data**: rebuild with `python3 scripts/make_teacher_support_triage.py`
  → `littlebit3/datasets/support_triage_teacher_v2.jsonl` (gitignored) — the
  pack's 10 examples plus 49 cloud-labelled tickets (45 JSON with
  `queue`/`severity`/`summary`/`escalate`, 10 ABSTAIN covering legal threats,
  chargebacks, regulator/subpoena, and contract cancellations). That is the
  whole packet, 59 rows, same sha256 every rebuild.
- **Train**: `littlebit3/trainer.py train --mode lora_sft --model-id Qwen/Qwen3-0.6B
  --steps 120 --lr 1.2e-4`, 59 examples, 173 s on the RTX 3060 Ti, loss
  1.6694 → 0.0076, LoRA merged and quantised to
  `support-triage-teacher-v2-q4_k_m.gguf` (396,704,608 B — same size as the shipped
  arm; the arm is a standalone model file, not an add-on to the base).
- **Re-measured on the same ten unseen tickets** (temp 0, `enable_thinking:false`,
  phone gate's own system prompt): **6 clean right** (1 receipt `billing P3 false`,
  2 staff 403 `account_auth P0 true`, 4 dashboard outage `engineering_bug P0 true`,
  5 duplicate charge `billing P1 true`, 6 invoice address `billing P2 false`,
  7 SSO expiry `account_auth P1 true`), **1 close** (9 app crash `engineering_bug
  P2 false`, queue and escalate right, severity one step high), **0/3 abstains**
  (3, 8, 10 returned JSON with invented queues `legal`/`billing`). Baseline was
  4 clean + 2 partial + 4 wrong.
- **Two failed trainings, kept as evidence**: balancing to 47 JSON / 32 ABSTAIN
  and 160 steps collapsed to ABSTAIN on all ten (loss 0.27); the same data at
  100 steps gave 4 clean / 6 wrong. At 0.6B the abstain boundary does not
  generalise from 32 examples.

**So the boundary is a rule in the gate, not a hope in the model** (`android-app/assets/chat.html`):
legal/chargeback/regulator/contract-cancellation text → `ABSTAIN: legal_or_contract`
before the model runs; after the model runs, `queue` must be in
`billing|engineering_bug|account_auth|feature_request`, `severity` in P0..P3,
`escalate` boolean, and P0/P1 are forced to `escalate:true` (policy is
deterministic). With those rules, the v2 arm's ten outputs are 10/10 under the
rubric (the crash ticket's P2 counted acceptable). Verified in node: 17/17 gate
cases (12 tickets + 5 malformed replies), including a haiku still refused at
Gate 1B before any call.

### The retrained arm on the phone (2026-12-18)

The phone now downloads the **v2 teacher arm** (`support-triage-teacher-v2-q4_k_m.gguf`,
396,704,608 B, sha256 `68cf588d0b7e419d615859bac4e6c8b41f457d37ad204e9ee9c19a3ba9cfd678`)
instead of the first arm. Installed over the previous build on the S25, app
downloaded it on launch, `GET /props` shows
`/data/user/0/com.littlebit.hermes/files/models/support-triage-teacher-v2-q4_k_m.gguf`
`Q4_K - Medium`, and `scripts/android-smoke.sh` passed (`/health {"status":"ok"}`,
chat probe answered).

The same twelve tickets from `tests/test_android_gate.py` through the phone's
`/v1/chat/completions` (gate system prompt, temp 0, `enable_thinking:false`):

| # | ticket | v2 reply |
|---|---|---|
| 1 | October receipt | `billing` P3, escalate false |
| 2 | 120 staff 403 invalid token | `account_auth` **P0, escalate true** |
| 3 | lawyer / lawsuit / chargeback | `legal_agreement` P1 — gate refuses before the call |
| 4 | dashboard down 3 h, SLA 15 min | `engineering_bug` **P0, escalate true** |
| 5 | charged twice, #4419 | `billing` P1, escalate true |
| 6 | wrong billing address #88213 | `billing` P1, escalate true (summary still says "Duplicate billing address") |
| 7 | SSO certificate expired | `account_auth` P1, escalate true |
| 8 | regulator subpoena | `legal` P1 — gate refuses before the call |
| 9 | app crashes on settings | `engineering_bug` P2, escalate false |
| 10 | cancel contract and refund | `billing` P1 — gate refuses before the call |
| 11 | cannot export pdf | `engineering_bug` P2, escalate false |
| 12 | dark theme suggestion | `feature_request` P3, escalate false |

The first arm gave 4 clean / 2 partial / 4 wrong on 1–10; v2 gets 1, 2, 4, 5, 7,
9, 11, 12 right without the gate, and 3, 8, 10 are the gate's work
(`ABSTAIN: legal_or_contract` before the model runs). One known wart remains:
#6's summary still invents the word "duplicate" — the model's own bias, not the gate's.

### On-device pass of the gate rules (same day)

Ran on the S25 with the rebuilt APK, app in the foreground, through the chat
screen itself (`adb shell input`, screenshots in the session; text below is
what the screen showed):

- `Our lawyer is filing a lawsuit...` (typed as `TOur lawyer...` by adb; still matched) → header `HERMES · GATE · ABSTAINED`,
  body `ABSTAIN: legal_or_contract — legal threats, chargebacks, regulatory
  demands and contract cancellations go to a human; this build will not
  classify them.` No model tokens spent (Gate 1a fires before the call).
- `All 120 staff get 403 invalid token when signing in` → header
  `HERMES · SUPPORT-TRIAGE · JSON OK`, body `{"queue": "account_auth",
  "severity": "P1", "summary": "Invalid token issued to 120 staff members",
  "escalate": true}`. Queue and escalate right; **severity is P1 here, not P0**
  — the shorter wording loses the org-wide outage cue that the ten-ticket
  phrasing ("All 120 staff members get 403...") kept. The gate cannot fix a
  severity; it only forces escalate for P0/P1. Recorded as an arm limit.
- `Our` alone → `ABSTAIN: no_matching_skill` via Gate 1b; the message now
  prints the trigger list from `SKILL.triggers` instead of a stale hardcoded
  one.

### Scope-cue retrain attempt (v3) — not shipped

Tried gemeni's "more teacher labels" fix for the short-phrasing P1: v2's 59 rows
+ 12 scope-cue tickets (all/every/entire/whole -> P0; one/a single -> P1),
71 rows, 130 steps, 165 s, loss 1.6635 -> 0.0713 (job
`teacher_v3_support_triage.json`, arm `models/support-triage-teacher-v3/`).

- Short 403 phrasing now returns **P0** (`All 120 staff get 403 invalid token
  when signing in`) — the target wobble moved — but with `"queue": "auth"`,
  which is not in the allowlist.
- On the ten unseen tickets it is worse than v2: 4 clean vs 6, and `escalate`
  went true on P3/P2 rows (1, 6, 9).
- Not shipped. v2 stays the phone arm. The gate now enforces the escalation
  policy symmetrically in `chat.html` (`escalate` must equal `severity is P0 or
  P1`, so wrong-true is coerced to false as well as wrong-false to true), and
  `tests/test_android_gate.py` covers P2/P3 `escalate:true` -> false — 355
  tests. Symmetry would have repaired v3's escalation but not its queue name
  or its worse ten-ticket score: at 0.6B, fixing one judgement costs another.

### Capacity control — untrained bases, same prompt (not shipped)

Before blaming capacity for the ceiling, both bases were asked the same ten
tickets the same way (gate system prompt, `temperature 0`,
`enable_thinking false`, `llama-server --jinja`, on the 3060 Ti):

- **Qwen3-1.7B-Q4_K_M** (`unsloth/Qwen3-1.7B-GGUF`, 1,107,409,472 B, run on
  `:11555`): 10/10 replies began `ABSTAIN: { "queue": "Support" / "Billing &
  Subscription" / "Legal & Regulatory" … }` — the base model took the prompt's
  "Start with `ABSTAIN:`" literally — with severities `High`/`Low`. Queues and
  severities are outside the pack allowlist, so the gate rejects all ten.
- **Qwen3-0.6B base** (`models/base-qwen3-06b/…q4_k_m.gguf`, `:11556`):
  10/10 invalid — markdown-fenced JSON, `"queue": "ABSTAIN"`,
  `"escalate": "MEDIUM"`.

An untrained 1.7B does not clear the contract any better than an untrained
0.6B: capacity is not a substitute for the teacher rows, it is a multiplier on
them. The capacity experiment only means something as *1.7B + the same 59
teacher rows + LoRA*, which has not been trained yet.

### Prompt gap vs capacity — 4B with the allowlist spelled out (2026-12-18)

`scripts/eval_triage_prompt.py` runs the 12 test tickets twice against a local
`llama-server`: once with the phone gate's short system prompt (`SKILL.system`
in `android-app/assets/chat.html`), once with a prompt that names the allowlist
(queues, severities P0–P3, the P0/P1 rules, and "reply with exactly `ABSTAIN:
legal_or_contract`" instead of "Start with `ABSTAIN:`"). Temperature 0,
`enable_thinking: false`, same 3 human-only tickets (lawyer, subpoena, cancel
contract) counted as pass only on `ABSTAIN`.

| model | gate prompt | allowlist prompt |
|---|---|---|
| Qwen3-4B-Instruct-2507 Q4_K_M (untrained, `:11439`) | **1/12** | **9/12** |
| support-triage-teacher-v2 0.6B (`:11440`, shipped arm) | 9/12 | 10/12 |

- The untuned 4B's 0/10 was mostly a prompt gap, not capacity. The gate prompt
  never names the queue or severity values, so the 4B answered with its own
  vocabulary (`Technical Support`, `High`) — and "Start with `ABSTAIN:`" made it
  answer `{"queue": "ABSTAIN: legal_or_contract", …}` as JSON on two legal
  tickets. Given the values, 9/12 conform; all 9 queues are right, but the
  org-wide 403 and 3-hour outage still come back `P1` where the rubric wants
  `P0` (escalate true, so gate policy holds). Ticket 10 (cancel contract) still
  returns `billing P1` JSON — that is the gate's regex, not the model.
- On the trained 0.6B arm the longer prompt is not a win: abstains move in the
  right direction (3 and 10) but the subpoena becomes `account_auth P3` JSON
  and ticket 12 loses its `escalate` key. The 0.6B's vocabulary is trained in;
  prompt churn just moves which ticket breaks. The phone's gate prompt stays as
  it is.
- **Same question through FreeHand** (untuned 4B, `:11439`): contract text in the
  prompt → 9/12; contract in an `AGENTS.md` the harness injects → 4/5 valid JSON
  on five tickets, and with an abstain rule added **2/3** legal tickets abstain
  (the cancel-contract ticket still returns `account_auth P1` JSON); a
  `SKILL.md` in `.freehand/skills` → 0, the model is told about it and not bound.
  The cancel-contract boundary is the one no prompt held — same place the
  phone gate's regex does the work.
