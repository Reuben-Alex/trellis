"""End-to-end scripted sessions against the built-in packs, with a fake model and a fake agents-cli."""

import os
from pathlib import Path

from helpers import D, D2, FIXTURES, current_branch, git

from trellis.catalogue import load_catalogue
from trellis.generators.agents_cli import AgentsCliGenerator
from trellis.generators.template import TemplateGenerator
from trellis.llm import FakeLLM, MappingProposal, RequirementChange, RequirementDraft
from trellis.session import Session

EXPECTED = Path(__file__).parent / "expected"
A = "agentic."
VENDORED = "infra/ge-agent-platform/"


class AnsweringIO:
    """Answers each prompt by the first rule whose text appears in it, so question order does not matter."""

    def __init__(self, rules: dict[str, str]):
        self.rules = dict(rules)
        self.shown: list[str] = []

    def _answer(self, prompt: str) -> str:
        for needle, value in self.rules.items():
            if needle in prompt:
                return value
        raise AssertionError(f"no scripted answer for prompt: {prompt}")

    def show(self, markdown: str) -> None:
        self.shown.append(markdown)

    def ask_choice(self, prompt: str, options: list[str]) -> str:
        value = self._answer(prompt)
        assert value in options, f"{value!r} not in {options} for prompt: {prompt}"
        return value

    def ask_text(self, prompt: str, default: str | None = None) -> str:
        return self._answer(prompt)

    def read_command(self):
        return None

    @property
    def output(self) -> str:
        return "\n".join(self.shown)


ANSWERS = {
    "Accept these requirements?": "all",
    "Accept this component?": "accept",
    "what does this agent do": "Answer employees' IT questions",
    "Which region will the agent run in": "us-central1",
    "ground answers with Google Search": "no",
    "peak queries per minute": "",
    "customer-managed encryption": "no",
    "data residency": "eu",
    "Which agent uses this tool?": "helpdesk",
    "MCP server URL": "",
    "Gemini Enterprise location": "eu",
    "Gemini Enterprise edition": "plus",
    "identity provider": "google",
    "VPC Service Controls": "no",
    "already have Gemini Enterprise data stores": "no",
    "Ingest content into a data store": "ingestion",
    "take actions in this system": "no",
    "Which agent should be registered?": "helpdesk",
    "act on behalf of the signed-in user": "no",
    "already have a Google Cloud organization": "no",
    "Which environments are needed": "",
    "business units or teams": "2",
    "Acknowledge this blocker?": "no",
    "Apply this update?": "yes",
    "Use this overview": "accept",
    "[added]": "apply",
}

DRAFTS = [
    ("Deliver an internal assistant that answers employees' IT questions.", "1.1"),
    ("The assistant must search documents held in SharePoint Online.", "1.2"),
    ("The assistant must be able to query operational data held in BigQuery.", "1.3"),
    ("All data must remain in the European Union.", "2.1"),
    ("A Google Cloud landing zone must be established before workloads are deployed.", "2.2"),
]


def p(reqs, catalogue_id, name) -> MappingProposal:
    return MappingProposal(requirement_ids=reqs, catalogue_id=catalogue_id, instance_name=name, rationale="Fits the requirement.")


MAPPINGS = [
    p(["R-001"], A + "adk-agent-runtime", "helpdesk"),
    p(["R-002"], A + "ge-connector.sharepoint", "sp"),
    p(["R-003"], A + "tool.gcp-mcp.bigquery", "bq"),
    p(["R-004"], A + "ge-app", "ge"),
    p(["R-005"], "foundations.org-hierarchy", "lz"),
    p(["R-001", "R-004"], A + "ge-agent-registration", "reg"),
]


def new_session(tmp_path, llm, clock) -> Session:
    s = Session(
        home=tmp_path / "home",
        catalogue=load_catalogue(),
        llm=llm,
        generators={"template": TemplateGenerator(), "agents_cli": AgentsCliGenerator()},
        io=AnsweringIO(ANSWERS),
        today=lambda: clock["today"],
        operator="pat",
    )
    s.open("acme", "assistant")
    return s


def check_golden(name: str, actual: str) -> None:
    path = EXPECTED / name
    if os.environ.get("TRELLIS_UPDATE_GOLDEN") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8", newline="\n")
    assert path.exists(), f"{path} is missing; run once with TRELLIS_UPDATE_GOLDEN=1 and review it"
    assert actual == path.read_text(encoding="utf-8")


def tree(repo: Path) -> str:
    files = []
    for f in repo.rglob("*"):
        rel = f.relative_to(repo).as_posix()
        if not f.is_file() or rel.startswith(".git/"):
            continue
        if rel.startswith((VENDORED + "0-prereqs/", VENDORED + "1-apps/")) and not rel.endswith("trellis.auto.tfvars"):
            continue
        files.append(rel)
    return "\n".join(sorted(files)) + "\n"


def fired(s: Session) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in s.manifest.risks:
        out.setdefault(r.rule_id, []).append(r.evidence)
    return out


