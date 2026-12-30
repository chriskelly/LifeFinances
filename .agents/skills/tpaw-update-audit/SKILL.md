---
name: tpaw-update-audit
description: Audit TPAW changes since the last recorded audit and assess which should be ported to LifeFinances. Use when the user asks what changed in TPAW, whether TPAW updates affect LifeFinances, or to run a TPAW update audit.
---

# TPAW update audit

Audit changes in the TPAW reference repository since the last recorded audit and produce an evidence-backed porting assessment. This skill assesses and recommends only: do not port changes, edit simulation code or goldens, or modify TPAW source files.

## Inputs

- **TPAW clone** — resolve the path in this order:
  1. `--repo <path>` argument
  2. `TPAW_REPO` environment variable
  3. `../tpaw` next to the LifeFinances repo root

  Ask the user for the path if none exists. Its `origin` must point at `github.com/bengmathew/tpaw` (SSH or HTTPS). Never put an absolute machine path in repo files.
- **Audit state** — `.agents/skills/tpaw-update-audit/state.json`:

  ```json
  {
    "last_audited_commit": "<full 40-char TPAW commit SHA>",
    "last_audited_at": "YYYY-MM-DD"
  }
  ```

- **Optional override** — `--since <commit|date>` audits from a different start point instead of the recorded marker.

## Procedure

### 1. Locate and update the TPAW clone

Set `TPAW` to the clone path. Verify `git -C "$TPAW" remote get-url origin` contains `bengmathew/tpaw`; if not, stop and ask.

Pull the latest TPAW main before resolving the range; this is allowed and encouraged.

- If the clone is clean and on `main`, run `git -C "$TPAW" pull --ff-only origin main`.
- Otherwise run `git -C "$TPAW" fetch origin main` and audit `origin/main` without touching the working tree (fall back to `HEAD` if there is no `origin/main`).

Never force, reset, checkout, or edit TPAW files. If the network fetch fails (offline), continue with the local ref and warn that the result may be stale, naming the local tip SHA.

### 2. Resolve the audit range

Read `state.json`.

- Missing state file: stop and ask the user for a starting commit or date (`--since`), or offer to record the current target as a baseline with no assessment. Never silently audit the entire history.
- Resolve the start: `--since` if given (commit via `git -C "$TPAW" rev-parse --verify <since>^{commit}`, or date via `git -C "$TPAW" rev-list -1 --before=<date> <target>`); otherwise `last_audited_commit`.
- Confirm the start exists (`git -C "$TPAW" cat-file -e <sha>^{commit}`) and is an ancestor of the target (`git -C "$TPAW" merge-base --is-ancestor <from> <target>`). If not (rewritten history, shallow clone, reversed range), stop and report; ask for a baseline.
- List commits: `git -C "$TPAW" log --reverse --format='%H %ad %s' --date=short <from>..<target>`.
- Empty range: report `No TPAW changes since <from> (<short sha>)` and stop. Do not advance the state.

### 3. Triage commits

Relevant TPAW areas for LifeFinances's simulation port:

- `packages/simulator-rust/src/lib/simulate/` — plan parameter processing, risk, returns planning, historical returns, market data for presets, spending adjustments.
- `packages/simulator-rust/src/lib/historical_monthly_returns/` — data versions (CAPE regressions, empirical stats, raw series) and processing.
- `packages/simulator-rust/src/lib/market_data/` — market data sources and fixes.
- `packages/simulator-rust/src/lib/utils/` and `constants.rs` — return/annualization math, rounding, linear functions.
- `packages/simulator-cuda/src/` — withdrawal engine math (`simulate/run/*`, `mertons_formula`, `cuda_process_historical_returns`, `get_annualized_stats`, `utils/*`, `public_headers/*`).
- `packages/common/src/Params/PlanParams/` and `NonPlanParams/` — input normalization and semantics (ages, glide path, amount/timing, plan-params versions).
- `packages/common/src/WorkingModel/` — only when it changes simulation inputs or working-plan semantics.

