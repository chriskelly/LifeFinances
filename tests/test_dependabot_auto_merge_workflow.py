"""Tests for the Dependabot auto-merge workflow."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import textwrap
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from core.paths import repo_root

REPO_ROOT = repo_root()
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "dependabot-auto-merge.yml"

REPO = "chriskelly/LifeFInances"
PR_URL = f"https://github.com/{REPO}/pull/300"
HEAD_SHA = "71e0f5acd574e23b7604c615c5f2549f37485092"
CHECKS = ["ci", "browser"]

DISARM_STEP = "Disarm auto-merge before re-evaluating"
METADATA_STEP = "Dependabot metadata"
PREREQUISITES_STEP = "Check auto-merge prerequisites"
ENABLE_STEP = "Enable auto-merge for non-major updates"
PATCH_MINOR_CONDITION = (
    "steps.metadata.outputs.update-type == 'version-update:semver-patch' || "
    "steps.metadata.outputs.update-type == 'version-update:semver-minor'"
)

STUB_GH = """#!/usr/bin/env bash
set -euo pipefail
if [ -z "${GH_TOKEN:-}" ]; then
  echo "stub gh: missing GH_TOKEN" >&2
  exit 98
fi
if [ -n "${STUB_EXPECTED_TOKEN:-}" ] && [ "$GH_TOKEN" != "$STUB_EXPECTED_TOKEN" ]; then
  echo "stub gh: unexpected GH_TOKEN" >&2
  exit 98
fi
printf '%s\\n' "$*" >> "$STUB_CALLS"
if [ "$1" = "pr" ] && [ "$2" = "view" ]; then
  if [ "${STUB_VIEW_FAIL:-0}" = "1" ]; then
    echo "gh: view failed" >&2
    exit 1
  fi
  shift 2
  jq_expr=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --json) shift 2 ;;
      --jq) jq_expr="$2"; shift 2 ;;
      *) shift ;;
    esac
  done
  if [ -n "$jq_expr" ]; then jq -r "$jq_expr" "$STUB_PR"; else cat "$STUB_PR"; fi
  exit 0
fi
if [ "$1" = "pr" ] && [ "$2" = "merge" ]; then
  case " $* " in
    *" --disable-auto "*)
      if [ "${STUB_DISABLE_FAIL:-0}" = "1" ]; then
        echo "gh: disable-auto failed" >&2
        exit 1
      fi
      if [ "${STUB_IGNORE_DISABLE:-0}" != "1" ]; then
        printf '%s\\n' '{"autoMergeRequest":null}' > "$STUB_PR"
      fi
      ;;
    *" --auto "*)
      if [ "${STUB_AUTO_MERGE_FAIL:-0}" = "1" ]; then
        echo "gh: auto-merge refused" >&2
        exit 1
      fi
      ;;
  esac
  exit 0
fi
if [ "$1" = "api" ]; then
  shift
  jq_expr=""
  endpoint=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --paginate) shift ;;
      --jq) jq_expr="$2"; shift 2 ;;
      -*) shift ;;
      *) [ -z "$endpoint" ] && endpoint="$1"; shift ;;
    esac
  done
  case "$endpoint" in
    *"/pulls/"*"/commits"*)
      if [ "${STUB_COMMITS_FAIL:-0}" = "1" ]; then
        echo "gh: commits failed" >&2
        exit 1
      fi
      source="$STUB_COMMITS"
      ;;
    *"/rules/branches/"*)
      if [ "${STUB_RULES_FAIL:-0}" = "1" ]; then
        echo "gh: rules failed" >&2
        exit 1
      fi
      source="$STUB_RULES"
      ;;
    *)
      echo "stub gh: unexpected api endpoint: $endpoint" >&2
      exit 99
      ;;
  esac
  if [ -n "$jq_expr" ]; then jq -r "$jq_expr" "$source"; else cat "$source"; fi
  exit 0
