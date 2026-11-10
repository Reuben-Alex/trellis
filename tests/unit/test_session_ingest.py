from pathlib import Path

from helpers import D, FIXTURES, dummy_catalogue

from trellis.interview import resolve_assumption
from trellis.io import ScriptedIO
from trellis.llm import FakeLLM, RequirementChange, RequirementDraft
from trellis.manifest import Assumption, ComponentInstance, load
from trellis.session import Session

INITIAL = FIXTURES / "sow_initial.txt"
FOLLOWUP = FIXTURES / "sow_followup.txt"


def draft(text: str, location: str = "s.1") -> RequirementDraft:
    return RequirementDraft(text=text, location=location)


def session(tmp_path, llm=None, inputs=None, opened=True) -> Session:
    s = Session(
        home=tmp_path,
        catalogue=dummy_catalogue(),
        llm=llm or FakeLLM(),
        generators={},
        io=ScriptedIO(inputs),
        today=lambda: D,
        operator="pat",
    )
    if opened:
        s.open("acme", "assistant")
    return s


TWO = {"sow_initial.txt": [draft("Search SharePoint"), draft("Query BigQuery")]}


def test_open_creates_engagement(tmp_path):
    s = session(tmp_path)
    assert (tmp_path / "acme/assistant/documents").is_dir()
    assert load(tmp_path / "acme/assistant/engagement.yaml").client == "acme"
    assert s.manifest.created == D


def test_open_loads_existing(tmp_path):
    session(tmp_path, llm=FakeLLM(extractions=TWO), inputs=["all"]).cmd_ingest([INITIAL])
    again = session(tmp_path)
    assert len(again.manifest.requirements) == 2


def test_first_ingest_accept_all(tmp_path):
    s = session(tmp_path, llm=FakeLLM(extractions=TWO), inputs=["all"])
    s.cmd_ingest([INITIAL])
    assert [r.id for r in s.manifest.requirements] == ["R-001", "R-002"]
    assert s.manifest.requirements[0].source.document_id == "D-001"
    assert (tmp_path / "acme/assistant/documents/sow_initial.txt").exists()
    assert load(tmp_path / "acme/assistant/engagement.yaml").requirements[1].text == "Query BigQuery"


def test_accept_none_keeps_document_but_no_requirements(tmp_path):
    s = session(tmp_path, llm=FakeLLM(extractions=TWO), inputs=["none"])
    s.cmd_ingest([INITIAL])
    assert s.manifest.requirements == [] and len(s.manifest.documents) == 1


def test_review_edit_and_reject(tmp_path):
    s = session(tmp_path, llm=FakeLLM(extractions=TWO), inputs=["review", "edit", "Search SharePoint Online", "reject"])
    s.cmd_ingest([INITIAL])
    assert [r.text for r in s.manifest.requirements] == ["Search SharePoint Online"]


def test_same_file_twice_is_ignored(tmp_path):
    s = session(tmp_path, llm=FakeLLM(extractions=TWO), inputs=["all"])
    s.cmd_ingest([INITIAL])
    s.cmd_ingest([INITIAL])
    assert "Already ingested: sow_initial.txt" in s.io.output
    assert len(s.manifest.documents) == 1 and len(s.manifest.requirements) == 2


def test_zero_requirements_message(tmp_path):
    s = session(tmp_path)
    s.cmd_ingest([INITIAL])
    assert "No requirements found in sow_initial.txt" in s.io.output
    assert s.manifest.requirements == []
    assert load(tmp_path / "acme/assistant/engagement.yaml").documents[0].filename == "sow_initial.txt"


def test_missing_file_reports_and_continues(tmp_path):
    s = session(tmp_path, llm=FakeLLM(extractions=TWO), inputs=["all"])
    s.cmd_ingest([tmp_path / "nope.pdf", INITIAL])
    assert "nope.pdf" in s.io.output and len(s.manifest.requirements) == 2


def test_extraction_failure_is_shown_and_document_not_recorded(tmp_path):
    class Failing(FakeLLM):
        def extract_requirements(self, document):
            raise RuntimeError("model unavailable")

    s = session(tmp_path, llm=Failing())
    s.cmd_ingest([INITIAL])
    assert "model unavailable" in s.io.output
    assert s.manifest.documents == []
    s.llm = FakeLLM(extractions=TWO)
    s.io.inputs = ["all"]
    s.cmd_ingest([INITIAL])
    assert len(s.manifest.requirements) == 2


