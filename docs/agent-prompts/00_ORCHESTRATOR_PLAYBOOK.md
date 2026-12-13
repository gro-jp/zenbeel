# 00 — Multi-Agent Orchestrator & Parallel Git Worktree Playbook

Use this playbook to coordinate parallel coding agents (`claude`, `codex`, `gemini`, `agy`) across **Zenbeel** without merge conflicts or architectural drift.

---

## 1. Golden Parallelization Topology (Git Worktrees)

Milestone 1 (Workspace Spine + `zenbeel-core` + `zenbeel-telemetry` + `zenbeel-db` foundation + `xtask`) MUST be completed first on `main`. Once Milestone 1 merges, spin up isolated Git worktrees so parallel worker agents never step on the same files:

```bash
# After Milestone 1 is green on main:
git worktree add ../zenbeel-wt-storage-acl   -b feat/m2-storage-acl-search
git worktree add ../zenbeel-wt-workflow      -b feat/m3-workflow-notify
git worktree add ../zenbeel-wt-ai-accounting -b feat/m4-ai-ledger-connectors
git worktree add ../zenbeel-wt-web           -b feat/m5-harm-web-social-webmcp
git worktree add ../zenbeel-wt-ios           -b feat/m7-ios-swiftui
git worktree add ../zenbeel-wt-android       -b feat/m7-android-compose
```

### Crate & Directory Ownership Boundaries (Zero Conflict Rule)
- **Worker A (`wt-storage-acl`):** Owns `crates/zenbeel-storage`, `crates/zenbeel-acl`, `crates/zenbeel-search`.
- **Worker B (`wt-workflow`):** Owns `crates/zenbeel-workflow`, `crates/zenbeel-notify`.
- **Worker C (`wt-ai-accounting`):** Owns `crates/zenbeel-ai-router`, `crates/zenbeel-ledger`, `crates/zenbeel-connectors`.
- **Worker D (`wt-web`):** Owns `crates/zenbeel-web-ui`, `crates/zenbeel-syndication`, `crates/zenbeel-server` routes.
- **Worker E (`wt-cli-mcp`):** Owns `crates/zenbeel-cli`, `crates/zenbeel-mcp`, `crates/zenbeel-importers`.
- **Worker F (`wt-ios`):** Owns `apps/ios/**` exclusively (consumes `docs/openapi/zenbeel-v1.openapi.json` + `design/tokens.json`).
- **Worker G (`wt-android`):** Owns `apps/android/**` exclusively (consumes `docs/openapi/zenbeel-v1.openapi.json` + `design/tokens.json`).

> **Shared File Lock Rule:** Only the Orchestrator (or a dedicated integration turn) edits root `Cargo.toml` workspace members and sequentially numbered SQL migration filenames (`crates/zenbeel-db/migrations/000X_*.sql`) during Milestone 1 so parallel workers code against stable Rust traits in `zenbeel-core`.

---

## 2. How to Launch Each Agent Session

- **Claude Code (`claude`):** Reads `CLAUDE.md` and `AGENTS.md` automatically. Paste the relevant phase prompt from `01_PHASE_PROMPTS_BACKEND_AND_WEB.md`, `02_PHASE_PROMPTS_IOS_SWIFTUI.md`, or `03_PHASE_PROMPTS_ANDROID_KOTLIN.md`.
- **OpenAI Codex (`codex`):** Reads `AGENTS.md` automatically. Pass the phase prompt directly.
- **Gemini CLI / Antigravity (`gemini` / `agy`):** Pass `@AGENTS.md` alongside the phase prompt.
- **Adversarial Tribunal Gate:** Before merging any worktree branch into `main`, run a fresh agent session (ideally a *different* model family from the author) using `04_ADVERSARIAL_REVIEW_AND_QA_PROMPT.md`.
