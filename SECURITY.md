# Security & Safety Policy

## 1. Abstain-First Competence Invariant
Local models in `A LittleBit Of Hermes` are **prohibited from executing unlearned tasks**. Every reflex evaluation enforces:
- Skill match + `mastered` verification status (`examples_trained >= min_examples_required` and `eval_pass_rate >= 0.80`)
- Explicit per-skill `allowed_tools` allowlist
- Destructive pattern blocking (`rm -rf`, `mkfs`, `dd if=`, `DROP TABLE`, `shutdown/reboot`) on read-only skills
- Calibrated logprob confidence floor and anti-degeneration checks

## 2. Secret & Privacy Hygiene
- All historical ingestion (`state.db`), passive cloud captures (`post_llm_call`), and feedback queues scrub API keys (`sk-`, `ghp_`, `hf_`, `AIza`, `Bearer`, `password/token/secret=`) before writing to disk.
- Internal model reasoning/thinking columns are never exported into training sets.
- `.gitignore` excludes all local datasets, logs, caches, and model weights so private operational data is never committed.

## 3. Artifact Integrity (REA)
Downloaded GGUFs and compiled Linux/Android binaries are verified via Reverse Engineer Anything (`rea-agents`) producing SHA-256 Evidence IDs.

## Reporting Vulnerabilities
Please report security issues privately to the repository maintainers before public disclosure.
