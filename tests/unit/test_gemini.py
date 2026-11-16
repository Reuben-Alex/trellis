import json
from types import SimpleNamespace

import docx
import pytest
from helpers import SRC, comp, manifest_with, write_pack

from trellis.catalogue import load_catalogue
from trellis.gemini import GeminiLLM, LLMConfigError
from trellis.llm import LLM, LLMError
from trellis.manifest import add_requirement


class StubClient:
    def __init__(self, *responses: str):
        self.responses = list(responses)
        self.calls = []
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, model, contents, config=None):
        self.calls.append({"model": model, "contents": contents, "config": config})
        return SimpleNamespace(text=self.responses.pop(0))

    def text(self, i=-1) -> str:
        return "\n".join(c for c in self.calls[i]["contents"] if isinstance(c, str))


def llm(*responses: str):
    client = StubClient(*responses)
    return GeminiLLM(client=client, model="test-model"), client


def test_satisfies_protocol():
    assert isinstance(llm()[0], LLM)


def test_missing_model_env_raises(monkeypatch):
    monkeypatch.delenv("TRELLIS_MODEL", raising=False)
    with pytest.raises(LLMConfigError, match="TRELLIS_MODEL"):
        GeminiLLM(client=StubClient())


def test_missing_project_env_raises(monkeypatch):
    monkeypatch.setenv("TRELLIS_MODEL", "m")
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    with pytest.raises(LLMConfigError, match="GOOGLE_CLOUD_PROJECT"):
        GeminiLLM()


def test_extract_parses_structured_json(tmp_path):
    doc = tmp_path / "sow.txt"
    doc.write_text("The assistant must search SharePoint.", encoding="utf-8")
    g, client = llm(json.dumps({"items": [{"text": "Search SharePoint", "location": "s.1"}]}))
    drafts = g.extract_requirements(doc)
    assert [(d.text, d.location) for d in drafts] == [("Search SharePoint", "s.1")]
    assert "must search SharePoint" in client.text()
    assert client.calls[0]["model"] == "test-model"
    assert client.calls[0]["config"]["response_mime_type"] == "application/json"


def test_invalid_json_retried_once_then_raises(tmp_path):
    doc = tmp_path / "sow.txt"
    doc.write_text("x", encoding="utf-8")
    g, client = llm("not json", "still not json")
    with pytest.raises(LLMError):
        g.extract_requirements(doc)
    assert len(client.calls) == 2


def test_invalid_then_valid_succeeds(tmp_path):
    doc = tmp_path / "sow.txt"
    doc.write_text("x", encoding="utf-8")
    g, client = llm("garbage", json.dumps({"items": []}))
    assert g.extract_requirements(doc) == []


def test_empty_response_text_is_an_error_not_a_crash(tmp_path):
    doc = tmp_path / "sow.txt"
    doc.write_text("x", encoding="utf-8")
    g, client = llm(None, None)
    with pytest.raises(LLMError):
        g.extract_requirements(doc)


def test_docx_text_extraction(tmp_path):
    path = tmp_path / "sow.docx"
    d = docx.Document()
    d.add_paragraph("Paragraph requirement about Jira.")
    table = d.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Region"
    table.cell(0, 1).text = "europe-west1"
    d.save(path)
    g, client = llm(json.dumps({"items": []}))
    g.extract_requirements(path)
    assert "Paragraph requirement about Jira." in client.text()
    assert "europe-west1" in client.text()


def test_pdf_sent_as_bytes_part(tmp_path):
    path = tmp_path / "sow.pdf"
    path.write_bytes(b"%PDF-1.4 fake")
    g, client = llm(json.dumps({"items": []}))
    g.extract_requirements(path)
    parts = [c for c in client.calls[0]["contents"] if not isinstance(c, str)]
    assert len(parts) == 1 and parts[0].inline_data.mime_type == "application/pdf"


def test_unsupported_suffix(tmp_path):
    path = tmp_path / "sow.xlsx"
    path.write_bytes(b"x")
    g, client = llm()
    with pytest.raises(LLMError, match="Unsupported document type"):
        g.extract_requirements(path)
    assert client.calls == []


def test_map_prompt_lists_component_ids(tmp_path):
    write_pack(tmp_path, "p", [comp("p.search", signals=["intranet search"], route="ge-native")])
    cat = load_catalogue(extra_paths=[tmp_path])
    m = manifest_with()
    add_requirement(m, "Search the intranet", SRC)
    payload = {"items": [{"requirement_ids": ["R-001"], "catalogue_id": "p.search", "instance_name": "search", "rationale": "fits", "assumptions": ["Licences exist"]}]}
    g, client = llm(json.dumps(payload))
    proposals = g.map_requirements(m.requirements, cat.components())
    assert proposals[0].assumptions == ["Licences exist"]
    assert "p.search" in client.text() and "intranet search" in client.text() and "R-001" in client.text()


def test_compare_includes_existing_ids(tmp_path):
    m = manifest_with()
    add_requirement(m, "Search SharePoint", SRC)
    payload = {"items": [{"kind": "changed", "text": "Federated only", "location": "n.1", "replaces": "R-001"}]}
    g, client = llm(json.dumps(payload))
    from trellis.llm import RequirementDraft

    changes = g.compare_requirements(m.requirements, [RequirementDraft(text="Federated only", location="n.1")])
    assert changes[0].replaces == "R-001" and "R-001" in client.text()


def test_answer_and_prose_return_text(tmp_path):
    m = manifest_with()
    add_requirement(m, "Search SharePoint", SRC)
    doc = tmp_path / "sow.txt"
    doc.write_text("Body of the SOW.", encoding="utf-8")
    g, client = llm("An answer.", "Some prose.")
    assert g.answer_question("Which regions?", m, [doc, tmp_path / "missing.txt"]) == "An answer."
    assert "Which regions?" in client.text(0) and "Body of the SOW." in client.text(0)
    assert g.draft_prose("architecture-overview", m) == "Some prose."
    assert "Search SharePoint" in client.text(1)


def test_read_stage_parses_reading_and_sends_the_page():
    g, client = llm(json.dumps({"value": "preview", "evidence": "This feature is in Preview."}))
    reading = g.read_stage("Beta connector", "Connects Beta.", "Beta connector. This feature is in Preview.")
    assert (reading.value, reading.evidence) == ("preview", "This feature is in Preview.")
    assert "Beta connector" in client.text() and "This feature is in Preview." in client.text()
    assert "copied character for character" in client.text()


def test_read_stage_rejects_values_outside_the_allowed_set():
    g, client = llm(json.dumps({"value": "beta", "evidence": "x"}), json.dumps({"value": "beta", "evidence": "x"}))
    with pytest.raises(LLMError):
        g.read_stage("Beta", "d", "page")
    assert len(client.calls) == 2