Treat as noise unless they change simulation or market-data semantics: dependency/lockfile updates, lint/format config, build/cloudbuild/Dockerfile, CI, Sentry/telemetry, server/GraphQL/Prisma, web UI, printserver, generated files. Summarize noise as counts, not rows.

For large ranges, inspect commit messages and changed files first; then read relevant diffs with `git -C "$TPAW" show --stat <sha>` and `git -C "$TPAW" diff <from>..<target> -- <path>`. Group commits that make up one behavior change.

### 4. Evaluate against LifeFinances

Compare each relevant change with the current LifeFinances implementation and docs:

- `packages/simulation/README.md` — mechanism walkthrough and product scope/simplifications.
- `packages/simulation/docs/parity.md` — implemented TPAW behavior, input/sign mapping, parity caveat.
- `packages/simulation/docs/numerical-validation.md` — pinned goldens and validation approach.
- `packages/simulation/simulation/` and `packages/simulation/tests/` — current source, tests, and TPAW-pinned contract values.
- Related GitHub issues read-only if useful (`gh issue list --search ...`); never write to GitHub issues here.

Classify each relevant change as exactly one of:

- `port` — TPAW changed behavior within LifeFinances's product scope and LifeFinances does not have it.
- `already ported` — LifeFinances already implements equivalent behavior; cite the code, test, or doc.
- `not applicable` — outside LifeFinances scope (e.g. CUDA/Rust infrastructure, web/server, or features documented as out of scope such as spending ceiling/floor or tax-bucket sequencing).
- `needs decision` — affects LifeFinances but the scope or tradeoff needs the user's choice (for example a conflict with a documented simplification, or a change to assumptions/goldens).

Every row needs evidence: TPAW commit SHA plus file/line or diff hunk, and LifeFinances file:line or doc section. Mark partial ports explicitly. If a TPAW change conflicts with a documented LifeFinances simplification, classify `needs decision`, not `port`. Do not invent behavior.

### 5. Report

Output a concise markdown assessment in chat:

```
Audit range: <from-short>..<target-short> (<N> commits, <M> relevant, <K> noise filtered)
TPAW: <path> (<target-ref> @ <sha>)
State: <previous-sha> -> <target-sha> [advanced | not advanced: reason]

| Commit(s) | TPAW change | LifeFinances status | Classification | Evidence | Suggested follow-up |
| --- | --- | --- | --- | --- | --- |

Summary: <counts by classification>
Suggested follow-ups: <for each port/needs decision, a concise issue title and scope; or "none">
```

Keep rows to relevant changes; do not paste large diffs.

### 6. Advance state and hand off

When the audit is complete and the target is the resolved tip (`origin/main`/`HEAD`), update `state.json` with the full target SHA and today's ISO date. Do not advance it for an empty range, when the target is not the resolved tip, or when the user declines.

- Commit the state update (and any audit artifact the user requested) on the current branch.
- If the assessment has recommended changes (`port` or `needs decision`), wait for the user's input before pushing.
- If there are no recommended changes (`already ported`/`not applicable` only, or no changes), you may push the branch and open or update a PR:
  - Update the PR description (or the new PR body) to match the final head. Record the state advance `<previous-sha>` -> `<target-sha>` (and date) and summarize the audit outcome: commit count, relevant/noise split, classification counts, and suggested follow-ups. If updating an existing PR, refresh this section rather than leaving an old baseline in the body.
  - Wait for CI checks to register, then monitor them until every check is terminal. Use the `monitor-pr` skill if available; otherwise poll `gh pr checks <number> --watch --interval 15` (or the repo equivalent). An empty check list right after a push only means checks have not registered yet — wait and retry rather than reporting no checks. Report or investigate failures instead of ignoring them.
- Never merge without explicit user approval.
