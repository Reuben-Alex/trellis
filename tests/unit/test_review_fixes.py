"""Regression tests for the findings of the whole-branch review."""

import subprocess

import pytest
from helpers import D, FIXTURES, SRC, ci, comp, dummy_catalogue, manifest_with, write_pack

from trellis import proc
from trellis.catalogue import load_catalogue
from trellis.generators.template import TemplateGenerator
from trellis.interview import InterviewError, apply_answer, pending_questions, remove_component, withdraw_requirement
from trellis.io import ScriptedIO
from trellis.llm import FakeLLM, MappingProposal, RequirementDraft
from trellis.manifest import Assumption, add_requirement, diff_snapshots, supersede_requirement
from trellis.rules import run_rules
from trellis.session import Session
from trellis.update import ScaffoldError, apply_update, plan_update, scaffold, scaffold_blockers

GENS = {"template": TemplateGenerator()}
INITIAL = FIXTURES / "sow_initial.txt"
OWNER = {"test.owner": "pat"}


def session(tmp_path, llm=None, inputs=None) -> Session:
    s = Session(
        home=tmp_path / "home", catalogue=dummy_catalogue(), llm=llm or FakeLLM(), generators=GENS,
        io=ScriptedIO(inputs), today=lambda: D, operator="pat",
    )  # fmt: skip
    s.open("acme", "assistant")
    return s


# 1. Unexpected exceptions must not end the session ---------------------------------------------


def test_run_shows_unexpected_errors_and_continues(tmp_path):
    s = session(tmp_path, inputs=["/status", "/status", "/quit"])
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("disk on fire")

    s.cmd_status = flaky
    s.run()
    assert len(calls) == 2
    assert any("disk on fire" in text for text in s.io.shown)


