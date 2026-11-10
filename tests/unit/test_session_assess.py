from helpers import D, FIXTURES, comp, dummy_catalogue, write_pack

from trellis.catalogue import load_catalogue
from trellis.io import ScriptedIO
from trellis.llm import FakeLLM, MappingProposal, RequirementDraft
from trellis.session import Session

INITIAL = FIXTURES / "sow_initial.txt"


def proposal(**kw) -> MappingProposal:
    base = dict(requirement_ids=["R-001"], catalogue_id="dummy.widget", instance_name="w1", rationale="fits")
    return MappingProposal(**{**base, **kw})


def session(tmp_path, mappings, inputs, catalogue=None, drafts=("Need a widget",)) -> Session:
    llm = FakeLLM(
        extractions={"sow_initial.txt": [RequirementDraft(text=t, location="s.1") for t in drafts]}, mappings=mappings
    )
    s = Session(
        home=tmp_path, catalogue=catalogue or dummy_catalogue(), llm=llm, generators={},
        io=ScriptedIO(["all"]), today=lambda: D, operator="pat",
    )  # fmt: skip
    s.open("acme", "assistant")
    s.cmd_ingest([INITIAL])
    s.io.inputs = list(inputs)
    return s


def eng(tmp_path):
    return tmp_path / "acme" / "assistant"


def test_assess_maps_interviews_runs_rules_and_writes_file(tmp_path):
    s = session(tmp_path, [proposal(assumptions=["Client owns the widget"])], ["accept", "blue", "pat", "confirm"])
    s.cmd_assess()
    assert s.manifest.component("w1").answers == {"colour": "blue"}
    assert s.manifest.shared_answers == {"test.owner": "pat"}
    a = s.manifest.assumptions[0]
    assert (a.status, a.confirmed_by, a.confirmed_on) == ("confirmed", "pat", D)
    assert any(r.rule_id == "dummy.blue-widget" for r in s.manifest.risks)
    text = (eng(tmp_path) / "assessment.md").read_text(encoding="utf-8")
    assert "dummy.blue-widget" in text and "fake prose [assessment-summary]" in text
    assert s.io.inputs == []


def test_invalid_proposals_are_ignored_with_warning(tmp_path):
    bad = [
        proposal(catalogue_id="nope.thing"),
        proposal(instance_name="../x"),
        proposal(requirement_ids=["R-999"]),
    ]
    s = session(tmp_path, bad, [])
    s.cmd_assess()
    assert s.manifest.components == []
    assert s.io.output.count("Ignored proposal") == 3
    assert list(tmp_path.rglob("x")) == []
    assert any(r.rule_id == "core.unmapped-requirement" for r in s.manifest.risks)


def test_alternatives_offered_in_route_order_and_decision_recorded(tmp_path):
    write_pack(tmp_path / "packs", "p", [comp("p.native", route="ge-native"), comp("p.gcp", route="gcp-mcp")])
    cat = load_catalogue(extra_paths=[tmp_path / "packs"])
    props = [proposal(catalogue_id="p.native", instance_name="native"), proposal(catalogue_id="p.gcp", instance_name="gcp")]
    s = session(tmp_path / "home", props, ["p.gcp"], catalogue=cat)
    s.cmd_assess()
    shown = s.io.output
    assert shown.index("p.gcp") < shown.index("p.native")
    assert [c.instance_name for c in s.manifest.components] == ["gcp"]
    assert s.manifest.decisions[0].choice == "p.gcp" and "p.native" in s.manifest.decisions[0].rationale


def test_skip_leaves_requirement_unmapped_and_rule_reports_it(tmp_path):
    s = session(tmp_path, [proposal()], ["skip"])
    s.cmd_assess()
    assert s.manifest.components == []
    assert [r.evidence for r in s.manifest.risks if r.rule_id == "core.unmapped-requirement"] == ["R-001"]


def test_two_groups_cannot_claim_the_same_instance_name(tmp_path):
    props = [proposal(), proposal(requirement_ids=["R-002"])]
    s = session(tmp_path, props, ["accept", "blue", "pat"], drafts=("Need a widget", "Need another"))
    s.cmd_assess()
    assert len(s.manifest.components) == 1 and "already used" in s.io.output


