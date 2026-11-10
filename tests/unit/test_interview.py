import pytest
from helpers import D, SRC, ci, comp, dummy_catalogue, manifest_with, write_pack

from trellis.catalogue import load_catalogue
from trellis.interview import (
    InterviewError,
    apply_answer,
    apply_mapping,
    clear_answers,
    pending_questions,
    reopen_assumptions,
    resolve_assumption,
    sort_proposals,
    unmapped_requirements,
    validate_proposal,
)
from trellis.llm import MappingProposal
from trellis.manifest import Assumption, add_requirement


def proposal(**kw) -> MappingProposal:
    base = dict(requirement_ids=["R-001"], catalogue_id="dummy.widget", instance_name="w1", rationale="fits")
    return MappingProposal(**{**base, **kw})


def with_req(*components):
    m = manifest_with(*components)
    add_requirement(m, "need a widget", SRC)
    return m


def test_shared_question_asked_once():
    m = manifest_with(ci("w1"), ci("w2"))
    qs = pending_questions(m, dummy_catalogue())
    assert [(q.instance.instance_name, q.question.id) for q in qs] == [("w1", "colour"), ("w1", "owner"), ("w2", "colour")]
    assert [q.is_shared for q in qs] == [False, True, False]


def test_apply_answer_writes_shared_and_instance():
    cat = dummy_catalogue()
    m = manifest_with(ci("w1"))
    colour, owner = pending_questions(m, cat)
    apply_answer(m, colour, "blue")
    apply_answer(m, owner, "pat")
    assert m.component("w1").answers == {"colour": "blue"}
    assert m.shared_answers == {"test.owner": "pat"}
    assert pending_questions(m, cat) == []


def test_invalid_choice_rejected():
    m = manifest_with(ci("w1"))
    colour = pending_questions(m, dummy_catalogue())[0]
    with pytest.raises(InterviewError, match="red, blue"):
        apply_answer(m, colour, "green")
    assert m.component("w1").answers == {}


def test_empty_answer_uses_default(tmp_path):
    q = {"id": "region", "text": "Region?", "type": "text", "default": "us-central1"}
    write_pack(tmp_path, "p", [comp("p.a", questions=[q])])
    cat = load_catalogue(extra_paths=[tmp_path])
    m = manifest_with(ci("a1", "p.a"))
    apply_answer(m, pending_questions(m, cat)[0], "  ")
    assert m.component("a1").answers == {"region": "us-central1"}


def test_instance_of_unknown_component_has_no_questions():
    assert pending_questions(manifest_with(ci("x", "gone.thing")), dummy_catalogue()) == []


@pytest.mark.parametrize("name", ["../evil", "A", "has space", "x" * 41, "a/b", "", "a\\b", "1abc"])
def test_unsafe_instance_name_rejected(name):
    assert validate_proposal(with_req(), dummy_catalogue(), proposal(instance_name=name)) is not None


def test_valid_proposal_accepted():
    assert validate_proposal(with_req(), dummy_catalogue(), proposal()) is None


def test_unknown_catalogue_id_and_unknown_requirement_rejected():
    cat = dummy_catalogue()
    assert "catalogue" in validate_proposal(with_req(), cat, proposal(catalogue_id="nope.thing"))
    assert "R-999" in validate_proposal(with_req(), cat, proposal(requirement_ids=["R-999"]))
    assert validate_proposal(with_req(), cat, proposal(requirement_ids=[])) is not None


def test_duplicate_instance_name_rejected():
    assert "already" in validate_proposal(with_req(ci("w1")), dummy_catalogue(), proposal())


def test_sort_proposals_follows_route_order(tmp_path):
    write_pack(
        tmp_path,
        "p",
        [comp("p.native", route="ge-native"), comp("p.vendor", route="vendor-mcp"), comp("p.gcp", route="gcp-mcp")],
    )
    cat = load_catalogue(extra_paths=[tmp_path])
    ps = [proposal(catalogue_id=c, instance_name=c[2:]) for c in ("p.native", "p.vendor", "p.gcp")]
    assert [p.catalogue_id for p in sort_proposals(ps, cat)] == ["p.gcp", "p.vendor", "p.native"]


def test_apply_mapping_creates_blocking_assumptions_and_route_decision():
    m = with_req()
    alt = proposal(catalogue_id="dummy.other", instance_name="o1")
    inst = apply_mapping(m, proposal(assumptions=["Client owns the widget"]), D, alternatives=[alt])
    assert m.component("w1") is inst and inst.requirement_ids == ["R-001"]
    a = m.assumptions[0]
    assert (a.id, a.status, a.blocking, a.related_ids) == ("A-001", "open", True, ["R-001", "w1"])
    d = m.decisions[0]
    assert d.choice == "dummy.widget" and "dummy.other" in d.rationale and "R-001" in d.topic


def test_apply_mapping_without_alternatives_records_no_decision():
    m = with_req()
    apply_mapping(m, proposal(), D)
    assert m.decisions == []


def test_reopen_assumptions_resets_confirmed():
    m = manifest_with()
    m.assumptions = [
        Assumption(id="A-001", statement="s", related_ids=["R-001"]),
        Assumption(id="A-002", statement="s", related_ids=["R-002"]),
    ]
    resolve_assumption(m, "A-001", "confirmed", "pat", D)
    resolve_assumption(m, "A-002", "confirmed", "pat", D)
    assert (m.assumptions[0].confirmed_by, m.assumptions[0].confirmed_on) == ("pat", D)
    changed = reopen_assumptions(m, "R-001")
    assert [a.id for a in changed] == ["A-001"]
    assert (m.assumptions[0].status, m.assumptions[0].confirmed_by) == ("open", None)
    assert m.assumptions[1].status == "confirmed"


def test_clear_answers_and_unmapped():
    m = with_req(ci("w1", colour="blue"))
    clear_answers(m, "w1")
    assert m.component("w1").answers == {}
    assert [r.id for r in unmapped_requirements(m)] == ["R-001"]
    m.component("w1").requirement_ids = ["R-001"]
    assert unmapped_requirements(m) == []
