#!/usr/bin/env python3
"""
Bootstrap a new project from the AI template.

One mode:

  --init          Initialize THIS cloned repo as a new project in-place.
                  Removes template meta (tests/, README, this script),
                  resets release versioning (drops template CHANGELOG, manifest
                  → 0.0.0), replaces template git history with a single init
                  commit, and installs pre-commit/commit-msg guards.
                  Use --no-git to skip the git reset + guard install.
                  Run once after: git clone ai my-project && cd my-project

  A copy-to-directory mode existed and was removed (#127): it left projects without
  .gitignore and commit guards. A path argument now only says how to clone instead.

Usage:
    python3 scripts/new-project.py --init
    python3 scripts/new-project.py --init --dry-run
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent

# Sibling modules (data and git steps) — importable also when this file is loaded by path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_settings  # noqa: E402
from new_project_data import (  # noqa: E402
    INIT_SKELETONS, README_SCAFFOLD, SCAFFOLD_DOCS, TEMPLATE_META, TEMPLATE_ONLY_SCRIPTS,
)
from new_project_git import fresh_git_history, install_guards, log  # noqa: E402
from start_ui import BOLD, GREEN, RED, banner, mark, notice, paint, section, DONE, FAILED  # noqa: E402

# ── Helpers ──────────────────────────────────────────────────────────────────

def remove(path: Path, root: Path, dry_run: bool) -> None:
    label = "rmdir" if path.is_dir() else "rm"
    display = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
    log(label, display, dry_run)
    if dry_run:
        return
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def scaffold_file(dst: Path, dest: Path, content: str, dry_run: bool) -> None:
    log("scaffold", str(dst.relative_to(dest)), dry_run)
    if dry_run:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(content, encoding="utf-8")


def _load_set_stack():
    """scripts/set-stack.py as a module — it owns the stack table and stays in the project
    (the scope wizard runs it later), while this script deletes itself after --init."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("set_stack", ROOT / "scripts" / "set-stack.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


set_stack = _load_set_stack()


def create_config_json(dest: Path, template_root: Path, dry_run: bool,
                       stack: str | None = None) -> None:
    """Creates .claude/hooks/config.json from the template's example.

    ai_template_path is left as the example placeholder, not auto-filled (ADR-002
    decision 3): it's an optional per-machine path to a local template clone that
    the generator can't know, and the sync guard works without it (acknowledgment
    mode). Auto-filling it was the source of bug A — in --init the project's own
    remote got written as the template path.

    stack is optional here: normally the scope wizard decides it after the interview and
    runs scripts/set-stack.py. Passing --stack applies the same table right away, for
    someone who already knows the stack.
    """
    example_src = template_root / ".claude" / "hooks" / "config.json.example"
    if not example_src.exists():
        return
    preset = set_stack.STACK_PRESETS.get(stack) if stack else None
    suffix = f", stack = {stack}: {', '.join(preset['src_dirs'])}" if preset else ""
    log("auto-config", f".claude/hooks/config.json  (ai_template_path = placeholder{suffix})", dry_run)
    if dry_run:
        return
    config = json.loads(example_src.read_text(encoding="utf-8"))
    if config.get("repos") and isinstance(config["repos"], list):
        config["repos"][0]["name"] = dest.name
        config["repos"][0]["tasks"] = "docs/TASKS.md"
    if preset:
        set_stack.apply_stack(config, stack)
    out = dest / ".claude" / "hooks" / "config.json"
    out.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def create_settings_local(dest: Path, template_root: Path, dry_run: bool) -> None:
    """Creates .claude/settings.local.json with correct interpreter for current OS."""
    example_src = template_root / ".claude" / "settings.local.json.example"
    if not example_src.exists():
        return
    log("auto-config", f".claude/settings.local.json  (interpreter: {claude_settings.interpreter()})", dry_run)
    if dry_run:
        return
    # the same rule the git hook post-checkout uses for every later checkout and worktree (#260)
    content = claude_settings.settings_from_example(example_src.read_text(encoding="utf-8"))
    out = dest / ".claude" / "settings.local.json"
    out.write_text(content, encoding="utf-8")