def test_scaffold_under_a_file_is_reported_not_raised(tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    m = manifest_with(ci("w1", colour="blue"), shared=OWNER)
    with pytest.raises(ScaffoldError):
        scaffold(m, dummy_catalogue(), blocker / "repo", GENS, D)
    assert m.scaffold is None and blocker.read_text(encoding="utf-8") == "x"


# 2. A failed scaffold must leave the target reusable ---------------------------------------------


def failing_git(monkeypatch, subcommand):
    real = proc.run

    def fake(args, cwd=None, env=None):
        if args[:2] == ["git", subcommand]:
            raise subprocess.CalledProcessError(1, args, output="", stderr=f"{subcommand} refused")
        return real(args, cwd=cwd, env=env)

    monkeypatch.setattr(proc, "run", fake)


def test_git_failure_after_generation_removes_new_repo(tmp_path, monkeypatch):
    failing_git(monkeypatch, "commit")
    m = manifest_with(ci("w1", colour="blue"), shared=OWNER)
    with pytest.raises(ScaffoldError, match="commit refused"):
        scaffold(m, dummy_catalogue(), tmp_path / "repo", GENS, D)
    assert not (tmp_path / "repo").exists() and m.scaffold is None


def test_git_failure_empties_preexisting_directory_so_retry_works(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    m = manifest_with(ci("w1", colour="blue"), shared=OWNER)
    with monkeypatch.context() as patch:
        failing_git(patch, "commit")
        with pytest.raises(ScaffoldError):
            scaffold(m, dummy_catalogue(), repo, GENS, D)
    assert repo.is_dir() and list(repo.iterdir()) == []
    scaffold(m, dummy_catalogue(), repo, GENS, D)
    assert m.scaffold is not None


def test_missing_git_identity_is_caught_before_generating(tmp_path, monkeypatch):
    failing_git(monkeypatch, "var")
    m = manifest_with(ci("w1", colour="blue"), shared=OWNER)
    with pytest.raises(ScaffoldError, match="user.name"):
        scaffold(m, dummy_catalogue(), tmp_path / "repo", GENS, D)
    assert not (tmp_path / "repo").exists()


def test_generation_failure_during_update_leaves_baseline_and_snapshot_untouched(tmp_path):
    from helpers import current_branch, git

    cat = dummy_catalogue()
    m = manifest_with(ci("w1", colour="blue"), shared=OWNER)
    repo = tmp_path / "repo"
    scaffold(m, cat, repo, GENS, D)
    baseline_before = git(repo, "rev-parse", "trellis/baseline")
    m.components.append(ci("x1", "gone.thing"))
    with pytest.raises(ScaffoldError):
        apply_update(m, cat, GENS, D)
    assert git(repo, "rev-parse", "trellis/baseline") == baseline_before
    assert current_branch(repo) == "main" and git(repo, "status", "--porcelain") == ""
    assert [c.instance_name for c in m.scaffold.snapshot.components] == ["w1"]
    assert "trellis-baseline" not in git(repo, "worktree", "list")


# 3. Unanswered questions block scaffold and update ----------------------------------------------


def test_pending_questions_are_blockers(tmp_path):
    cat = dummy_catalogue()
    m = manifest_with(ci("w1"))
    lines = scaffold_blockers(m, cat)
    assert any("w1.colour" in line for line in lines) and any("test.owner" in line for line in lines)
    with pytest.raises(ScaffoldError, match="w1.colour"):
        scaffold(m, cat, tmp_path / "repo", GENS, D)
    assert not (tmp_path / "repo").exists()
    assert scaffold_blockers(manifest_with(ci("w1", colour="blue"), shared=OWNER), cat) == []


def test_update_refuses_with_pending_questions(tmp_path):
    cat = dummy_catalogue()
    m = manifest_with(ci("w1", colour="blue"), shared=OWNER)
    scaffold(m, cat, tmp_path / "repo", GENS, D)
    m.components.append(ci("w2"))
    with pytest.raises(ScaffoldError, match="w2.colour"):
        apply_update(m, cat, GENS, D)


# 4. A document whose requirements were never accepted can be ingested again ----------------------


def test_reingest_after_declining_requirements(tmp_path):
    llm = FakeLLM(extractions={"sow_initial.txt": [RequirementDraft(text="Need a widget", location="1")]})
    s = session(tmp_path, llm=llm, inputs=["none", "all"])
    s.cmd_ingest([INITIAL])
    assert s.manifest.requirements == []
    s.cmd_ingest([INITIAL])
    assert [r.text for r in s.manifest.requirements] == ["Need a widget"]
    assert len(s.manifest.documents) == 1 and s.manifest.requirements[0].source.document_id == "D-001"
    s.cmd_ingest([INITIAL])
    assert "Already ingested" in s.io.shown[-1]


# 5. Answers that name another component must name a real one -----------------------------------


@pytest.fixture
def linked(tmp_path):
    agent_q = {"id": "agent", "text": "Which agent?", "type": "instance", "instance_of": "p.agent"}
    write_pack(tmp_path / "packs", "p", [comp("p.agent-a"), comp("p.tool", questions=[agent_q])])
    return load_catalogue(extra_paths=[tmp_path / "packs"])


def test_instance_question_accepts_only_existing_instances(linked):
    m = manifest_with(ci("helpdesk", "p.agent-a"), ci("bq", "p.tool"))
    pq = pending_questions(m, linked)[0]
    for bad in ("Helpdesk", 'help desk"; echo $(whoami) #', "bq", ""):
        with pytest.raises(InterviewError):
            apply_answer(m, pq, bad)
    apply_answer(m, pq, "helpdesk")
    assert m.component("bq").answers == {"agent": "helpdesk"}


def test_session_offers_instances_as_choices_and_skips_when_none_exist(tmp_path, linked):
    llm = FakeLLM(
        extractions={"sow_initial.txt": [RequirementDraft(text="Tool", location="1"), RequirementDraft(text="Agent", location="2")]},
        mappings=[
            MappingProposal(requirement_ids=["R-001"], catalogue_id="p.tool", instance_name="bq", rationale="r"),
        ],
    )
    s = Session(home=tmp_path / "home", catalogue=linked, llm=llm, generators=GENS, io=ScriptedIO(["all", "accept"]), today=lambda: D)
    s.open("acme", "assistant")
    s.cmd_ingest([INITIAL])
    s.cmd_assess()  # no agent exists: the question is skipped with a note, not asked forever
    assert s.manifest.component("bq").answers == {}
    assert any("no component it can refer to" in text for text in s.io.shown)
    assert any("bq.agent" in line for line in scaffold_blockers(s.manifest, linked))

    s.llm = FakeLLM(mappings=[MappingProposal(requirement_ids=["R-002"], catalogue_id="p.agent-a", instance_name="helpdesk", rationale="r")])
    s.io.inputs = ["accept", "helpdesk"]
    s.cmd_assess()
    assert s.manifest.component("bq").answers == {"agent": "helpdesk"}


def test_dangling_agent_reference_is_a_blocker():
    cat = load_catalogue()
    m = manifest_with(ci("a", "agentic.adk-agent-runtime"), ci("bq", "agentic.tool.gcp-mcp.bigquery", agent="ghost"))
    risk = next(r for r in run_rules(m, cat, D) if r.rule_id == "agentic.registration-target-missing")
    assert risk.severity == "blocker"


def test_builtin_agent_questions_are_instance_questions():
    cat = load_catalogue()
    for cid in ("agentic.tool.gcp-mcp.bigquery", "agentic.ge-agent-registration", "agentic.integration-connector.sap"):
        q = next(q for q in cat.get(cid).questions if q.id == "agent")
        assert (q.type, q.instance_of) == ("instance", "agentic.adk-agent"), cid


# 6. Components can be removed and requirements withdrawn ----------------------------------------


def test_remove_component_and_withdraw_requirement():
    m = manifest_with(ci("w1", reqs=["R-001"]), ci("w2", reqs=["R-001", "R-002"], agent="w1"))
    add_requirement(m, "one", SRC)
    add_requirement(m, "two", SRC)
    m.assumptions = [Assumption(id="A-001", statement="s", related_ids=["R-001", "w1"])]
    remove_component(m, "w1")
    assert [c.instance_name for c in m.components] == ["w2"]
    assert m.assumptions[0].related_ids == ["R-001"]
    assert m.component("w2").answers == {}  # its reference to w1 is cleared so it is asked again
    withdraw_requirement(m, "R-002")
    assert m.requirements[1].status == "withdrawn" and m.component("w2").requirement_ids == ["R-001"]
    with pytest.raises(InterviewError):
        remove_component(m, "nope")
    with pytest.raises(InterviewError):
        withdraw_requirement(m, "R-999")


def test_session_remove_and_withdraw_commands(tmp_path):
    llm = FakeLLM(
        extractions={"sow_initial.txt": [RequirementDraft(text="Need a widget", location="1")]},
        mappings=[MappingProposal(requirement_ids=["R-001"], catalogue_id="dummy.widget", instance_name="w1", rationale="r")],
    )
    s = session(tmp_path, llm=llm, inputs=["all", "accept", "blue", "pat"])
    s.cmd_ingest([INITIAL])
    s.cmd_assess()
    s.dispatch("/remove w1")
    assert s.manifest.components == []
    assert [r.evidence for r in s.manifest.risks if r.rule_id == "core.unmapped-requirement"] == ["R-001"]
    s.dispatch("/withdraw R-001")
    assert s.manifest.requirements[0].status == "withdrawn"
    assert not [r for r in s.manifest.risks if r.rule_id == "core.unmapped-requirement"]
    s.dispatch("/remove nope")
    assert "nope" in s.io.shown[-1]
    from trellis.manifest import load

    assert load(tmp_path / "home/acme/assistant/engagement.yaml").requirements[0].status == "withdrawn"


# 7. Requirement-only changes still count as something to update --------------------------------


def test_requirement_changes_make_the_update_non_empty(tmp_path):
    cat = dummy_catalogue()
    m = manifest_with(ci("w1", colour="blue"), shared=OWNER)
    r = add_requirement(m, "Need a widget", SRC)
    m.components[0].requirement_ids = [r.id]
    repo = tmp_path / "repo"
    scaffold(m, cat, repo, GENS, D)
    assert plan_update(m).empty
    new = supersede_requirement(m, r.id, "Need a blue widget", SRC)
    m.components[0].requirement_ids = [new.id]
    diff = plan_update(m)
    assert diff.docs_changed and not diff.empty and diff.changed == []
    apply_update(m, cat, GENS, D)
    assert "Need a blue widget" in (repo / "docs/traceability.md").read_text(encoding="utf-8")
    assert plan_update(m).empty


def test_snapshots_without_hash_compare_equal():
    from trellis.manifest import Snapshot

    assert diff_snapshots(Snapshot(), Snapshot()).empty


# Upgraded minor: model-drafted overview needs the operator's confirmation -----------------------


def scaffold_session(tmp_path, verdict):
    llm = FakeLLM(
        extractions={"sow_initial.txt": [RequirementDraft(text="Need a widget", location="1")]},
        mappings=[MappingProposal(requirement_ids=["R-001"], catalogue_id="dummy.widget", instance_name="w1", rationale="r")],
    )
    s = session(tmp_path, llm=llm, inputs=["all", "accept", "blue", "pat", verdict])
    s.cmd_ingest([INITIAL])
    s.cmd_assess()
    s.cmd_scaffold(tmp_path / "repo")
    return s


def test_overview_is_shown_and_kept_when_accepted(tmp_path):
    s = scaffold_session(tmp_path, "accept")
    assert any("fake prose [architecture-overview]" in text for text in s.io.shown)
    assert "fake prose" in (tmp_path / "repo/docs/architecture.md").read_text(encoding="utf-8")


def test_overview_is_left_out_when_skipped(tmp_path):
    s = scaffold_session(tmp_path, "skip")
    assert "fake prose" not in (tmp_path / "repo/docs/architecture.md").read_text(encoding="utf-8")
    assert s.manifest.scaffold.overview == ""