fi
echo "stub gh: unhandled arguments: $*" >&2
exit 99
"""


@dataclass
class StepResult:
    status: int
    output: str
    calls: list[str]


@cache
def workflow_text() -> str:
    return WORKFLOW_PATH.read_text(encoding="utf-8")


@cache
def workflow_lines() -> tuple[str, ...]:
    return tuple(workflow_text().splitlines())


@cache
def have_jq() -> bool:
    return shutil.which("jq") is not None


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def step_lines(step_name: str) -> list[str]:
    lines = list(workflow_lines())
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if line.strip() == f"- name: {step_name}"
        ),
        None,
    )
    assert start is not None, f"step not found: {step_name}"
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if re.match(r"^\s*- name:", lines[index])
        ),
        len(lines),
    )
    return lines[start:end]


def job_lines() -> list[str]:
    lines = list(workflow_lines())
    jobs_index = next(index for index, line in enumerate(lines) if line == "jobs:")
    start = next(
        index
        for index in range(jobs_index + 1, len(lines))
        if re.match(r"^  [A-Za-z0-9_-]+:\s*$", lines[index])
    )
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if lines[index].strip() and _indent(lines[index]) <= 2
        ),
        len(lines),
    )
    return lines[start:end]


def _if_condition(lines: list[str], *, context: str) -> str:
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("if:"):
            continue
        value = stripped.removeprefix("if:").strip()
        if value not in {">-", ">", "|-", "|"}:
            return value
        indent = _indent(line)
        folded: list[str] = []
        for continuation in lines[index + 1 :]:
            if not continuation.strip():
                continue
            if _indent(continuation) <= indent:
                break
            folded.append(continuation.strip())
        return " ".join(folded)
    raise AssertionError(f"if condition not found for {context}")


def step_if_condition(step_name: str) -> str:
    return _if_condition(step_lines(step_name), context=f"step: {step_name}")


def job_if_condition() -> str:
    return _if_condition(job_lines(), context="job dependabot")


def _mapping_after(lines: list[str], key: str) -> dict[str, str]:
    index = next(index for index, line in enumerate(lines) if line.strip() == f"{key}:")
    indent = _indent(lines[index])
    mapping: dict[str, str] = {}
    for line in lines[index + 1 :]:
        if not line.strip():
            continue
        if _indent(line) <= indent:
            break
        name, separator, value = line.strip().partition(":")
        assert separator, f"expected mapping entry, got: {line.strip()}"
        mapping[name.strip()] = value.strip()
    return mapping


def step_env(step_name: str) -> dict[str, str]:
    lines = step_lines(step_name)
    if not any(line.strip() == "env:" for line in lines):
        return {}
    return _mapping_after(lines, "env")


def job_permissions() -> dict[str, str]:
    return _mapping_after(job_lines(), "permissions")


def step_run_block(step_name: str) -> str:
    lines = step_lines(step_name)
    run = next(
        (index for index, line in enumerate(lines) if line.strip() == "run: |"),
        None,
    )
    assert run is not None, f"run block not found for step: {step_name}"
    indent = _indent(lines[run])
    body: list[str] = []
    for line in lines[run + 1 :]:
        if line.strip() and _indent(line) <= indent:
            break
        body.append(line)
    script = textwrap.dedent("\n".join(body))
    assert script.strip(), f"empty run block for step: {step_name}"
    return script


def step_uses(step_name: str) -> str:
    for line in step_lines(step_name):
        stripped = line.strip()
        if stripped.startswith("uses:"):
            return stripped.removeprefix("uses:").split("#", 1)[0].strip()
    raise AssertionError(f"uses not found for step: {step_name}")


def condition_allows(condition: str, update_type: str) -> bool:
    normalized = " ".join(condition.split())
    allowed = False
    for branch in normalized.split("||"):
        match = re.fullmatch(
            r"steps\.metadata\.outputs\.update-type == '([^']+)'",
            branch.strip(),
        )
        assert match, f"unexpected condition branch: {branch.strip()}"
        if match.group(1) == update_type:
            allowed = True
    return allowed


def dependabot_commit(sha: str, **overrides: Any) -> dict[str, Any]:
    commit: dict[str, Any] = {
        "sha": sha,
        "author": {"login": "dependabot[bot]"},
        "committer": {"login": "web-flow"},
        "commit": {"verification": {"verified": True}},
    }
    commit.update(overrides)
    return commit


def required_checks(
    contexts: list[str],
    *,
    integration_ids: dict[str, int | None] | None = None,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for context in contexts:
        integration_id = (
            15368 if integration_ids is None else integration_ids.get(context, 15368)
        )
        entry: dict[str, Any] = {"context": context}
        if integration_id is not None:
            entry["integration_id"] = integration_id
        entries.append(entry)
    return [
        {
            "type": "required_status_checks",
            "parameters": {"required_status_checks": entries},
        }
    ]


DEFAULT_FIXTURES: dict[str, Any] = {
    "rules": required_checks(CHECKS),
    "commits": [dependabot_commit(HEAD_SHA)],
    "pr": {"autoMergeRequest": None},
}


def run_step(
    step_name: str,
    *,
    tmp_path: Path,
    env: dict[str, str] | None = None,
    fixtures: dict[str, Any] | None = None,
) -> StepResult:
    if not have_jq():
        pytest.fail("jq is required for workflow tests; install jq and rerun")
    bin_dir = tmp_path / "bin"
    fixture_dir = tmp_path / "fixtures"
    bin_dir.mkdir()
    fixture_dir.mkdir()
    calls_path = tmp_path / "calls"
    merged = {**DEFAULT_FIXTURES, **(fixtures or {})}

    def write_fixture(name: str, value: Any) -> Path:
        path = fixture_dir / name
        path.write_text(
            value if isinstance(value, str) else json.dumps(value),
            encoding="utf-8",
        )
        return path

    stub_env = {
        "STUB_RULES": str(write_fixture("rules.json", merged["rules"])),
        "STUB_COMMITS": str(write_fixture("commits.json", merged["commits"])),
        "STUB_PR": str(write_fixture("pr.json", merged["pr"])),
    }
    expected_token = (env or {}).get("GH_TOKEN")
    if expected_token:
        stub_env["STUB_EXPECTED_TOKEN"] = expected_token
    gh_path = bin_dir / "gh"
    gh_path.write_text(STUB_GH, encoding="utf-8")
    gh_path.chmod(0o755)

    script_env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": os.environ.get("HOME", ""),
        "GITHUB_REPOSITORY": REPO,
        "STUB_CALLS": str(calls_path),
        **stub_env,
        **(env or {}),
    }
    result = subprocess.run(
        ["bash", "-e", "-c", step_run_block(step_name)],
        cwd=tmp_path,
        env=script_env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    try:
        calls = calls_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        calls = ""
    return StepResult(
        status=result.returncode,
        output=f"{result.stdout}{result.stderr}",
        calls=calls.splitlines(),
    )


def test_workflow_disarms_before_metadata_and_rearms_last() -> None:
    text = workflow_text()
    names = [DISARM_STEP, METADATA_STEP, PREREQUISITES_STEP, ENABLE_STEP]
    positions = [text.index(f"- name: {name}") for name in names]
    assert positions == sorted(positions)


def test_disarm_step_is_unconditional() -> None:
    assert not any(line.strip().startswith("if:") for line in step_lines(DISARM_STEP))


def test_workflow_triggers_on_pull_request_target_for_main() -> None:
    text = workflow_text()
    assert re.search(
        r"on:\s*\n\s+pull_request_target:\s*\n\s+branches: \[main\]\s*\n"
        r"\s+types: \[opened, synchronize, reopened\]",
        text,
    )


def test_workflow_job_only_runs_for_same_repo_dependabot_prs() -> None:
    assert job_if_condition() == (
        "github.event.pull_request.user.login == 'dependabot[bot]' && "
        f"github.repository == '{REPO}' && "
        "github.event.pull_request.head.repo.full_name == github.repository"
    )


def test_metadata_action_is_pinned() -> None:
    assert (
        step_uses(METADATA_STEP)
        == "dependabot/fetch-metadata@25dd0e34f4fe68f24cc83900b1fe3fe149efef98"
    )


def test_workflow_does_not_checkout_pr_code() -> None:
    assert "actions/checkout" not in workflow_text()


def test_workflow_uses_read_only_github_token() -> None:
    permission_lines = [
        line.strip()
        for line in workflow_lines()
        if line.strip().startswith("permissions:")
    ]
    assert permission_lines == ["permissions: {}", "permissions:"]
    assert job_permissions() == {"contents": "read", "pull-requests": "read"}


def test_workflow_step_env_mappings_are_exact() -> None:
    assert step_env(DISARM_STEP) == {
        "GH_TOKEN": "${{ secrets.AUTO_MERGE_TOKEN }}",
        "PR_URL": "${{ github.event.pull_request.html_url }}",
    }
    assert step_env(PREREQUISITES_STEP) == {
        "GH_TOKEN": "${{ github.token }}",
        "BASE_REF": "${{ github.event.pull_request.base.ref }}",
        "PR_NUMBER": "${{ github.event.pull_request.number }}",
    }
    assert step_env(ENABLE_STEP) == {
        "GH_TOKEN": "${{ secrets.AUTO_MERGE_TOKEN }}",
        "PR_URL": "${{ github.event.pull_request.html_url }}",
        "HEAD_SHA": "${{ github.event.pull_request.head.sha }}",
    }
    assert step_env(METADATA_STEP) == {}
    assert workflow_text().count("${{ secrets.AUTO_MERGE_TOKEN }}") == 2


@pytest.mark.parametrize("step_name", [PREREQUISITES_STEP, ENABLE_STEP])
def test_update_type_gate_allows_only_patch_and_minor(step_name: str) -> None:
    condition = " ".join(step_if_condition(step_name).split())
    assert condition == PATCH_MINOR_CONDITION
    assert condition_allows(condition, "version-update:semver-patch") is True
    assert condition_allows(condition, "version-update:semver-minor") is True
    assert condition_allows(condition, "version-update:semver-major") is False
    assert condition_allows(condition, "version-update:semver-unknown") is False
    assert condition_allows(condition, "") is False


def test_disarm_step_disables_existing_auto_merge(tmp_path: Path) -> None:
    result = run_step(
        DISARM_STEP,
        tmp_path=tmp_path,
        env={"GH_TOKEN": "pat", "PR_URL": PR_URL},
        fixtures={"pr": {"autoMergeRequest": {"enabledBy": {"login": "x"}}}},
    )

    assert result.status == 0, result.output
    assert len(result.calls) == 3
    assert "pr view" in result.calls[0]
    assert "pr merge --disable-auto" in result.calls[1]
    assert "pr view" in result.calls[2]


def test_disarm_step_leaves_unarmed_pr_alone(tmp_path: Path) -> None:
    result = run_step(
        DISARM_STEP,
        tmp_path=tmp_path,
        env={"GH_TOKEN": "pat", "PR_URL": PR_URL},
    )

    assert result.status == 0, result.output
    assert len(result.calls) == 1
    assert "pr view" in result.calls[0]


def test_disarm_step_fails_when_token_secret_is_missing(tmp_path: Path) -> None:
    result = run_step(
        DISARM_STEP,
        tmp_path=tmp_path,
        env={"GH_TOKEN": "", "PR_URL": PR_URL},
    )

    assert result.status == 1
    assert "AUTO_MERGE_TOKEN" in result.output
    assert result.calls == []


def test_disarm_step_fails_when_auto_merge_state_is_unreadable(
    tmp_path: Path,
) -> None:
    result = run_step(
        DISARM_STEP,
        tmp_path=tmp_path,
        env={"GH_TOKEN": "pat", "PR_URL": PR_URL, "STUB_VIEW_FAIL": "1"},
    )

    assert result.status == 1
    assert "view failed" in result.output
    assert len(result.calls) == 1


def test_disarm_step_fails_when_disabling_auto_merge_fails(tmp_path: Path) -> None:
    result = run_step(
        DISARM_STEP,
        tmp_path=tmp_path,
        env={
            "GH_TOKEN": "pat",
            "PR_URL": PR_URL,
            "STUB_DISABLE_FAIL": "1",
        },
        fixtures={"pr": {"autoMergeRequest": {"enabledBy": {"login": "x"}}}},
    )

    assert result.status == 1
    assert "Could not disable auto-merge" in result.output
    assert len(result.calls) == 2


def test_disarm_step_fails_when_auto_merge_remains_enabled(tmp_path: Path) -> None:
    result = run_step(
        DISARM_STEP,
        tmp_path=tmp_path,
        env={
            "GH_TOKEN": "pat",
            "PR_URL": PR_URL,
            "STUB_IGNORE_DISABLE": "1",
        },
        fixtures={"pr": {"autoMergeRequest": {"enabledBy": {"login": "x"}}}},
    )

    assert result.status == 1
    assert "still enabled" in result.output
    assert len(result.calls) == 3


PREREQUISITES_ENV = {
    "GH_TOKEN": "read-token",
    "BASE_REF": "main",
    "PR_NUMBER": "300",
}


def test_prerequisites_pass_with_required_checks_and_dependabot_commits(
    tmp_path: Path,
) -> None:
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env=PREREQUISITES_ENV,
    )

    assert result.status == 0, result.output
    assert any("/rules/branches/main" in call for call in result.calls)
    assert any("/pulls/300/commits" in call for call in result.calls)


def test_prerequisites_accept_dependabot_or_web_flow_committers(
    tmp_path: Path,
) -> None:
    commits = [
        dependabot_commit(HEAD_SHA),
        dependabot_commit("second-sha", committer={"login": "dependabot[bot]"}),
    ]
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env=PREREQUISITES_ENV,
        fixtures={"commits": commits},
    )

    assert result.status == 0, result.output


@pytest.mark.parametrize("missing", CHECKS)
def test_prerequisites_fail_naming_missing_required_check(
    tmp_path: Path, missing: str
) -> None:
    rules = required_checks([check for check in CHECKS if check != missing])
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env=PREREQUISITES_ENV,
        fixtures={"rules": rules},
    )

    assert result.status == 1
    assert f"must require the status check: {missing}" in result.output
    assert "from GitHub Actions integration 15368" in result.output


@pytest.mark.parametrize(
    ("context", "integration_id"),
    [
        ("ci", None),
        ("ci", 99999),
        ("browser", None),
        ("browser", 99999),
    ],
)
def test_prerequisites_reject_required_check_from_wrong_integration(
    tmp_path: Path, context: str, integration_id: int | None
) -> None:
    rules = required_checks(
        CHECKS,
        integration_ids={context: integration_id},
    )
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env=PREREQUISITES_ENV,
        fixtures={"rules": rules},
    )

    assert result.status == 1
    assert f"must require the status check: {context}" in result.output
    assert "from GitHub Actions integration 15368" in result.output


def test_prerequisites_fail_closed_on_malformed_rules_payload(tmp_path: Path) -> None:
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env=PREREQUISITES_ENV,
        fixtures={"rules": "{not json"},
    )

    assert result.status == 1


def test_prerequisites_fail_closed_when_rules_request_fails(tmp_path: Path) -> None:
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env={**PREREQUISITES_ENV, "STUB_RULES_FAIL": "1"},
    )

    assert result.status == 1
    assert "Could not read the required status checks for main" in result.output


def test_prerequisites_fail_closed_when_commits_request_fails(tmp_path: Path) -> None:
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env={**PREREQUISITES_ENV, "STUB_COMMITS_FAIL": "1"},
    )

    assert result.status == 1
    assert "Could not list commits for PR #300" in result.output


def test_prerequisites_reject_non_dependabot_author(tmp_path: Path) -> None:
    human = dependabot_commit(HEAD_SHA, author={"login": "chriskelly"})
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env=PREREQUISITES_ENV,
        fixtures={"commits": [human]},
    )

    assert result.status == 1
    assert HEAD_SHA in result.output
    assert "dependabot[bot]" in result.output


def test_prerequisites_reject_unverified_commit(tmp_path: Path) -> None:
    unverified = dependabot_commit(
        HEAD_SHA, commit={"verification": {"verified": False}}
    )
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env=PREREQUISITES_ENV,
        fixtures={"commits": [unverified]},
    )

    assert result.status == 1
    assert HEAD_SHA in result.output


def test_prerequisites_reject_human_committer(tmp_path: Path) -> None:
    spoofed = dependabot_commit(HEAD_SHA, committer={"login": "chriskelly"})
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env=PREREQUISITES_ENV,
        fixtures={"commits": [spoofed]},
    )

    assert result.status == 1
    assert HEAD_SHA in result.output


def test_prerequisites_reject_later_non_dependabot_commit(tmp_path: Path) -> None:
    human = dependabot_commit("human-sha", author={"login": "chriskelly"})
    commits = [dependabot_commit(HEAD_SHA), human]
    result = run_step(
        PREREQUISITES_STEP,
        tmp_path=tmp_path,
        env=PREREQUISITES_ENV,
        fixtures={"commits": commits},
    )

    assert result.status == 1
    assert "human-sha" in result.output


def test_enable_step_arms_auto_merge_against_evaluated_head(tmp_path: Path) -> None:
    result = run_step(
        ENABLE_STEP,
        tmp_path=tmp_path,
        env={"GH_TOKEN": "pat", "PR_URL": PR_URL, "HEAD_SHA": HEAD_SHA},
    )

    assert result.status == 0, result.output
    assert result.calls == [
        f"pr merge --auto --merge --match-head-commit {HEAD_SHA} {PR_URL}"
    ]


def test_enable_step_fails_when_auto_merge_is_refused(tmp_path: Path) -> None:
    result = run_step(
        ENABLE_STEP,
        tmp_path=tmp_path,
        env={
            "GH_TOKEN": "pat",
            "PR_URL": PR_URL,
            "HEAD_SHA": HEAD_SHA,
            "STUB_AUTO_MERGE_FAIL": "1",
        },
    )

    assert result.status == 1
    assert "auto-merge refused" in result.output
