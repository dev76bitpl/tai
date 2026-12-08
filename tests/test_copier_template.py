"""Copier as the way projects take template updates (tai#302, ADR-007).

1. copier.yml lets through exactly the files template-files.json lists (plus CLAUDE.md and the
   answers file) — the two lists must not drift while old projects still use the script.
2. A real `copier copy` + `copier update`: a template change arrives, the project's own lines in
   CLAUDE.md survive, a clash ends as conflict markers, template-only files never arrive.
3. The last run of update-from-template.py switches a project to Copier (.copier-answers.yml),
   and only from a release that has copier.yml.
The template is a throwaway git repo built from this working tree.
"""
import fnmatch
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest

ROOT = Path(__file__).resolve().parent.parent

try:
    import copier
except ImportError:
    if os.environ.get("CI"):  # CI installs copier: a skip there would hide a broken mechanism
        raise
    copier = None

needs_copier = pytest.mark.skipif(copier is None, reason="needs copier: pipx install copier")

TEMPLATE_RULE = "- TEMPLATE RULE ADDED IN v9.1.0"
PROJECT_NOTE = "- PROJECT-OWN NOTE THAT MUST SURVIVE"


def git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null",
         "-c", "commit.gpgsign=false", *args],
        cwd=repo, check=True, capture_output=True, text=True, env=env,
    ).stdout


def tracked_files() -> list[str]:
    return [p for p in git(ROOT, "ls-files", "-co", "--exclude-standard").splitlines()
            if (ROOT / p).is_file() and "__pycache__" not in p]


def listed_by_script() -> set[str]:
    """What update-from-template.py copies: template-files.json, '*' inside one folder."""
    spec = json.loads((ROOT / "template-files.json").read_text(encoding="utf-8"))

    def matches(path: str, pattern: str) -> bool:
        p, q = PurePosixPath(path), PurePosixPath(pattern)
        return p.parent == q.parent and fnmatch.fnmatchcase(p.name, q.name)

    return {p for p in tracked_files()
            if any(matches(p, x) for x in spec["copy"]) and not any(matches(p, x) for x in spec["exclude"])}


def build_template(root: Path, tag: str) -> Path:
    tpl = root / "template"
    for rel in tracked_files():
        (tpl / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, tpl / rel)
    git(tpl.parent, "init", "-q", str(tpl))
    git(tpl, "add", "-A")
    git(tpl, "commit", "-q", "-m", "chore: template")
    git(tpl, "tag", tag)
    return tpl


def release(tpl: Path, tag: str, edit) -> None:
    edit(tpl)
    git(tpl, "add", "-A")
    git(tpl, "commit", "-q", "-m", f"chore: {tag}")
    git(tpl, "tag", tag)


def files_of(project: Path) -> set[str]:
    return {str(p.relative_to(project)) for p in project.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(project).parts}


# ── 1. the two lists agree ────────────────────────────────────────────────────

@needs_copier
def test_should_copy_exactly_the_template_files(tmp_path):
    tpl = build_template(tmp_path, "v9.0.0")
    project = tmp_path / "project"
    copier.run_copy(str(tpl), str(project), vcs_ref="v9.0.0", defaults=True, quiet=True)
    expected = listed_by_script() | {"CLAUDE.md", ".copier-answers.yml"}
    assert files_of(project) == expected


@needs_copier
def test_should_record_the_template_version(tmp_path):
    tpl = build_template(tmp_path, "v9.0.0")
    project = tmp_path / "project"
    copier.run_copy(str(tpl), str(project), vcs_ref="v9.0.0", defaults=True, quiet=True)
    assert "_commit: v9.0.0" in (project / ".copier-answers.yml").read_text(encoding="utf-8")


# ── 2. update keeps the project's own lines ──────────────────────────────────

