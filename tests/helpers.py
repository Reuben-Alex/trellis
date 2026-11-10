from datetime import date
from pathlib import Path

from trellis.manifest import ComponentInstance, Manifest, Source

D = date(2026, 11, 10)
D2 = date(2026, 11, 11)
FIXTURES = Path(__file__).parent / "fixtures"
SRC = Source(document_id="D-001", location="p.1")


def ci(name: str, catalogue_id: str = "dummy.widget", reqs: list[str] | None = None, **answers: str) -> ComponentInstance:
    return ComponentInstance(
        catalogue_id=catalogue_id, instance_name=name, answers=dict(answers), requirement_ids=reqs or []
    )


def manifest_with(*components: ComponentInstance, shared: dict[str, str] | None = None) -> Manifest:
    return Manifest(
        client="acme",
        engagement="demo",
        created=D,
        updated=D,
        components=list(components),
        shared_answers=shared or {},
    )


def write_pack(root: Path, name: str, components: list[dict], templates: list[str] = ()) -> None:
    import yaml

    pack = root / name
    (pack / "components").mkdir(parents=True)
    (pack / "pack.yaml").write_text(yaml.safe_dump({"name": name, "version": "1", "domain": "t"}), encoding="utf-8")
    for i, c in enumerate(components):
        (pack / "components" / f"c{i}.yaml").write_text(yaml.safe_dump(c), encoding="utf-8")
    for t in templates:
        (pack / "templates" / t).mkdir(parents=True)


def comp(cid: str, **extra) -> dict:
    return {"id": cid, "domain": "t", "title": cid, "description": "d", **extra}


def dummy_catalogue():
    from trellis.catalogue import load_catalogue

    return load_catalogue(extra_paths=[FIXTURES / "packs"])


def git(repo: Path, *args: str) -> str:
    from trellis import proc

    return proc.run(["git", *args], cwd=repo).stdout.strip()


def branches(repo: Path) -> set[str]:
    return set(git(repo, "branch", "--format=%(refname:short)").split())


def current_branch(repo: Path) -> str:
    return git(repo, "rev-parse", "--abbrev-ref", "HEAD")


def edit_and_commit(repo: Path, rel: str, text: str) -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", f"edit {rel}")
