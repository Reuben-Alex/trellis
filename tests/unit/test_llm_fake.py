from pathlib import Path

from helpers import manifest_with

from trellis.llm import LLM, FakeLLM, MappingProposal, RequirementChange, RequirementDraft


def test_fake_satisfies_protocol():
    assert isinstance(FakeLLM(), LLM)


def test_fake_returns_canned_data_and_records_calls():
    draft = RequirementDraft(text="Search SharePoint", location="p.2")
    change = RequirementChange(kind="added", text="Add Jira", location="p.1")
    proposal = MappingProposal(requirement_ids=["R-001"], catalogue_id="dummy.widget", instance_name="w1", rationale="r")
    llm = FakeLLM(extractions={"sow.pdf": [draft]}, changes=[change], mappings=[proposal])
    m = manifest_with()
    assert llm.extract_requirements(Path("some/dir/sow.pdf")) == [draft]
    assert llm.extract_requirements(Path("other.pdf")) == []
    assert llm.compare_requirements([], [draft]) == [change]
    assert llm.map_requirements([], []) == [proposal]
    assert llm.answer_question("q?", m, []) == "fake answer"
    assert llm.draft_prose("overview", m) == "fake prose [overview]"
    assert llm.calls == [
        "extract_requirements", "extract_requirements", "compare_requirements",
        "map_requirements", "answer_question", "draft_prose",
    ]


def test_proposal_assumptions_default_empty():
    p = MappingProposal(requirement_ids=[], catalogue_id="x", instance_name="y", rationale="")
    assert p.assumptions == []