def reset_versioning(root: Path, dry_run: bool) -> None:
    """Drop the template's release history so the new project versions from scratch.

    Without this, the project inherits the template's manifest version and CHANGELOG.
    guard_release_tag then blocks the first commit (a declared version with no
    matching GitHub Release). Deleting CHANGELOG.md lets release-please regenerate
    it on the first real release; manifest → 0.0.0 makes that first release start
    clean (first feat → 0.1.0).
    """
    changelog = root / "CHANGELOG.md"
    if changelog.exists():
        remove(changelog, root, dry_run)

    manifest = root / ".release-please-manifest.json"
    if manifest.exists():
        log("reset", ".release-please-manifest.json  → 0.0.0", dry_run)
        if not dry_run:
            manifest.write_text('{\n  ".": "0.0.0"\n}\n', encoding="utf-8")


def reset_adr_dir(root: Path, dry_run: bool) -> None:
    """Drop the template's own ADRs so the project starts with a clean docs/adr/.

    docs/adr/ in the template plays two roles — a scaffold example for projects
    AND the home for the template's own engineering decisions (ADR-002+). Without
    a reset those internal ADRs leak into every project (they document template
    plumbing the project has no stake in). Mirrors reset_versioning: the project
    gets a clean start. End state — empty docs/adr/ with .gitkeep — matches the
    copy mode (which mkdirs an empty adr/).
    """
    adr_dir = root / "docs" / "adr"
    if not adr_dir.is_dir():
        return
    for adr in sorted(adr_dir.glob("*.md")):
        remove(adr, root, dry_run)
    if dry_run:
        return
    (adr_dir / ".gitkeep").touch()


# ── Init in-place ─────────────────────────────────────────────────────────────

def hand_over_to_setup(root: Path) -> None:
    """Continue with the guided steps (remote, labels, skills, doctor, brief).

    They live in scripts/project-setup.py because this script deletes itself after --init,
    and the steps have to be runnable again after a failed one is fixed. Without a terminal
    project-setup.py only prints the steps.
    """
    setup = root / "scripts" / "project-setup.py"
    if not setup.is_file():
        notice("Brak scripts/project-setup.py — dalsze kroki: docs/SETUP.md\n")
        return
    sys.stdout.flush()
    os.chdir(root)
    os.execv(sys.executable, [sys.executable, str(setup)])


ANSWERS_FILE = ".copier-answers.yml"
TEMPLATE_URL = "https://github.com/dev76bitpl/tai.git"