def followup_session(tmp_path, changes, inputs):
    s = session(tmp_path, llm=FakeLLM(extractions=TWO), inputs=["all"])
    s.cmd_ingest([INITIAL])
    s.manifest.components.append(
        ComponentInstance(catalogue_id="dummy.widget", instance_name="sp", answers={"colour": "blue"}, requirement_ids=["R-001"])
    )
    s.manifest.assumptions.append(Assumption(id="A-001", statement="Ingestion is allowed", related_ids=["R-001", "sp"]))
    resolve_assumption(s.manifest, "A-001", "confirmed", "pat", D)
    s.llm = FakeLLM(extractions={"sow_followup.txt": [draft("x")]}, changes=changes)
    s.io.inputs = list(inputs)
    s.cmd_ingest([FOLLOWUP])
    return s


def test_followup_supersedes_relinks_and_reopens(tmp_path):
    changes = [
        RequirementChange(kind="changed", text="Federated SharePoint search only", location="n.2", replaces="R-001"),
        RequirementChange(kind="added", text="Use Jira", location="n.1"),
    ]
    s = followup_session(tmp_path, changes, ["apply", "yes", "apply"])
    assert s.manifest.requirements[0].status == "superseded"
    assert s.manifest.requirements[0].superseded_by == "R-003"
    assert s.manifest.component("sp").requirement_ids == ["R-003"]
    assert s.manifest.component("sp").answers == {}
    assert s.manifest.assumptions[0].status == "open"
    assert [r.text for r in s.manifest.active_requirements()] == ["Query BigQuery", "Federated SharePoint search only", "Use Jira"]
    assert s.manifest.requirements[2].source.document_id == "D-002"
    saved = load(tmp_path / "acme/assistant/engagement.yaml")
    assert saved.component("sp").requirement_ids == ["R-003"]


def test_followup_keep_answers_and_skip(tmp_path):
    changes = [
        RequirementChange(kind="contradicted", text="Federated only", location="n.2", replaces="R-001"),
        RequirementChange(kind="added", text="Use Jira", location="n.1"),
    ]
    s = followup_session(tmp_path, changes, ["apply", "no", "skip"])
    assert s.manifest.component("sp").answers == {"colour": "blue"}
    assert len(s.manifest.requirements) == 3


def test_change_with_unknown_replaces_is_added(tmp_path):
    changes = [RequirementChange(kind="changed", text="Something new", location="n.1", replaces="R-999")]
    s = followup_session(tmp_path, changes, ["apply"])
    assert [r.status for r in s.manifest.requirements] == ["active", "active", "active"]


def test_followup_with_no_changes(tmp_path):
    s = followup_session(tmp_path, [], [])
    assert "No changes" in s.io.output and len(s.manifest.requirements) == 2


def test_dispatch_handles_quoted_windows_path(tmp_path):
    s = session(tmp_path)
    seen = []
    s.cmd_ingest = lambda files: seen.extend(files)
    assert s.dispatch('/ingest "C:\\Some Dir\\sow.pdf" plain.txt') is True
    assert seen == [Path("C:\\Some Dir\\sow.pdf"), Path("plain.txt")]


def test_dispatch_quit_unknown_and_blank(tmp_path):
    s = session(tmp_path)
    assert s.dispatch("") is True
    assert s.dispatch("/nonsense") is True
    assert "/ingest" in s.io.output and "/status" in s.io.output
    assert s.dispatch("/quit") is False


def test_ingest_without_files_shows_usage(tmp_path):
    s = session(tmp_path)
    s.dispatch("/ingest")
    assert "Usage: /ingest" in s.io.output


def test_command_before_open(tmp_path):
    s = session(tmp_path, opened=False)
    s.dispatch("/status")
    assert "Open an engagement first." in s.io.output


def test_invalid_engagement_name_rejected(tmp_path):
    s = session(tmp_path, opened=False)
    s.open("../evil", "x")
    assert s.manifest is None and list(tmp_path.iterdir()) == []
    assert "lowercase" in s.io.output


def test_corrupt_manifest_is_reported_not_overwritten(tmp_path):
    path = tmp_path / "acme/assistant/engagement.yaml"
    path.parent.mkdir(parents=True)
    path.write_text("client: [unclosed", encoding="utf-8")
    s = session(tmp_path, opened=False)
    s.open("acme", "assistant")
    assert s.manifest is None and "engagement.yaml" in s.io.output
    assert path.read_text(encoding="utf-8") == "client: [unclosed"


def test_status_suggests_next_step(tmp_path):
    s = session(tmp_path, llm=FakeLLM(extractions=TWO), inputs=["all"])
    s.cmd_status()
    assert "/ingest" in s.io.shown[-1]
    s.cmd_ingest([INITIAL])
    s.cmd_status()
    assert "/assess" in s.io.shown[-1] and "Requirements: 2" in s.io.shown[-1]
