from helpers import D, SRC, ci, comp, manifest_with, write_pack

from trellis.catalogue import load_catalogue
from trellis.docs import render_architecture, render_assessment, render_assumptions, render_traceability
from trellis.manifest import Assumption, Decision, Document, Risk, add_requirement, supersede_requirement


def row(text: str, key: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(f"| {key} |"))


def catalogue(tmp_path):
    stage = {"value": "preview", "verified_on": "2026-11-10", "source_url": "https://example.com/s"}
    write_pack(
        tmp_path,
        "p",
        [comp("p.search", title="Search app", route="ge-native", stage=stage, manual_steps=["Create the OAuth client."]),
         comp("p.plain", title="Plain thing")],
    )
    return load_catalogue(extra_paths=[tmp_path])


def sample():
    m = manifest_with()
    m.documents.append(Document(id="D-001", filename="sow.pdf", sha256="x", added=D))
    r1 = add_requirement(m, "Search SharePoint", SRC)
    add_requirement(m, "Query BigQuery", SRC)
    r3 = add_requirement(m, "Old wording", SRC)
    supersede_requirement(m, r3.id, "New wording", SRC)
    m.components.append(ci("search", "p.search", reqs=[r1.id], mode="federated"))
    return m


def test_traceability_statuses():
    out = render_traceability(sample())
    assert "addressed" in row(out, "R-001") and "not addressed" not in row(out, "R-001")
    assert "search" in row(out, "R-001") and "sow.pdf, p.1" in row(out, "R-001")
    assert "not addressed" in row(out, "R-002")
    assert "superseded → R-004" in row(out, "R-003")
    assert "not addressed" in row(out, "R-004")


def test_traceability_marks_requirements_covered_only_by_stubs(tmp_path):
    cat = catalogue(tmp_path)  # p.plain and p.search both have generator "none"
    write_pack(tmp_path / "more", "q", [comp("q.real", generator="composed")])
    cat = load_catalogue(extra_paths=[tmp_path, tmp_path / "more"])
    m = manifest_with()
    r1 = add_requirement(m, "Stub only", SRC)
    r2 = add_requirement(m, "Stub and real", SRC)
    m.components += [ci("stub", "p.plain", reqs=[r1.id, r2.id]), ci("real", "q.real", reqs=[r2.id])]
    out = render_traceability(m, cat)
    assert "identified, not scaffolded" in row(out, "R-001")
    assert "| addressed |" in row(out, "R-002")
    assert "| addressed |" in row(render_traceability(m), "R-001")


def test_table_cells_escape_pipes_and_newlines():
    m = manifest_with()
    add_requirement(m, "Either a | b\nor c", SRC)
    line = row(render_traceability(m), "R-001")
    assert "Either a \| b or c" in line


def test_assessment_lists_risks_by_severity_and_unmapped(tmp_path):
    m = sample()
    m.risks = [
        Risk(rule_id="x.block", severity="blocker", message="Cannot do this.", evidence="search", source_url="https://example.com/r"),
        Risk(rule_id="x.info", severity="info", message="FYI.", evidence="search", acknowledged=True),
    ]
    m.assumptions = [Assumption(id="A-001", statement="Client has licences"), Assumption(id="A-002", statement="Done", status="confirmed")]
    out = render_assessment(m, catalogue(tmp_path), summary="Summary text.")
    assert out.startswith("# Assessment: acme / demo")
    assert "Summary text." in out
    assert out.index("x.block") < out.index("x.info")
    assert "https://example.com/r" in row(out, "blocker")
    assert "| search | Search app | ge-native | preview (checked 2026-11-10) | R-001 |" in out
    unmapped = out.split("## Unmapped requirements")[1].split("##")[0]
    assert "R-002" in unmapped and "R-004" in unmapped and "R-001" not in unmapped
    open_section = out.split("## Open assumptions")[1]
    assert "A-001" in open_section and "A-002" not in open_section


def test_assessment_with_no_risks_says_so(tmp_path):
    assert "No risks found." in render_assessment(sample(), catalogue(tmp_path))


def test_architecture_includes_manual_steps_and_decisions(tmp_path):
    m = sample()
    m.decisions.append(Decision(id="DEC-001", topic="Route for R-001", choice="p.search", rationale="Needs ACLs.", decided_on=D))
    out = render_architecture(m, catalogue(tmp_path), overview="Overview text.")
    assert "Overview text." in out
    assert "### search" in out and "- mode: federated" in out
    assert "| DEC-001 | Route for R-001 | p.search | Needs ACLs. | 2026-11-10 |" in out
    assert "- search: Create the OAuth client." in out


def test_architecture_omits_manual_steps_when_none(tmp_path):
    m = manifest_with(ci("plain", "p.plain"))
    assert "## Manual steps" not in render_architecture(m, catalogue(tmp_path))


def test_assumptions_table():
    m = manifest_with()
    m.assumptions = [Assumption(id="A-001", statement="Client has licences", status="confirmed", confirmed_by="pat", confirmed_on=D, related_ids=["R-001", "ge"])]
    assert "| A-001 | Client has licences | confirmed | yes | pat | 2026-11-10 | R-001, ge |" in render_assumptions(m)