def template_tag(root: Path) -> str:
    """The release this clone was made from (newest v* tag reachable from HEAD), or ""."""
    import subprocess
    done = subprocess.run(["git", "-C", str(root), "describe", "--tags", "--abbrev=0", "--match", "v*", "HEAD"],
                          capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def write_answers(root: Path, tag: str, dry_run: bool) -> None:
    """Record the template version, so `copier update` merges from it later (tai#302)."""
    if not tag:
        log("skip", f"{ANSWERS_FILE} (brak tagu wydania w klonie — aktualizacje przez update-from-template.py)", dry_run)
        return
    log("create", f"{ANSWERS_FILE} ({tag})", dry_run)
    if not dry_run:
        (root / ANSWERS_FILE).write_text(
            "# Wersja szablonu tai, z której pochodzi projekt. Zapisuje ją Copier, NIE EDYTUJ RĘCZNIE.\n"
            f"_commit: {tag}\n_src_path: {TEMPLATE_URL}\n",
            encoding="utf-8",
        )


def init_in_place(root: Path, dry_run: bool, do_git: bool = True,
                  stack: str | None = None) -> None:
    """Remove template meta and turn this clone into a clean project directory."""
    tag = template_tag(root)  # before the template history goes
    banner("🧹 Przygotowanie projektu", root.name,
           "Próba na sucho — pokazuję, co bym zrobił, niczego nie zapisuję." if dry_run
           else "Sprzątam pliki szablonu i ustawiam projekt. Potem przejdziemy kroki startu.")

    section("Pliki szablonu — usuwam")
    for name in TEMPLATE_META:
        remove(root / name, root, dry_run)

    section("Wersjonowanie — od zera")
    reset_versioning(root, dry_run)

    section("Decyzje projektu (docs/adr) — czysty start")
    reset_adr_dir(root, dry_run)

    section("Dokumenty projektu — puste szkielety zamiast dokumentów szablonu")
    for name in INIT_SKELETONS:
        scaffold_file(root / "docs" / name, root, SCAFFOLD_DOCS[name], dry_run)

    section("README projektu — szkielet")
    log("scaffold", "README.md", dry_run)
    if not dry_run:
        (root / "README.md").write_text(README_SCAFFOLD, encoding="utf-8")

    section("Wersja szablonu — do aktualizacji przez Copier")
    write_answers(root, tag, dry_run)

    section("Hooki Claude Code — konfiguruję")
    create_config_json(root, root, dry_run, stack)
    create_settings_local(root, root, dry_run)

    # Remove this script before any git commit — it's template-only.
    section("Skrypty potrzebne tylko szablonowi — usuwam")
    for name in TEMPLATE_ONLY_SCRIPTS:
        remove(root / "scripts" / name, root, dry_run)

    if do_git:
        section("Nowa historia Git — gałąź main, pierwszy commit")
        fresh_git_history(root, dry_run)
        section("Strażnicy commita — instaluję")
        install_guards(root, dry_run)

    if dry_run:
        print(f"\n  {paint('Próba na sucho zakończona — nic nie zostało zapisane.', BOLD)}\n")
        return

    print(f"\n  {mark(DONE)} {paint('Projekt przygotowany.', GREEN, BOLD)}\n")
    if not do_git:
        notice("Historia Git szablonu została (--no-git). Nową założysz tak:")
        print("    rm -rf .git && git init -b main")
        print("    pre-commit install --hook-type pre-commit --hook-type commit-msg --hook-type post-checkout\n")
    hand_over_to_setup(root)


# ── Main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bootstrap a new project from the AI template.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "In-place (after git clone):\n"
            "  python3 scripts/new-project.py --init\n"
            "  python3 scripts/new-project.py --init --stack laravel"
        ),
    )
    parser.add_argument(
        "dest", nargs="?",
        help=argparse.SUPPRESS,  # the removed copy-to-directory mode; only explains how to clone
    )
    parser.add_argument(
        "--init", action="store_true",
        help="Initialize this cloned repo as a project in-place",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would happen without making changes",
    )
    parser.add_argument(
        "--no-git", action="store_true",
        help="Skip git history reset and init commit (--init only)",
    )
    parser.add_argument(
        "--stack", choices=list(set_stack.STACK_PRESETS), metavar="STACK",
        help="Optional. Project stack: " + ", ".join(set_stack.STACK_PRESETS) + ". Sets the code "
             "directories and platform ADR patterns for the commit guards right away. Without "
             "it the scope wizard sets them after its interview (scripts/set-stack.py)",
    )
    args = parser.parse_args()

    if args.dest:
        print(f"  {mark(FAILED)} {paint('Kopiowanie szablonu do katalogu nie jest już obsługiwane.', RED, BOLD)}")
        print("    Nowy projekt zakłada się klonem — wtedy dostaje też .gitignore i strażników commita:")
        print(f"    git clone <adres szablonu> {args.dest}   # adres: README szablonu, sekcja „Nowy projekt”")
        print(f"    cd {args.dest} && python3 scripts/new-project.py --init")
        sys.exit(2)
    if not args.init:
        parser.error("use --init in a fresh clone of the template")

    init_in_place(ROOT, args.dry_run, do_git=not args.no_git, stack=args.stack)


if __name__ == "__main__":
    main()
