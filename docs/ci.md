# CI and Dependabot auto-merge

Scope: the workflows that gate pull requests, the required checks on `main`,
and the owner-configured settings that Dependabot auto-merge depends on.

## Main CI

`.github/workflows/main_ci.yml` runs on every pull request and on pushes to
`main`. It has no path filters, so both jobs report on every PR:

- `ci` — syncs dependencies with `uv`, runs `make coverage` (95% branch
  coverage gate over the four package source roots), and runs `make lint`
  (`ruff check`, `ruff format --check`, `pyright`).
- `browser` — installs Chromium and runs `make browser-checks` (Playwright).

The required status checks for `main` are exactly `ci` and `browser` from the
GitHub Actions integration (`15368`).

`.github/workflows/fix_ci.yml` runs after a failed `Main CI` run. It pushes to
a separate `ci-fix` branch and comments a compare link on the PR; it never
pushes to the PR branch.

## Dependabot updates

- **Security updates** use repository settings (vulnerability alerts and
  automated security fixes) and do not need `.github/dependabot.yml`.
- **Version updates** come from `.github/dependabot.yml`: the `uv` ecosystem
  at `/` checks the root workspace lockfile, and `github-actions` at `/`
  updates action refs, including SHA-pinned actions. Both run weekly with
  `labels: []`, which disables Dependabot's default labels.

## Dependabot auto-merge

`.github/workflows/dependabot-auto-merge.yml` enables GitHub auto-merge for
non-major Dependabot PRs whose update type is
`version-update:semver-patch` or `version-update:semver-minor`. It runs on
`pull_request_target` (`opened`, `synchronize`, `reopened`) because
Dependabot-triggered `pull_request` runs get a read-only `GITHUB_TOKEN`; it
never checks out PR code. The job is limited to same-repository
`dependabot[bot]` PRs in `chriskelly/LifeFInances`.

Every run first disables any existing auto-merge, then re-arms it only after
all gates pass. A major or unknown update stays disarmed and manual; a failed
metadata action, failed preflight, non-Dependabot commit, or stale head leaves
auto-merge off. `dependabot/fetch-metadata` verifies only the first commit, so
the workflow requires every commit in the PR to be authored by
`dependabot[bot]`, committed by `dependabot[bot]` or GitHub's `web-flow`, and
certified by a verified signature. `gh pr merge --auto --merge
--match-head-commit` refuses a head that changed after evaluation.

The merge uses the `AUTO_MERGE_TOKEN` repository secret, a fine-grained
personal access token scoped to this repository with **Contents: read and
write**, **Pull requests: read and write**, and **Workflows: read and write**.
`GITHUB_TOKEN` cannot be used to merge: a push attributed to it does not
trigger other workflows, so post-merge `push` `Main CI` runs on `main` would
not start. The workflow's own `GITHUB_TOKEN` stays read-only; the Workflows
permission lets `github-actions` Dependabot PRs that edit workflow files merge.

The workflow fails closed before arming auto-merge unless the `main` ruleset
requires both `ci` and `browser` checks from the GitHub Actions integration
(`15368`). It does not preflight **Allow
auto-merge**: the read-only token cannot read that repository setting. With
Allow auto-merge off, `gh pr merge --auto` errors while checks are pending and
can only merge a PR whose requirements are already met, so keep Allow
auto-merge on.

Auto-merge completes only when the required status checks pass. Red checks,
merge conflicts, or a missing required setting leave the PR open.

### Owner setup

These are repository settings, not workflow state. Apply them after the
workflow is on `main`, because `pull_request_target` runs the base branch's
workflow file.

1. **Allow auto-merge** — Settings → General → Pull requests → Allow
   auto-merge. Required; not preflighted by the workflow.

2. **`main` ruleset requiring `ci` and `browser`** — active, no bypass actors,
   strict "require branches to be up to date" off. The workflow fails closed
   until these two contexts are present. Create it with:

   ```sh
   gh api -X POST repos/chriskelly/LifeFInances/rulesets --input - <<'JSON'
   {
     "name": "Require PR checks",
     "target": "branch",
     "enforcement": "active",
     "conditions": {
       "ref_name": {
         "include": ["~DEFAULT_BRANCH"],
         "exclude": []
       }
     },
     "rules": [
       {
         "type": "required_status_checks",
         "parameters": {
           "strict_required_status_checks_policy": false,
           "required_status_checks": [
             {"context": "ci", "integration_id": 15368},
             {"context": "browser", "integration_id": 15368}
           ]
         }
       }
     ]
   }
   JSON
   ```

3. **Actions event policy** allowing `pull_request_target` — GitHub blocks
   `pull_request_target` by default in public repositories. The policy targets
   this workflow path, but the default block is repository-level, so enabling
   the event may make `pull_request_target` available to other workflow files
   too. Create it with:

   ```sh
   gh api -X POST repos/chriskelly/LifeFInances/actions/policies --input - <<'JSON'
   {
     "name": "Allow pull_request_target for Dependabot auto-merge",
     "enforcement": "active",
     "conditions": {
       "workflow_path": {
         "include": [".github/workflows/dependabot-auto-merge.yml"],
         "exclude": []
       }
     },
     "rules": [
       {
         "type": "restrict_action_events",
         "parameters": {
           "allowed_events": ["pull_request_target"]
         }
       }
     ]
   }
   JSON
   ```

4. **`AUTO_MERGE_TOKEN` Actions secret** — create a fine-grained PAT scoped
   only to `chriskelly/LifeFInances` with Contents, Pull requests, and
   Workflows read and write, then add it as an Actions repository secret (not
   a Dependabot secret). The workflow fails closed when the secret is absent.
