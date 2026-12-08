"""Tests for the missing-git-hooks warning in .claude/hooks/session-context.py (tai#210).

A clone without .git/hooks/pre-commit and commit-msg runs no guard locally; the first sign used
to be a red CI. The session start now says so, with the command that fixes it."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "session-context.py"


@pytest.fixture()
def hook():
    spec = importlib.util.spec_from_file_location("session_context_hooks", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def clone(tmp_path, monkeypatch):
    for name in [k for k in __import__("os").environ if k.startswith("GIT_")]:
        monkeypatch.delenv(name)
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for sample in (repo / ".git" / "hooks").glob("*"):
        sample.unlink()
    return repo


def test_should_name_both_hooks_when_none_is_installed(hook, clone):
    assert hook.missing_git_hooks(clone) == ["pre-commit", "commit-msg"]
    line = hook.missing_hooks_line(hook.missing_git_hooks(clone))
    assert "pre-commit, commit-msg" in line and "pre-commit install" in line


def test_should_name_only_the_missing_hook(hook, clone):
    (clone / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\n", encoding="utf-8")
    assert hook.missing_git_hooks(clone) == ["commit-msg"]


def test_should_stay_silent_when_both_hooks_are_there(hook, clone):
    for name in ("pre-commit", "commit-msg"):
        (clone / ".git" / "hooks" / name).write_text("#!/bin/sh\n", encoding="utf-8")
    assert hook.missing_git_hooks(clone) == []
    assert hook.missing_hooks_line([]) is None


def test_should_find_hooks_of_a_worktree_in_the_main_clone(hook, clone):
    for name in ("pre-commit", "commit-msg"):
        (clone / ".git" / "hooks" / name).write_text("#!/bin/sh\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(clone), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "--allow-empty", "-m", "init", "--no-verify"], check=True)
    worktree = clone.parent / "wt"
    subprocess.run(["git", "-C", str(clone), "worktree", "add", "-q", str(worktree)], check=True)
    assert hook.missing_git_hooks(worktree) == []


def test_should_stay_silent_outside_git(hook, tmp_path):
    assert hook.missing_git_hooks(tmp_path) == []
