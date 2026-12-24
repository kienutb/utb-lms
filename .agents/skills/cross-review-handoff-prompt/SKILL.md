---
name: cross-review-handoff-prompt
description: >-
  Automatically generates a ready-to-paste fix prompt for the peer agent
  (Antigravity <-> Codex) immediately after completing a cross-agent or
  cross-model code review ("review chéo", "kiểm tra nhánh", "re-review",
  "báo cáo review", "tạo prompt sửa"). Use whenever a review finishes with
  findings to fix (BLOCKER/HIGH/MEDIUM/LOW) or concludes PASS and needs a
  concise merge-readiness handoff.
---

# Cross-Review Handoff Prompt

Produce a self-contained, 1-click copy-pasteable fix prompt for the peer agent
right after every cross-review report — **do not wait** for the user to ask.

## 1. Trigger Rule

- **When review finds any actionable issue (`BLOCKER` / `HIGH` / `MEDIUM` / `LOW`):**
  Always append a section titled `### Prompt copy giao <peer_agent> sửa` containing
  a **single** fenced ```` ```text ```` block at the end of the review response
  (after the findings table/details).
- **When review verdict is `PASS` (no blocking fixes left):**
  Do not invent a fix prompt. Append a concise 2–4 line **Merge-Readiness Handoff**
  stating the exact branch, commit SHA, verified checks, non-blocking notes for
  downstream tasks, and asking whether to merge into the base branch.

## 2. Resolve Context Dynamically

Derive every value from the repository, `AGENTS.md`, `git`, and the actual review
run — never hardcode stale paths or assume a single project:

- **Peer agent & reviewer:** Infer from the branch name (e.g.
  `feat/codex1/tXX-...` → peer `codex-m1`, reviewer `ag-m1`;
  `feat/ag1/tXX-...` → peer `ag-m1`, reviewer `codex-m1`), matching `AGENTS.md` /
  `docs/MULTI_AGENT_PLAN.md` if present.
- **Target worktree:** Confirm from `git worktree list` (never ask the peer to
  modify the reviewer's worktree).
- **Branch & SHAs:** Exact branch name, reviewed commit SHA, and base SHA/ref.
- **Owned Paths:** Pull from the task spec (e.g. `docs/CODEX_TASKS.md`) or the
  reviewed diff's allowed scope.
- **Toolchain & Shell:** Match the host OS/shell and project rules from
  `AGENTS.md` / user global rules (e.g., on Windows PowerShell 5.1: use `;`
  instead of `&&`/`||`, `npm.cmd` instead of `npm`, and the project's shared
  `uv`/venv env vars — never create `.venv` inside the repo).

## 3. Mandatory Structure of the Fix Prompt

Keep the prompt concise, unambiguous, and inside a single ```` ```text ```` block
in the user's language (Vietnamese if the project/review uses Vietnamese):

1. **Header (context & target):**
   - Target worktree path, branch name, current commit SHA, reviewer name, base
     SHA/ref, and spec/contract doc references.
2. **Scope whitelist & guardrails:**
   - Exact bullet list of allowed `Owned Paths`.
   - Explicit `KHÔNG sửa` list (shared entrypoints like `main.py`/`App.tsx`,
     schemas/models unless required, task boards like `docs/CODEX_TASKS.md`,
     untracked lockfiles like `backend/uv.lock`, peer worktrees, legacy/protected
     or real PII data files, secrets/`.env`).
   - Reminder to use mock data and mock SDKs/transports only in tests.
3. **Ordered findings (`B01` → `H01` → `M01` → `L01`):**
   - For each ID: severity (`BLOCKER` / `HIGH` / `MEDIUM` / `LOW`), whether
     required or optional, exact `file:line`, concise observed/reproduced issue
     (quote exact verified output where relevant), and concrete fix criteria.
4. **Regression tests (1-to-1 per ID):**
   - List each required test case clearly mapped to its finding ID (include edge
     cases, error codes, security checks, and negative assertions).
5. **Verification commands:**
   - Exact runnable commands tailored to the project's shell & virtual
     environment (targeted test, lint/typecheck on touched files, full suite).
6. **Commit, push & re-review handoff:**
   - Only commit & push after all checks pass.
   - Suggested commit message:
     `fix(<task>): resolve <IDs> from <reviewer> review`
   - Explicit rule: **KHÔNG tự merge vào `main`**.
   - Ask the peer to report back: new commit SHA, per-ID resolution summary,
     exact test/lint results, edge-case decisions, and any unrun cases so the
     reviewer can re-review read-only before merge.

## 4. Pre-Output Quality Gate

Before emitting the response, confirm:

- [ ] Every `file:line`, branch, SHA, command, and repro detail matches what was
      actually inspected and run in this session (no fabricated line numbers or
      guesses).
- [ ] Zero secrets, API keys, cookies, tokens, or real PII appear anywhere in
      the prompt.
- [ ] The entire peer prompt sits inside **one** clean ```` ```text ```` block
      with no nested triple backticks breaking copy-paste.
- [ ] Scope restrictions explicitly forbid modifying unrelated files, lockfiles,
      and self-merging into `main`.
- [ ] For `PASS` verdicts, no fake fix prompt is generated — only the concise
      merge-readiness handoff.