def test_deferred_assumption_stays_open_and_blocks(tmp_path):
    s = session(tmp_path, [proposal(assumptions=["Client owns the widget"])], ["accept", "blue", "pat", "defer"])
    s.cmd_assess()
    assert s.manifest.assumptions[0].status == "open"


def test_rejected_assumption_recorded(tmp_path):
    s = session(tmp_path, [proposal(assumptions=["Client owns the widget"])], ["accept", "blue", "pat", "reject"])
    s.cmd_assess()
    assert s.manifest.assumptions[0].status == "rejected"


def test_blocker_acknowledgement_saved(tmp_path):
    from trellis.manifest import load

    s = session(tmp_path, [proposal()], ["accept", "red", "pat", "yes"])
    s.cmd_assess()
    risk = next(r for r in load(eng(tmp_path) / "engagement.yaml").risks if r.rule_id == "dummy.red-widget")
    assert risk.acknowledged is True
    assert "| yes |" in (eng(tmp_path) / "assessment.md").read_text(encoding="utf-8")


def test_blocker_not_acknowledged(tmp_path):
    s = session(tmp_path, [proposal()], ["accept", "red", "pat", "no"])
    s.cmd_assess()
    assert next(r for r in s.manifest.risks if r.rule_id == "dummy.red-widget").acknowledged is False


def test_assess_is_rerunnable_without_duplicates(tmp_path):
    s = session(tmp_path, [proposal(assumptions=["Client owns the widget"])], ["accept", "blue", "pat", "confirm"])
    s.cmd_assess()
    calls_before = s.llm.calls.count("map_requirements")
    s.cmd_assess()
    assert len(s.manifest.components) == 1 and len(s.manifest.assumptions) == 1
    assert s.llm.calls.count("map_requirements") == calls_before


def test_mapping_failure_is_shown_and_assessment_still_written(tmp_path):
    s = session(tmp_path, [], [])

    def boom(requirements, components):
        raise RuntimeError("model unavailable")

    s.llm.map_requirements = boom
    s.cmd_assess()
    assert "model unavailable" in s.io.output and (eng(tmp_path) / "assessment.md").exists()


def test_revisit_instance_answer(tmp_path):
    s = session(tmp_path, [proposal()], ["accept", "red", "pat", "no"])
    s.cmd_assess()
    s.io.inputs = ["blue"]
    s.cmd_revisit("w1.colour")
    assert s.manifest.component("w1").answers == {"colour": "blue"}
    assert not any(r.rule_id == "dummy.red-widget" for r in s.manifest.risks)


def test_revisit_shared_answer(tmp_path):
    s = session(tmp_path, [proposal()], ["accept", "blue", "pat"])
    s.cmd_assess()
    s.io.inputs = ["sam"]
    s.cmd_revisit("test.owner")
    assert s.manifest.shared_answers == {"test.owner": "sam"}


def test_revisit_assumption(tmp_path):
    s = session(tmp_path, [proposal(assumptions=["Client owns the widget"])], ["accept", "blue", "pat", "confirm"])
    s.cmd_assess()
    s.io.inputs = ["reject"]
    s.cmd_revisit("A-001")
    assert s.manifest.assumptions[0].status == "rejected"


def test_revisit_unknown_target(tmp_path):
    s = session(tmp_path, [proposal()], ["accept", "blue", "pat"])
    s.cmd_assess()
    s.dispatch("/revisit nope.nothing")
    assert "w1.colour" in s.io.shown[-1] and "test.owner" in s.io.shown[-1]


def test_free_text_routed_to_answer_question(tmp_path):
    s = session(tmp_path, [], [])
    assert s.dispatch("what regions are mentioned?") is True
    assert s.io.shown[-1] == "fake answer"
    assert s.llm.calls[-1] == "answer_question"


def test_free_text_before_open_and_on_failure(tmp_path):
    s = Session(home=tmp_path, catalogue=dummy_catalogue(), llm=FakeLLM(), generators={}, io=ScriptedIO(), today=lambda: D)
    s.dispatch("hello?")
    assert "Open an engagement first." in s.io.output

    s2 = session(tmp_path, [], [])

    def boom(question, manifest, documents):
        raise RuntimeError("model unavailable")

    s2.llm.answer_question = boom
    s2.dispatch("hello?")
    assert "model unavailable" in s2.io.shown[-1]