@pytest.fixture(scope="module")
def updated(tmp_path_factory):
    if copier is None:
        pytest.skip("needs copier")
    tmp = tmp_path_factory.mktemp("copier")
    tpl = build_template(tmp, "v9.0.0")
    project = tmp / "project"
    copier.run_copy(str(tpl), str(project), vcs_ref="v9.0.0", defaults=True, quiet=True)
    git(tmp, "init", "-q", str(project))
    claude = project / "CLAUDE.md"
    claude.write_text(claude.read_text(encoding="utf-8").replace("## ", f"{PROJECT_NOTE}\n\n## ", 1),
                      encoding="utf-8")
    (project / "README.md").write_text("# PROJECT README\n", encoding="utf-8")
    gitlint = project / ".gitlint"
    gitlint.write_text(gitlint.read_text(encoding="utf-8") + "# project line\n", encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "chore: project")

    def new_rule(t: Path) -> None:
        c = t / "CLAUDE.md"
        c.write_text(c.read_text(encoding="utf-8") + f"\n{TEMPLATE_RULE}\n", encoding="utf-8")
        g = t / ".gitlint"
        g.write_text(g.read_text(encoding="utf-8") + "# template line\n", encoding="utf-8")
        (t / "docs" / "TEMPLATE_ONLY_NEW.md").write_text("tai only\n", encoding="utf-8")

    release(tpl, "v9.1.0", new_rule)
    copier.run_update(str(project), vcs_ref="v9.1.0", defaults=True, overwrite=True,
                      conflict="inline", quiet=True)
    return project


def test_should_bring_the_template_change(updated):
    assert TEMPLATE_RULE in (updated / "CLAUDE.md").read_text(encoding="utf-8")


def test_should_keep_the_project_note(updated):
    assert PROJECT_NOTE in (updated / "CLAUDE.md").read_text(encoding="utf-8")


def test_should_leave_project_files_alone(updated):
    assert (updated / "README.md").read_text(encoding="utf-8") == "# PROJECT README\n"
    assert not (updated / "docs" / "TEMPLATE_ONLY_NEW.md").exists()


def test_should_mark_a_clash_instead_of_overwriting(updated):
    text = (updated / ".gitlint").read_text(encoding="utf-8")
    assert "# project line" in text and "# template line" in text


def test_should_move_the_recorded_version(updated):
    assert "_commit: v9.1.0" in (updated / ".copier-answers.yml").read_text(encoding="utf-8")


# ── 3. the old script switches a project over ────────────────────────────────

def load_script():
    spec = importlib.util.spec_from_file_location("uft_copier", ROOT / "scripts" / "update-from-template.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_should_write_answers_from_a_release_with_copier_yml(tmp_path, monkeypatch):
    uft = load_script()
    tpl = build_template(tmp_path, "v9.0.0")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(uft, "template_url", lambda p: "https://github.com/dev76bitpl/tai.git")
    assert uft.adopt_copier(project, tpl, "HEAD") == "v9.0.0"
    text = (project / ".copier-answers.yml").read_text(encoding="utf-8")
    assert "_commit: v9.0.0" in text and "_src_path: https://github.com/dev76bitpl/tai.git" in text
    assert uft.adopt_copier(project, tpl, "HEAD") is None  # once only


def test_should_not_switch_from_a_release_without_copier_yml(tmp_path):
    uft = load_script()
    tpl = build_template(tmp_path, "v9.0.0")
    git(tpl, "rm", "-q", "copier.yml")
    git(tpl, "commit", "-q", "-m", "old release")
    git(tpl, "tag", "-f", "v9.0.0")
    project = tmp_path / "project"
    project.mkdir()
    assert uft.adopt_copier(project, tpl, "HEAD") is None
    assert not (project / ".copier-answers.yml").exists()


def test_should_point_to_copier_once_switched(tmp_path, monkeypatch, capsys):
    uft = load_script()
    monkeypatch.setattr(uft, "ROOT", tmp_path)
    (tmp_path / ".copier-answers.yml").write_text("_commit: v9.0.0\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["update-from-template.py", "--apply"])
    assert uft.main() == 0
    assert "copier update" in capsys.readouterr().out


def test_should_tell_the_session_about_a_newer_tag(tmp_path):
    uft = load_script()
    tpl = build_template(tmp_path, "v9.0.0")
    git(tpl, "tag", "v9.2.0")
    project = tmp_path / "project"
    project.mkdir()
    (project / ".copier-answers.yml").write_text(f"_commit: v9.0.0\n_src_path: {tpl}\n", encoding="utf-8")
    line = uft.session_notice(project, "", "2026-12-08")
    assert "v9.2.0" in line and "copier update --vcs-ref v9.2.0" in line


def test_should_stay_quiet_when_the_project_is_current(tmp_path):
    uft = load_script()
    tpl = build_template(tmp_path, "v9.0.0")
    project = tmp_path / "project"
    project.mkdir()
    (project / ".copier-answers.yml").write_text(f"_commit: v9.0.0\n_src_path: {tpl}\n", encoding="utf-8")
    assert uft.session_notice(project, "", "2026-12-08") is None
