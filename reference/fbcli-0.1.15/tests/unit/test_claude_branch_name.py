"""Stable branch names and base branches derived from GitHub issue requests."""

import pytest

from scripts.claude_branch_name import execution_base_branch, execution_branch_name


def test_uses_plan_from_issue_body() -> None:
    assert (
        execution_branch_name(
            {
                "issue": {
                    "number": 3,
                    "title": "feat(cli): implement interactive wizard CLI",
                    "body": "Execute docs/superpowers/plans/2026-10-25-interactive-wizard.md",
                }
            }
        )
        == "claude/3-interactive-wizard"
    )


def test_trigger_comment_plan_takes_precedence_over_issue_body() -> None:
    assert (
        execution_branch_name(
            {
                "issue": {
                    "number": 17,
                    "body": "docs/superpowers/plans/2026-10-24-old-plan.md",
                },
                "comment": {"body": "Use docs/superpowers/plans/2026-10-25-new-plan.md"},
            }
        )
        == "claude/17-new-plan"
    )


def test_comment_without_plan_uses_issue_plan() -> None:
    assert (
        execution_branch_name(
            {
                "issue": {
                    "number": 3,
                    "body": "docs/superpowers/plans/2026-10-25-interactive-wizard.md",
                },
                "comment": {"body": "@claude-exec continue"},
            }
        )
        == "claude/3-interactive-wizard"
    )


def test_title_fallback_is_normalized_and_safe() -> None:
    assert (
        execution_branch_name({"issue": {"number": 9, "title": "Đồng bộ dữ liệu / $(whoami) .."}})
        == "claude/9-dong-bo-du-lieu-whoami"
    )


def test_undated_plan_and_empty_title_are_supported() -> None:
    assert (
        execution_branch_name(
            {"issue": {"number": 8, "body": "docs/superpowers/plans/fix_upload.md"}}
        )
        == "claude/8-fix-upload"
    )
    assert execution_branch_name({"issue": {"number": 8}}) == "claude/8-work"


def test_name_is_bounded_and_does_not_end_in_a_separator() -> None:
    name = execution_branch_name({"issue": {"number": 42, "title": "long title " * 100}})
    assert len(name) <= len("claude/42-") + 80
    assert not name.endswith("-")


@pytest.mark.parametrize("number", [None, 0, -1, True, "3"])
def test_invalid_issue_number_is_rejected(number: object) -> None:
    with pytest.raises(ValueError, match="issue number"):
        execution_branch_name({"issue": {"number": number}})


def test_base_branch_defaults_to_repo_default_or_main() -> None:
    assert execution_base_branch({}) == "main"
    assert (
        execution_base_branch(
            {"repository": {"default_branch": "master"}, "issue": {"body": "no base specified"}}
        )
        == "master"
    )


def test_base_branch_extracted_from_comment_or_issue() -> None:
    assert (
        execution_base_branch(
            {"issue": {"body": "Please checkout a new branch from dev and execute"}}
        )
        == "dev"
    )
    assert (
        execution_base_branch(
            {
                "issue": {"body": "Please checkout from main"},
                "comment": {"body": "Please checkout from branch release/v1.0"},
            }
        )
        == "release/v1.0"
    )