def test_sow_to_scaffold_to_update(tmp_path, stub_agents_cli):
    clock = {"today": D}
    llm = FakeLLM(
        extractions={"sow_initial.txt": [RequirementDraft(text=t, location=loc) for t, loc in DRAFTS]},
        mappings=MAPPINGS,
        prose="Drafted by the model.",
    )
    s = new_session(tmp_path, llm, clock)
    repo = tmp_path / "client-repo"
    eng = tmp_path / "home" / "acme" / "assistant"

    # 1. Ingest the SOW.
    s.dispatch(f'/ingest "{FIXTURES / "sow_initial.txt"}"')
    assert [r.id for r in s.manifest.requirements] == ["R-001", "R-002", "R-003", "R-004", "R-005"]

    # 2. Assess: the SOW as written is not feasible.
    s.dispatch("/assess")
    assert [c.instance_name for c in s.manifest.components] == ["helpdesk", "sp", "bq", "ge", "lz", "reg"]
    assert s.manifest.component("bq").answers["mcp_url"] == "https://bigquery.googleapis.com/mcp"
    assert s.manifest.component("helpdesk").answers["expected_qpm"] == "10"
    risks = fired(s)
    assert risks["agentic.m365-ingestion-needs-entra-wif"] == ["sp"]
    assert risks["agentic.region-mismatch"] == ["reg"]
    assert risks["foundations.organization-prerequisite"] == ["lz"]
    assert "core.no-template" not in risks
    assert "core.unmapped-requirement" not in risks

    # 3. Scaffolding is refused while blockers stand.
    s.dispatch(f'/scaffold "{repo}"')
    assert "Cannot scaffold yet" in s.io.shown[-1] and not repo.exists()

    # 4. The operator revisits the two answers behind the blockers.
    s.io.rules["identity provider"] = "entra"
    s.dispatch("/revisit identity.idp")
    s.io.rules["Which region will the agent run in"] = "europe-west1"
    s.dispatch("/revisit helpdesk.region")
    assert not [r for r in s.manifest.risks if r.severity == "blocker"]
    check_golden("assessment.md", (eng / "assessment.md").read_text(encoding="utf-8"))

    # 5. Scaffold.
    s.dispatch(f'/scaffold "{repo}"')
    assert current_branch(repo) == "main" and git(repo, "status", "--porcelain") == ""
    check_golden("traceability.md", (repo / "docs/traceability.md").read_text(encoding="utf-8"))
    check_golden("tree.txt", tree(repo))
    tools = (repo / "agents/helpdesk/app/trellis_tools.py").read_text(encoding="utf-8")
    assert "bigquery.googleapis.com/mcp" in tools and "atlassian" not in tools
    assert "Drafted by the model. [architecture-overview]" in (repo / "docs/architecture.md").read_text(encoding="utf-8")
    assert "Model Armor" in s.io.shown[-1] and "lz:" in s.io.shown[-1]

    # 6. A later document adds Jira; the existing scaffold is updated, not rebuilt.
    clock["today"] = D2
    s.llm = FakeLLM(
        extractions={"sow_followup.txt": [RequirementDraft(text="Look up and create Jira issues.", location="1")]},
        changes=[RequirementChange(kind="added", text="The assistant must look up and create Jira issues.", location="1")],
        mappings=[p(["R-006"], A + "tool.vendor-mcp.atlassian", "jira-tool")],
        prose="Drafted by the model.",
    )
    (repo / "TEAM_NOTES.md").write_text("our notes\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "team notes")
    s.dispatch(f'/ingest "{FIXTURES / "sow_followup.txt"}"')
    s.dispatch("/assess")
    s.dispatch("/update")
    assert current_branch(repo) == "trellis/update-2026-11-11"
    assert "Merged cleanly" in s.io.shown[-1]
    tools = (repo / "agents/helpdesk/app/trellis_tools.py").read_text(encoding="utf-8")
    assert "https://mcp.atlassian.com/v2/mcp" in tools and "bigquery.googleapis.com/mcp" in tools
    assert (repo / "TEAM_NOTES.md").read_text(encoding="utf-8") == "our notes\n"
    assert "| R-006 |" in (repo / "docs/traceability.md").read_text(encoding="utf-8")
    assert git(repo, "status", "--porcelain") == ""


def test_a_new_pack_needs_no_core_change(tmp_path, monkeypatch):
    """The dummy pack lives entirely under tests/; loading it through TRELLIS_PACKS is the whole integration."""
    monkeypatch.setenv("TRELLIS_PACKS", str(FIXTURES / "packs"))
    llm = FakeLLM(
        extractions={"sow_initial.txt": [RequirementDraft(text="Need a widget", location="1")]},
        mappings=[p(["R-001"], "dummy.widget", "w1")],
    )
    s = new_session(tmp_path, llm, {"today": D})
    s.io.rules.update({"Which colour?": "blue", "Who owns the widgets?": "pat"})
    s.dispatch(f'/ingest "{FIXTURES / "sow_initial.txt"}"')
    s.dispatch("/assess")
    s.dispatch(f'/scaffold "{tmp_path / "repo"}"')
    assert "Colour: blue" in (tmp_path / "repo/widgets/w1/README.md").read_text(encoding="utf-8")
    assert (tmp_path / "repo/SUMMARY.md").exists()
