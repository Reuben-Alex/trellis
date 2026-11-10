import pytest
from helpers import D, D2, branches, ci, current_branch, dummy_catalogue, edit_and_commit, git, manifest_with

from trellis.generators.template import TemplateGenerator
from trellis.manifest import Assumption, Risk
from trellis.update import BASELINE, ScaffoldError, apply_update, plan_update, scaffold, scaffold_blockers

GENS = {"template": TemplateGenerator()}


@pytest.fixture
def cat():
    return dummy_catalogue()


@pytest.fixture
def scaffolded(tmp_path, cat):
    m = manifest_with(ci("w1", colour="blue"), shared={"test.owner": "pat"})
    repo = tmp_path / "client-repo"
    scaffold(m, cat, repo, GENS, D, overview="Overview v1.")
    return m, repo


def test_blockers_listed():
    m = manifest_with(ci("w1"))
    m.assumptions = [
        Assumption(id="A-001", statement="Client has licences"),
        Assumption(id="A-002", statement="Nice to have", blocking=False),
        Assumption(id="A-003", statement="Done", status="confirmed"),
    ]
    m.risks = [
        Risk(rule_id="x.block", severity="blocker", message="Cannot.", evidence="w1"),
        Risk(rule_id="x.acked", severity="blocker", message="Known.", evidence="w1", acknowledged=True),
        Risk(rule_id="x.high", severity="high", message="Hmm.", evidence="w1"),
    ]
    lines = scaffold_blockers(m)
    assert len(lines) == 2
    assert "A-001" in lines[0] and "Client has licences" in lines[0]
    assert "x.block" in lines[1]


def test_scaffold_creates_baseline_and_main(scaffolded):
    m, repo = scaffolded
    assert branches(repo) == {"main", BASELINE}
    assert current_branch(repo) == "main"
    assert git(repo, "status", "--porcelain") == ""
    assert (repo / "widgets/w1/README.md").exists()
    assert "Overview v1." in (repo / "docs/architecture.md").read_text(encoding="utf-8")
    s = m.scaffold
    assert s.snapshot.components[0].instance_name == "w1"
    assert (s.generated_on, s.overview, s.pack_versions["dummy"]) == (D, "Overview v1.", "0.0.1")
    assert s.generator_versions == {"template": TemplateGenerator().version()}
    assert s.repo_path == str(repo.resolve())


def test_scaffold_refuses_non_empty_dir(tmp_path, cat):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "keep.txt").write_text("x", encoding="utf-8")
    m = manifest_with(ci("w1", colour="blue"), shared={"test.owner": "pat"})
    with pytest.raises(ScaffoldError, match="not empty"):
        scaffold(m, cat, repo, GENS, D)
    assert list(repo.iterdir()) == [repo / "keep.txt"] and m.scaffold is None


def test_scaffold_accepts_existing_empty_dir(tmp_path, cat):
    repo = tmp_path / "repo"
    repo.mkdir()
    scaffold(manifest_with(ci("w1", colour="blue"), shared={"test.owner": "pat"}), cat, repo, GENS, D)
    assert current_branch(repo) == "main"


def test_scaffold_refuses_with_blockers(tmp_path, cat):
    m = manifest_with(ci("w1", colour="blue"), shared={"test.owner": "pat"})
    m.assumptions = [Assumption(id="A-001", statement="open one")]
    with pytest.raises(ScaffoldError, match="A-001"):
        scaffold(m, cat, tmp_path / "repo", GENS, D)
    assert not (tmp_path / "repo").exists()


def test_scaffold_refuses_without_components(tmp_path, cat):
    with pytest.raises(ScaffoldError, match="no components"):
        scaffold(manifest_with(), cat, tmp_path / "repo", GENS, D)


def test_scaffold_failure_leaves_no_repo(tmp_path, cat):
    m = manifest_with(ci("x1", "gone.thing"))
    with pytest.raises(ScaffoldError):
        scaffold(m, cat, tmp_path / "repo", GENS, D)
    assert not (tmp_path / "repo").exists() and m.scaffold is None


