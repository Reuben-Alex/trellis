from datetime import date, timedelta

import pytest
from helpers import D, SRC, ci, comp, dummy_catalogue, manifest_with, write_pack

from trellis.catalogue import load_catalogue
from trellis.manifest import add_requirement
from trellis.rules import STALE_DAYS, run_rules


def ids(risks, rule_id):
    return [r.evidence for r in risks if r.rule_id == rule_id]


def staged_catalogue(tmp_path, value="ga", verified_on=D, generator="none"):
    stage = {"value": value, "verified_on": verified_on.isoformat(), "source_url": "https://example.com/s"}
    write_pack(tmp_path, "p", [comp("p.thing", stage=stage, generator=generator), comp("p.plain", generator="composed")])
    return load_catalogue(extra_paths=[tmp_path])


def test_unmapped_requirement_fires_and_clears():
    cat = dummy_catalogue()
    m = manifest_with()
    r = add_requirement(m, "need a widget", SRC)
    assert ids(run_rules(m, cat, D), "core.unmapped-requirement") == [r.id]
    m.components.append(ci("w1", reqs=[r.id], colour="red"))
    assert ids(run_rules(m, cat, D), "core.unmapped-requirement") == []


def test_superseded_requirement_is_not_unmapped():
    m = manifest_with()
    r = add_requirement(m, "old", SRC)
    r.status = "superseded"
    assert ids(run_rules(m, dummy_catalogue(), D), "core.unmapped-requirement") == []


@pytest.mark.parametrize("value,expected", [("preview", ["t1"]), ("private-preview", ["t1"]), ("ga", []), ("unknown", [])])
def test_stage_preview(tmp_path, value, expected):
    cat = staged_catalogue(tmp_path, value=value)
    assert ids(run_rules(manifest_with(ci("t1", "p.thing")), cat, D), "core.stage-preview") == expected


@pytest.mark.parametrize("value,expected", [("unknown", ["t1"]), ("ga", [])])
def test_stage_unknown(tmp_path, value, expected):
    cat = staged_catalogue(tmp_path, value=value)
    assert ids(run_rules(manifest_with(ci("t1", "p.thing")), cat, D), "core.stage-unknown") == expected


def test_stale_boundary(tmp_path):
    cat = staged_catalogue(tmp_path, verified_on=date(2026, 1, 1))
    m = manifest_with(ci("t1", "p.thing"))
    on_limit = date(2026, 1, 1) + timedelta(days=STALE_DAYS)
    assert ids(run_rules(m, cat, on_limit), "core.stage-stale") == []
    assert ids(run_rules(m, cat, on_limit + timedelta(days=1)), "core.stage-stale") == ["t1"]


def test_component_without_stage_raises_no_stage_risks(tmp_path):
    cat = staged_catalogue(tmp_path)
    risks = run_rules(manifest_with(ci("p1", "p.plain")), cat, D)
    assert [r for r in risks if r.rule_id.startswith("core.stage")] == []


def test_no_template(tmp_path):
    cat = staged_catalogue(tmp_path)
    risks = run_rules(manifest_with(ci("t1", "p.thing"), ci("p1", "p.plain")), cat, D)
    assert ids(risks, "core.no-template") == ["t1"]


def test_pack_rule_fires_and_ack_is_preserved():
    cat = dummy_catalogue()
    m = manifest_with(ci("w1", colour="blue"))
    first = run_rules(m, cat, D)
    risk = next(r for r in first if r.rule_id == "dummy.blue-widget")
    assert risk.severity == "medium" and risk.source_url == "https://example.com/blue"
    risk.acknowledged = True
    second = run_rules(m, cat, D)
    assert next(r for r in second if r.rule_id == "dummy.blue-widget").acknowledged is True
    assert m.risks == second


def test_pack_rule_silent_when_condition_false():
    assert ids(run_rules(manifest_with(ci("w1", colour="red")), dummy_catalogue(), D), "dummy.blue-widget") == []


def test_broken_rule_is_reported_not_raised():
    risks = run_rules(manifest_with(ci("w1", colour="blue")), dummy_catalogue(), D)
    assert any(r.rule_id == "core.rule-error" and r.evidence == "dummy.broken" and r.severity == "high" for r in risks)
    assert any(r.rule_id == "dummy.blue-widget" for r in risks)


def test_sorted_by_severity():
    m = manifest_with(ci("w1", colour="blue"))
    add_requirement(m, "unmapped", SRC)
    order = ["blocker", "high", "medium", "info"]
    severities = [order.index(r.severity) for r in run_rules(m, dummy_catalogue(), D)]
    assert severities == sorted(severities) and len(set(severities)) > 1


def test_instance_with_unknown_catalogue_id_is_reported():
    risks = run_rules(manifest_with(ci("x1", "gone.component")), dummy_catalogue(), D)
    assert ids(risks, "core.unknown-component") == ["x1"]
