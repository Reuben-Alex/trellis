"""Scaffolding a client repo and updating it later through a pristine baseline branch."""

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from trellis import proc
from trellis.catalogue import Catalogue
from trellis.generators.base import GenerationError, Generator, generate_all
from trellis.manifest import ComponentDiff, Manifest, ScaffoldState, diff_snapshots

BASELINE = "trellis/baseline"


class ScaffoldError(Exception):
    pass


@dataclass
class UpdateResult:
    branch: str
    conflicts: list[str]
    removed: list[str]


def _git(repo: Path, *args: str) -> str:
    try:
        return proc.run(["git", *args], cwd=repo).stdout.strip()
    except subprocess.CalledProcessError as e:
        raise ScaffoldError(f"git {' '.join(args)} failed: {(e.stderr or e.stdout or '').strip()}") from e
    except FileNotFoundError as e:
        raise ScaffoldError("git was not found on PATH") from e


def scaffold_blockers(m: Manifest) -> list[str]:
    lines = [
        f"Assumption {a.id} is open: {a.statement}" for a in m.assumptions if a.status == "open" and a.blocking
    ]
    lines += [
        f"Blocker {r.rule_id} not acknowledged: {r.message}"
        for r in m.risks
        if r.severity == "blocker" and not r.acknowledged
    ]
    return lines


def _require_no_blockers(m: Manifest) -> None:
    blockers = scaffold_blockers(m)
    if blockers:
        raise ScaffoldError("Cannot proceed:\n" + "\n".join(f"- {b}" for b in blockers))


def scaffold(
    m: Manifest,
    cat: Catalogue,
    repo: Path,
    generators: dict[str, Generator],
    today: date,
    overview: str = "",
) -> None:
    _require_no_blockers(m)
    if not m.components:
        raise ScaffoldError("There are no components to scaffold; run /assess first.")
    existed = repo.exists()
    if existed and (not repo.is_dir() or any(repo.iterdir())):
        raise ScaffoldError(f"{repo} already exists and is not empty.")
    try:
        versions = generate_all(m, cat, repo, generators, overview)
        _git(repo, "init", "-b", BASELINE)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "trellis: baseline")
        _git(repo, "checkout", "-b", "main")
    except (GenerationError, ScaffoldError) as e:
        if not existed:
            shutil.rmtree(repo, ignore_errors=True)
        raise ScaffoldError(str(e)) from e
    m.scaffold = ScaffoldState(
        repo_path=str(repo.resolve()),
        generated_on=today,
        pack_versions=cat.pack_versions(),
        generator_versions=versions,
        snapshot=m.snapshot(),
        overview=overview,
    )


def plan_update(m: Manifest) -> ComponentDiff:
    if m.scaffold is None:
        raise ScaffoldError("This engagement has no scaffold yet; run /scaffold first.")
    return diff_snapshots(m.scaffold.snapshot, m.snapshot())


def _regenerate_baseline(m: Manifest, cat: Catalogue, repo: Path, generators: dict[str, Generator], today: date) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="trellis-baseline-"))
    try:
        _git(repo, "worktree", "add", str(tmp), BASELINE)
        for child in tmp.iterdir():
            if child.name == ".git":
                continue
            shutil.rmtree(child) if child.is_dir() else child.unlink()
        try:
            versions = generate_all(m, cat, tmp, generators, m.scaffold.overview)
        except GenerationError as e:
            raise ScaffoldError(str(e)) from e
        _git(tmp, "add", "-A")
        _git(tmp, "commit", "--allow-empty", "-m", f"trellis: baseline {today.isoformat()}")
        return versions
    finally:
        try:
            _git(repo, "worktree", "remove", "--force", str(tmp))
        except ScaffoldError:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            _git(repo, "worktree", "prune")
        except ScaffoldError:
            pass


def apply_update(m: Manifest, cat: Catalogue, generators: dict[str, Generator], today: date) -> UpdateResult:
    diff = plan_update(m)
    _require_no_blockers(m)
    if diff.empty:
        raise ScaffoldError("Nothing has changed since the last scaffold.")
    repo = Path(m.scaffold.repo_path)
    if not (repo / ".git").exists():
        raise ScaffoldError(f"The scaffolded repo was not found at {repo}.")
    if _git(repo, "status", "--porcelain"):
        raise ScaffoldError(f"{repo} has uncommitted changes; commit or stash them first.")
    working = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if working == BASELINE:
        raise ScaffoldError(f"The repo is on {BASELINE}; switch to your working branch first.")

    versions = _regenerate_baseline(m, cat, repo, generators, today)

    existing = set(_git(repo, "branch", "--format=%(refname:short)").split())
    base_name = f"trellis/update-{today.isoformat()}"
    branch, n = base_name, 1
    while branch in existing:
        n += 1
        branch = f"{base_name}-{n}"
    _git(repo, "checkout", "-b", branch)

    conflicts: list[str] = []
    try:
        proc.run(["git", "merge", BASELINE, "--no-edit"], cwd=repo)
    except subprocess.CalledProcessError as e:
        conflicts = _git(repo, "-c", "core.quotepath=off", "diff", "--name-only", "--diff-filter=U").splitlines()
        if not conflicts:
            raise ScaffoldError(f"Merging {BASELINE} failed: {(e.stderr or e.stdout or '').strip()}") from e

    m.scaffold.snapshot = m.snapshot()
    m.scaffold.generated_on = today
    m.scaffold.pack_versions = cat.pack_versions()
    m.scaffold.generator_versions = versions
    return UpdateResult(branch=branch, conflicts=conflicts, removed=diff.removed)