def test_update_adds_component_and_keeps_hand_edit(scaffolded, cat):
    m, repo = scaffolded
    edit_and_commit(repo, "NOTES.md", "team notes")
    m.components.append(ci("w2", colour="red"))
    assert plan_update(m).added == ["w2"]
    res = apply_update(m, cat, GENS, D2)
    assert (res.branch, res.conflicts, res.removed) == ("trellis/update-2026-11-11", [], [])
    assert current_branch(repo) == res.branch
    assert (repo / "widgets/w2/README.md").exists()
    assert (repo / "NOTES.md").read_text(encoding="utf-8") == "team notes"
    assert "Overview v1." in (repo / "docs/architecture.md").read_text(encoding="utf-8")
    assert git(repo, "status", "--porcelain") == ""
    assert plan_update(m).empty and m.scaffold.generated_on == D2


def test_update_surfaces_conflict(scaffolded, cat):
    m, repo = scaffolded
    edit_and_commit(repo, "widgets/w1/README.md", "# Team rewrote this\n\nColour: green\n")
    m.component("w1").answers["colour"] = "red"
    res = apply_update(m, cat, GENS, D2)
    assert res.conflicts == ["widgets/w1/README.md"]
    assert "<<<<<<<" in (repo / "widgets/w1/README.md").read_text(encoding="utf-8")


def test_update_removed_component_reported(scaffolded, cat):
    m, repo = scaffolded
    m.components = [ci("w2", colour="red")]
    res = apply_update(m, cat, GENS, D2)
    assert res.removed == ["w1"] and res.conflicts == []
    assert not (repo / "widgets/w1").exists() and (repo / "widgets/w2/README.md").exists()


def test_update_refuses_dirty_tree(scaffolded, cat):
    m, repo = scaffolded
    (repo / "scratch.txt").write_text("wip", encoding="utf-8")
    m.components.append(ci("w2", colour="red"))
    with pytest.raises(ScaffoldError, match="uncommitted"):
        apply_update(m, cat, GENS, D2)
    assert current_branch(repo) == "main" and branches(repo) == {"main", BASELINE}


def test_update_refuses_on_baseline_branch(scaffolded, cat):
    m, repo = scaffolded
    git(repo, "checkout", BASELINE)
    m.components.append(ci("w2", colour="red"))
    with pytest.raises(ScaffoldError, match=BASELINE):
        apply_update(m, cat, GENS, D2)


def test_update_refuses_when_nothing_changed(scaffolded, cat):
    m, _ = scaffolded
    with pytest.raises(ScaffoldError, match="Nothing"):
        apply_update(m, cat, GENS, D2)


def test_update_refuses_with_blockers(scaffolded, cat):
    m, _ = scaffolded
    m.components.append(ci("w2", colour="red"))
    m.assumptions = [Assumption(id="A-001", statement="open one")]
    with pytest.raises(ScaffoldError, match="A-001"):
        apply_update(m, cat, GENS, D2)


def test_plan_update_without_scaffold():
    with pytest.raises(ScaffoldError, match="scaffold"):
        plan_update(manifest_with(ci("w1")))


def test_second_update_same_day_gets_suffix(scaffolded, cat):
    m, repo = scaffolded
    m.components.append(ci("w2", colour="red"))
    first = apply_update(m, cat, GENS, D2)
    m.components.append(ci("w3", colour="red"))
    second = apply_update(m, cat, GENS, D2)
    assert second.branch == first.branch + "-2"
    assert (repo / "widgets/w3/README.md").exists() and (repo / "widgets/w2/README.md").exists()


def test_update_when_repo_is_missing(scaffolded, cat, tmp_path):
    m, _ = scaffolded
    m.scaffold.repo_path = str(tmp_path / "moved-away")
    m.components.append(ci("w2", colour="red"))
    with pytest.raises(ScaffoldError, match="moved-away"):
        apply_update(m, cat, GENS, D2)
