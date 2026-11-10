# Trellis Core (Cycle 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `trellis`, an interactive CLI that ingests SOW documents, assesses feasibility against a catalogue, and scaffolds and later updates a client repo, with full scaffolding for agentic work and assessment-only coverage of foundations, data platform, and ML and search.

**Architecture:** A pydantic engagement manifest is the single source of truth. Packs supply catalogue entries, rule functions and templates. Generators (`agents_cli`, `template`) produce the client repo; a baseline git branch makes regeneration mergeable. The session layer is a thin interactive loop over these units, with Gemini behind a small interface that tests replace with a fake.

**Tech Stack:** Python ≥ 3.12, uv, hatchling, pydantic v2, PyYAML, Jinja2, Rich, prompt_toolkit, google-genai, python-docx, pytest. External tools at runtime: git, uvx (`google-agents-cli@1.13.0`).

**Spec:** `docs/superpowers/specs/2026-11-10-trellis-core-design.md` (read it first, including "Spike findings" and "Amendments").

## Global Constraints

- Package name `trellis`, source under `src/trellis/`, console script `trellis = trellis.session:main`.
- Must run on Windows, macOS, Linux. Use `pathlib`; never build paths with string concatenation. Every git or uvx subprocess gets env `GIT_CONFIG_COUNT=1`, `GIT_CONFIG_KEY_0=core.longpaths`, `GIT_CONFIG_VALUE_0=true`.
- All subprocess calls go through `trellis.proc.run(args: list[str], cwd: Path | None = None, env: dict[str,str] | None = None) -> subprocess.CompletedProcess[str]` (adds the env above, `check=True`, `capture_output=True`, `text=True`, `encoding="utf-8"`). Tests monkeypatch this one function.
- Text files are read and written as UTF-8 with `newline="\n"`.
- Configuration is environment variables only: `TRELLIS_HOME` (engagements root, default `~/trellis-engagements`), `TRELLIS_PACKS` (extra pack directories, `os.pathsep`-separated), `TRELLIS_MODEL` (Gemini model id; no default), `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` (default `global`).
- Nothing the model returns enters the manifest without operator confirmation.
- `session.py` holds no business logic: it calls other units and does I/O.
- agents-cli is pinned: `uvx google-agents-cli@1.13.0`, with env `AGENTS_CLI_TELEMETRY=0`.
- Vendored upstream files keep their licence headers; each vendored directory has a `VENDORED.md` naming the source repo, full commit hash and licence.
- Dates are injected (`today: date` parameters); no unit calls `date.today()` except `session.py`.
- Tests needing terraform, uvx network access or Google credentials are marked `@pytest.mark.integration` and are deselected by default (`addopts = "-m 'not integration'"`).
- Commit after every task with a conventional-commit message ending in `Co-Authored-By: Claude <noreply@anthropic.com>`.

## Review Focus

1. A document yields zero requirements (scanned PDF, empty file): the session says so, adds no requirements, and keeps the manifest valid. → Task 10.
2. The model proposes an unknown `catalogue_id`, unknown requirement ids, or an unsafe `instance_name` (path separators, `..`, uppercase): the proposal is dropped with a visible warning; nothing is written outside the repo. → Tasks 5 and 11.
3. `/scaffold` is pointed at a directory that already exists and is not empty: refuse with a clear message; touch nothing. → Task 9.
4. `engagement.yaml` is malformed or has a newer `schema_version`: a clear error naming the file; the file is never overwritten. → Task 1.
5. `/update` when the client repo has uncommitted changes, is on `trellis/baseline`, or today's update branch already exists: refuse in the first two cases; use a `-2`, `-3` suffix in the third. → Task 9.

## File Structure

```
pyproject.toml
README.md
src/trellis/
  __init__.py
  proc.py            subprocess wrapper
  manifest.py        schema, load/save, ids, snapshot diff
  catalogue.py       pack discovery, component models
  rules.py           rule decorator, context, runner, core rules
  llm.py             LLM protocol, structured types, FakeLLM
  gemini.py          GeminiLLM (google-genai)
  interview.py       pending questions, answers, mappings, route ordering
  docs.py            markdown rendering
  doc_templates/*.md.j2
  generators/{__init__.py, base.py, template.py, agents_cli.py}
  update.py          scaffold gate, scaffold, update (git)
  io.py              IO protocol, ScriptedIO, TerminalIO
  session.py         Session, slash commands, main()
  packs/{agentic,foundations,data,ml_search}/{pack.yaml, components/*.yaml, rules.py, templates/}
tests/
  conftest.py
  unit/test_*.py
  golden/{test_flow.py, expected/}
  fixtures/{sow_initial.txt, sow_followup.txt, packs/dummy/}
```

---

### Task 1: Project skeleton, `proc`, and manifest

**Files:**
- Create: `pyproject.toml`, `src/trellis/__init__.py`, `src/trellis/proc.py`, `src/trellis/manifest.py`, `tests/conftest.py`
- Test: `tests/unit/test_manifest.py`

**Interfaces — Produces:**

```python
# proc.py
def run(args: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]

# manifest.py
SCHEMA_VERSION = 1
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
class ManifestError(Exception): ...
class Document(BaseModel):      id: str; filename: str; sha256: str; added: date
class Source(BaseModel):        document_id: str; location: str
class Requirement(BaseModel):   id: str; text: str; source: Source; status: Literal["active","superseded","withdrawn"] = "active"; superseded_by: str | None = None
class ComponentInstance(BaseModel): catalogue_id: str; instance_name: str; answers: dict[str, str] = {}; requirement_ids: list[str] = []
class Assumption(BaseModel):    id: str; statement: str; status: Literal["open","confirmed","rejected"] = "open"; blocking: bool = True; confirmed_by: str | None = None; confirmed_on: date | None = None; related_ids: list[str] = []
class Risk(BaseModel):          rule_id: str; severity: Literal["blocker","high","medium","info"]; message: str; evidence: str; source_url: str | None = None; acknowledged: bool = False
class Decision(BaseModel):      id: str; topic: str; choice: str; rationale: str; decided_on: date
class Snapshot(BaseModel):      components: list[ComponentInstance] = []; shared_answers: dict[str, str] = {}
class ScaffoldState(BaseModel): repo_path: str; generated_on: date; pack_versions: dict[str, str]; generator_versions: dict[str, str]; snapshot: Snapshot; overview: str = ""
class Manifest(BaseModel):
    schema_version: int = SCHEMA_VERSION
    client: str; engagement: str; created: date; updated: date
    documents: list[Document] = []; requirements: list[Requirement] = []
    components: list[ComponentInstance] = []; assumptions: list[Assumption] = []
    risks: list[Risk] = []; decisions: list[Decision] = []
    shared_answers: dict[str, str] = {}; scaffold: ScaffoldState | None = None
    def component(self, instance_name: str) -> ComponentInstance | None
    def active_requirements(self) -> list[Requirement]
    def snapshot(self) -> Snapshot            # deep copy of components + shared_answers

class ComponentDiff(BaseModel): added: list[str]; removed: list[str]; changed: list[str]; shared_changed: bool
    @property
    def empty(self) -> bool

def load(path: Path) -> Manifest
def save(manifest: Manifest, path: Path, today: date) -> None       # sets updated; writes temp file then os.replace
def next_id(prefix: str, existing: Iterable[str]) -> str            # "R" + ["R-001","R-007"] -> "R-008"
def add_requirement(m: Manifest, text: str, source: Source) -> Requirement
def supersede_requirement(m: Manifest, old_id: str, text: str, source: Source) -> Requirement
def diff_snapshots(old: Snapshot, new: Snapshot) -> ComponentDiff   # keyed by instance_name; changed = catalogue_id or answers differ
```

- [ ] **Step 1: Create `pyproject.toml`** — hatchling build, `requires-python = ">=3.12"`, dependencies `pydantic>=2.7`, `pyyaml`, `jinja2`, `rich`, `prompt_toolkit`, `google-genai`, `python-docx`; dev group `pytest`; `[project.scripts] trellis = "trellis.session:main"`; pytest `addopts = "-m 'not integration'"`, marker `integration` registered; hatch includes `src/trellis/packs/**` and `src/trellis/doc_templates/**` as package data. Run `uv sync`. Expected: environment created.

- [ ] **Step 2: Write the failing tests**

```python
def test_round_trip(tmp_path):
    m = Manifest(client="acme", engagement="search", created=D, updated=D)
    add_requirement(m, "Search SharePoint", Source(document_id="D-001", location="p.3"))
    save(m, tmp_path / "engagement.yaml", today=D2)
    again = load(tmp_path / "engagement.yaml")
    assert again.requirements[0].id == "R-001" and again.updated == D2

def test_next_id_uses_max_not_count():
    assert next_id("R", ["R-001", "R-007"]) == "R-008"
    assert next_id("A", []) == "A-001"

def test_supersede_keeps_old_id_and_links():
    old = add_requirement(m, "v1", src); new = supersede_requirement(m, old.id, "v2", src)
    assert m.requirements[0].status == "superseded" and m.requirements[0].superseded_by == new.id
    assert [r.id for r in m.active_requirements()] == [new.id]

def test_diff_snapshots():
    old = Snapshot(components=[ci("a", x="1"), ci("b")]); new = Snapshot(components=[ci("a", x="2"), ci("c")])
    d = diff_snapshots(old, new)
    assert (d.added, d.removed, d.changed, d.shared_changed) == (["c"], ["b"], ["a"], False)
    assert diff_snapshots(old, old).empty

def test_malformed_yaml_raises_and_preserves_file(tmp_path):
    p = tmp_path / "engagement.yaml"; p.write_text("client: [unclosed", encoding="utf-8")
    with pytest.raises(ManifestError, match="engagement.yaml"): load(p)
    assert p.read_text(encoding="utf-8") == "client: [unclosed"

def test_newer_schema_version_rejected(tmp_path):
    # file with schema_version: 2 -> ManifestError mentioning "schema_version 2"

def test_proc_run_sets_longpaths(monkeypatch):
    # monkeypatch subprocess.run to capture kwargs; assert env has GIT_CONFIG_KEY_0 == "core.longpaths" and check is True
```

- [ ] **Step 3: Run** `uv run pytest tests/unit/test_manifest.py -v` — Expected: FAIL (import errors).
- [ ] **Step 4: Implement `proc.py` and `manifest.py`** per the interfaces. `load` wraps YAML and pydantic errors in `ManifestError` including the path; rejects `schema_version > SCHEMA_VERSION`. Dump with `model_dump(mode="json")` and `yaml.safe_dump(sort_keys=False)`.
- [ ] **Step 5: Run** the same command — Expected: PASS.
- [ ] **Step 6: Commit** `feat: project skeleton and engagement manifest`.

---

### Task 2: Catalogue loading

**Files:**
- Create: `src/trellis/catalogue.py`, `tests/fixtures/packs/dummy/{pack.yaml,components/widget.yaml,rules.py,templates/widget/widgets/{{ component.instance_name }}/README.md.j2}`
- Test: `tests/unit/test_catalogue.py`

**Interfaces — Produces:**

```python
ROUTES = ("gcp-mcp", "vendor-mcp", "ge-native", "integration-connectors", "self-hosted-mcp", "none")
class CatalogueError(Exception): ...
class Question(BaseModel): id: str; text: str; type: Literal["choice","text"]; options: list[str] = []; default: str | None = None; shared: str | None = None
class Stage(BaseModel):    value: Literal["ga","preview","private-preview","unknown"]; verified_on: date; source_url: str
class Component(BaseModel):
    id: str; domain: str; title: str; description: str; signals: list[str] = []
    route: Literal[*ROUTES] = "none"; stage: Stage | None = None; questions: list[Question] = []
    generator: Literal["agents_cli","template","composed","none"] = "none"
    template: str | None = None; manual_steps: list[str] = []
    pack: str = ""                                   # filled on load
class Pack(BaseModel): name: str; version: str; domain: str; path: Path; components: list[Component]
class Catalogue:
    packs: list[Pack]
    def get(self, component_id: str) -> Component     # raises KeyError
    def has(self, component_id: str) -> bool
    def components(self) -> list[Component]
    def pack_versions(self) -> dict[str, str]
BUILTIN_PACKS_DIR: Path                               # src/trellis/packs
def load_catalogue(extra_paths: list[Path] | None = None) -> Catalogue   # builtin + TRELLIS_PACKS + extra_paths
```

Meaning of `generator`: `agents_cli` = created by agents-cli, then `template` (if set) is rendered as an overlay; `template` = `templates/<template>/` rendered per instance; `composed` = no files of its own, rendered inside another template (the pack's `_repo` template or an agent overlay); `none` = assessable only, scaffold emits a stub.

Validation errors (`CatalogueError`, naming the file): duplicate component id across packs; `choice` question without options; `generator` of `template` without `template`; `template` naming a directory that does not exist; shared key used with different `options` in two questions.

- [ ] **Step 1: Write the dummy pack fixture** — `pack.yaml` (`name: dummy`, `version: 0.0.1`, `domain: test`); component `dummy.widget` with `generator: template`, `template: widget`, questions `colour` (choice red/blue) and `owner` (text, `shared: test.owner`); `rules.py` left empty for now.
- [ ] **Step 2: Write the failing tests**

```python
def test_loads_dummy_pack():
    cat = load_catalogue(extra_paths=[FIXTURES / "packs"])
    c = cat.get("dummy.widget")
    assert c.pack == "dummy" and c.questions[0].options == ["red", "blue"]
    assert cat.pack_versions()["dummy"] == "0.0.1"

def test_env_var_adds_packs(monkeypatch):      # TRELLIS_PACKS=FIXTURES/packs -> cat.has("dummy.widget")
def test_duplicate_id_rejected(tmp_path):      # two packs defining same id -> CatalogueError matching the id
def test_choice_without_options_rejected(tmp_path)
def test_missing_template_dir_rejected(tmp_path)
def test_conflicting_shared_options_rejected(tmp_path)
```

- [ ] **Step 3: Run** `uv run pytest tests/unit/test_catalogue.py -v` — Expected: FAIL.
- [ ] **Step 4: Implement `catalogue.py`.** A packs directory contains pack directories; a pack directory is one containing `pack.yaml`. Create `src/trellis/packs/` empty with a `.gitkeep`.
- [ ] **Step 5: Run** — Expected: PASS.
- [ ] **Step 6: Commit** `feat: catalogue and pack loading`.

---

### Task 3: Rules engine and core rules

**Files:**
- Create: `src/trellis/rules.py`
- Modify: `tests/fixtures/packs/dummy/rules.py`
- Test: `tests/unit/test_rules.py`

**Interfaces — Consumes:** `Manifest`, `Risk`, `Catalogue`. **Produces:**

```python
class Finding(BaseModel): message: str; evidence: str; source_url: str | None = None
@dataclass
class RuleContext:
    manifest: Manifest; catalogue: Catalogue; today: date
    def shared(self, key: str) -> str | None
    def instances(self, id_prefix: str) -> list[ComponentInstance]    # catalogue_id == prefix or startswith(prefix + ".")
    def entry(self, instance: ComponentInstance) -> Component
def rule(id: str, severity: str) -> Callable        # decorator; marks fn with ._trellis_rule = (id, severity)
def load_pack_rules(pack: Pack) -> list[Callable]   # imports <pack>/rules.py by file path under a unique module name; [] if absent
def run_rules(manifest: Manifest, catalogue: Catalogue, today: date) -> list[Risk]
STALE_DAYS = 60
```

`run_rules` runs core rules then each pack's rules, builds `Risk` objects, carries over `acknowledged` from `manifest.risks` where `(rule_id, evidence)` matches, assigns the result to `manifest.risks`, and returns it sorted by severity (blocker, high, medium, info) then `rule_id`. A rule that raises is reported as a `high` risk `core.rule-error` with the rule id as evidence; other rules still run.

Core rules (in `rules.py`, evidence in brackets):

| id | severity | fires when |
|---|---|---|
| `core.unmapped-requirement` | high | an active requirement appears in no component's `requirement_ids` [requirement id] |
| `core.stage-preview` | high | instance's entry stage is `preview` or `private-preview` [instance name] |
| `core.stage-unknown` | medium | instance's entry stage is `unknown` [instance name] |
| `core.stage-stale` | info | instance's entry `verified_on` is more than `STALE_DAYS` before `today` [instance name] |
| `core.no-template` | info | instance's entry has `generator: none` [instance name] |

- [ ] **Step 1: Add to the dummy `rules.py`** a rule `dummy.blue-widget` (medium) that fires for each `dummy.widget` instance whose `colour` answer is `blue`, and a rule `dummy.broken` that raises `RuntimeError`.
- [ ] **Step 2: Write the failing tests** — one firing and one non-firing test per core rule, plus:

```python
def test_pack_rule_fires_and_ack_is_preserved():
    m = manifest_with(ci("w1", "dummy.widget", colour="blue"))
    first = run_rules(m, cat, D); risk = next(r for r in first if r.rule_id == "dummy.blue-widget")
    risk.acknowledged = True
    second = run_rules(m, cat, D)
    assert next(r for r in second if r.rule_id == "dummy.blue-widget").acknowledged is True

def test_broken_rule_is_reported_not_raised():
    risks = run_rules(m, cat, D)
    assert any(r.rule_id == "core.rule-error" and r.evidence == "dummy.broken" for r in risks)

def test_sorted_by_severity()
def test_stale_boundary():      # verified_on exactly 60 days before today -> no risk; 61 -> risk
```

- [ ] **Step 3: Run** `uv run pytest tests/unit/test_rules.py -v` — Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** — Expected: PASS.
- [ ] **Step 6: Commit** `feat: feasibility rules engine and core rules`.

---

### Task 4: LLM interface and fake

**Files:**
- Create: `src/trellis/llm.py`
- Test: `tests/unit/test_llm_fake.py`

**Interfaces — Produces:**

```python
class RequirementDraft(BaseModel): text: str; location: str
class RequirementChange(BaseModel): kind: Literal["added","changed","contradicted"]; text: str; location: str; replaces: str | None = None
class MappingProposal(BaseModel): requirement_ids: list[str]; catalogue_id: str; instance_name: str; rationale: str; assumptions: list[str] = []
class LLM(Protocol):
    def extract_requirements(self, document: Path) -> list[RequirementDraft]: ...
    def compare_requirements(self, existing: list[Requirement], drafts: list[RequirementDraft]) -> list[RequirementChange]: ...
    def map_requirements(self, requirements: list[Requirement], components: list[Component]) -> list[MappingProposal]: ...
    def answer_question(self, question: str, manifest: Manifest, documents: list[Path]) -> str: ...
    def draft_prose(self, section: str, manifest: Manifest) -> str: ...
class FakeLLM:
    def __init__(self, extractions: dict[str, list[RequirementDraft]] = {}, changes: list[RequirementChange] = [], mappings: list[MappingProposal] = [], answer: str = "fake answer", prose: str = "fake prose")
    calls: list[str]            # method names in call order
```

`FakeLLM.extract_requirements` looks up by `document.name` and returns `[]` for unknown names. `draft_prose` returns `f"{prose} [{section}]"`.

- [ ] **Step 1: Write the failing test** — `FakeLLM` satisfies `LLM` (`isinstance` with `runtime_checkable`), returns canned data, returns `[]` for an unknown file, and records `calls`.
- [ ] **Step 2: Run** `uv run pytest tests/unit/test_llm_fake.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: LLM interface and fake`.

---

### Task 5: Interview logic

**Files:**
- Create: `src/trellis/interview.py`
- Test: `tests/unit/test_interview.py`

**Interfaces — Consumes:** Tasks 1, 2, 4. **Produces:**

```python
ROUTE_ORDER = ["gcp-mcp", "vendor-mcp", "ge-native", "integration-connectors", "self-hosted-mcp", "none"]
class InterviewError(Exception): ...
@dataclass
class PendingQuestion: instance: ComponentInstance; question: Question
    @property
    def is_shared(self) -> bool
def pending_questions(m: Manifest, cat: Catalogue) -> list[PendingQuestion]
def apply_answer(m: Manifest, pq: PendingQuestion, value: str) -> None
def validate_proposal(m: Manifest, cat: Catalogue, p: MappingProposal) -> str | None    # None if valid, else reason
def sort_proposals(proposals: list[MappingProposal], cat: Catalogue) -> list[MappingProposal]
def apply_mapping(m: Manifest, p: MappingProposal, today: date, alternatives: list[MappingProposal] = []) -> ComponentInstance
def reopen_assumptions(m: Manifest, related_id: str) -> list[Assumption]
def resolve_assumption(m: Manifest, assumption_id: str, status: Literal["confirmed","rejected"], by: str, today: date) -> None
def clear_answers(m: Manifest, instance_name: str) -> None
def unmapped_requirements(m: Manifest) -> list[Requirement]
```

Behaviour:
- `pending_questions`: instances in manifest order, questions in catalogue order. A question with `shared` is pending only if its key is absent from `m.shared_answers`, and appears once (first instance that asks it). A non-shared question is pending if its id is absent from `instance.answers`.
- `apply_answer`: empty value with a `default` uses the default; a `choice` value not in `options` raises `InterviewError`; writes to `shared_answers[question.shared]` or `instance.answers[question.id]`.
- `validate_proposal` reasons: unknown `catalogue_id`; `instance_name` not matching `NAME_RE`; `instance_name` already used; any requirement id not active in the manifest.
- `sort_proposals`: stable sort by `ROUTE_ORDER` index of the entry's `route`.
- `apply_mapping`: appends the instance; each string in `p.assumptions` becomes an open blocking `Assumption` with `related_ids = requirement_ids + [instance_name]`; when `alternatives` is non-empty, appends a `Decision` with `topic=f"Integration route for {', '.join(p.requirement_ids)}"`, `choice=p.catalogue_id`, `rationale` listing the alternatives' catalogue ids.
- `reopen_assumptions`: every assumption whose `related_ids` contains `related_id` and whose status is not `open` becomes `open` with `confirmed_by`/`confirmed_on` cleared; returns those changed.

- [ ] **Step 1: Write the failing tests**

```python
def test_shared_question_asked_once():
    m = manifest_with(ci("w1", "dummy.widget"), ci("w2", "dummy.widget"))
    qs = pending_questions(m, cat)
    assert [(q.instance.instance_name, q.question.id) for q in qs] == [("w1","colour"), ("w1","owner"), ("w2","colour")]

def test_apply_answer_writes_shared_and_instance()
def test_invalid_choice_rejected():            # pytest.raises(InterviewError)
def test_empty_answer_uses_default()

@pytest.mark.parametrize("name", ["../evil", "A", "has space", "x" * 41, "a/b", ""])
def test_unsafe_instance_name_rejected(name):
    assert validate_proposal(m, cat, proposal(instance_name=name)) is not None

def test_unknown_catalogue_id_and_unknown_requirement_rejected()
def test_duplicate_instance_name_rejected()
def test_sort_proposals_follows_route_order()
def test_apply_mapping_creates_blocking_assumptions_and_route_decision()
def test_reopen_assumptions_resets_confirmed()
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_interview.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: interview logic`.

---

### Task 6: Document rendering

**Files:**
- Create: `src/trellis/docs.py`, `src/trellis/doc_templates/{assessment,architecture,assumptions,traceability}.md.j2`
- Test: `tests/unit/test_docs.py`

**Interfaces — Produces:**

```python
def render_assessment(m: Manifest, cat: Catalogue, summary: str = "") -> str
def render_architecture(m: Manifest, cat: Catalogue, overview: str = "") -> str
def render_assumptions(m: Manifest) -> str
def render_traceability(m: Manifest) -> str
```

Content decisions:
- **assessment.md** sections in order: `# Assessment: {client} / {engagement}`, `## Summary` (the `summary` text), `## Risks` (table: Severity, Rule, Finding, Evidence, Source, Acknowledged; "No risks found." when empty), `## Proposed components` (table: Instance, Component title, Route, Stage with verified date, Requirements), `## Unmapped requirements`, `## Open assumptions`.
- **architecture.md**: `## Overview` (the `overview` text), `## Components` (one subsection per instance: title, description, route, answers as a list), `## Decisions` (table), `## Manual steps` (for each instance, the entry's `manual_steps`, prefixed with the instance name; section omitted when none).
- **assumptions.md**: table of id, statement, status, blocking, confirmed by, confirmed on, related.
- **traceability.md**: one row per requirement, including superseded ones: id, text, source (`document filename, location`), component instances, status. Status is `addressed` when an active requirement has a component, `not addressed` when active without one, otherwise the requirement's own status with `→ {superseded_by}`.
- Pipe characters and newlines in cell text are escaped (`\|`, space) so tables do not break.

- [ ] **Step 1: Write the failing tests**

```python
def test_traceability_statuses():
    out = render_traceability(m)       # m: R-001 mapped, R-002 unmapped, R-003 superseded by R-004
    assert "| R-001 |" in out and "addressed" in row(out, "R-001")
    assert "not addressed" in row(out, "R-002")
    assert "superseded → R-004" in row(out, "R-003")

def test_table_cells_escape_pipes_and_newlines()
def test_assessment_lists_risks_by_severity_and_unmapped()
def test_assessment_with_no_risks_says_so()
def test_architecture_includes_manual_steps_and_decisions()
def test_assumptions_table()
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_docs.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** with a Jinja2 `PackageLoader("trellis", "doc_templates")`, `trim_blocks`, `lstrip_blocks`, `keep_trailing_newline`, and a `cell` filter for escaping.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: assessment and scaffold documents`.

---

### Task 7: Generator base, template generator, `generate_all`

**Files:**
- Create: `src/trellis/generators/{__init__.py,base.py,template.py}`, `tests/fixtures/packs/dummy/templates/_repo/SUMMARY.md.j2`, `tests/fixtures/packs/dummy/components/gadget.yaml` (`dummy.gadget`, `generator: none`)
- Test: `tests/unit/test_generators.py`

**Interfaces — Produces:**

```python
# base.py
class GenerationError(Exception): ...
class Generator(Protocol):
    name: str
    def version(self) -> str: ...
    def generate(self, instance: ComponentInstance, entry: Component, manifest: Manifest, catalogue: Catalogue, out_dir: Path) -> None: ...
def generate_all(manifest: Manifest, catalogue: Catalogue, out_dir: Path, generators: dict[str, Generator], overview: str = "") -> dict[str, str]
# template.py
def render_tree(template_dir: Path, out_dir: Path, context: dict) -> None
class TemplateGenerator:  name = "template"
def default_context(manifest: Manifest, catalogue: Catalogue) -> dict     # keys: manifest, shared, catalogue, instances_of
```

Behaviour:
- `render_tree`: walks `template_dir`; every path segment is rendered as a Jinja2 string; files ending `.j2` are rendered (suffix stripped), others copied byte-for-byte. Jinja2 `StrictUndefined`. A rendered relative path that is absolute or contains `..` raises `GenerationError`. Existing files are overwritten.
- Context for a per-instance template: `default_context` plus `component` (the instance), `answers` (`instance.answers`), `entry`. `instances_of(prefix)` returns instances whose `catalogue_id` equals or starts with `prefix + "."`.
- `generate_all`, in order: (1) create a temp directory beside `out_dir`; (2) for each instance in manifest order: `agents_cli` → `generators["agents_cli"]`; `template` → `generators["template"]`; `composed` → nothing; `none` → write `docs/stubs/<instance_name>.md` containing the entry title, description, answers, and the line `No template exists for this component yet.`; (3) for each pack with at least one instance in the manifest and a `templates/_repo/` directory, `render_tree` it with `default_context` plus `pack`; (4) write `docs/architecture.md`, `docs/assumptions.md`, `docs/traceability.md` via Task 6, passing `overview` to `render_architecture`; (5) write `.trellis/scaffold.yaml` with pack versions, generator versions and `manifest.snapshot()`; (6) copy the temp tree into `out_dir` and delete the temp directory. Returns generator versions for generators used. Any exception: delete the temp directory, leave `out_dir` untouched, raise `GenerationError` naming the instance.

- [ ] **Step 1: Write the failing tests**

```python
def test_render_tree_renders_paths_and_j2(tmp_path):
    # widget template -> tmp/widgets/w1/README.md containing the colour answer
def test_render_tree_rejects_traversal(tmp_path):      # template dir with segment "{{ '..' }}" -> GenerationError
def test_undefined_variable_fails(tmp_path)
def test_generate_all_writes_components_repo_template_docs_and_stub(tmp_path):
    versions = generate_all(m, cat, out, {"template": TemplateGenerator()})
    assert (out / "widgets/w1/README.md").exists() and (out / "SUMMARY.md").exists()
    assert (out / "docs/stubs/g1.md").read_text().count("No template exists") == 1
    assert (out / "docs/traceability.md").exists() and (out / ".trellis/scaffold.yaml").exists()
    assert "template" in versions
def test_failure_leaves_out_dir_untouched(tmp_path):
    # generator that raises on second instance; out_dir pre-populated with a marker file; marker intact, no new files, no temp dir left
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_generators.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.** `TemplateGenerator.version()` returns the trellis package version.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: template generator and scaffold assembly`.

---

### Task 8: agents-cli generator

**Files:**
- Create: `src/trellis/generators/agents_cli.py`
- Test: `tests/unit/test_agents_cli_generator.py`, `tests/integration/test_agents_cli_real.py`

**Interfaces — Consumes:** `proc.run`, `render_tree`, `default_context`. **Produces:**

```python
AGENTS_CLI = ["uvx", "google-agents-cli@1.13.0"]
DEPLOYMENT_TARGETS = {"agentic.adk-agent-runtime": "agent_runtime", "agentic.adk-agent-cloud-run": "cloud_run"}
class AgentsCliGenerator:
    name = "agents_cli"
    def version(self) -> str            # "1.13.0"
    def generate(self, instance, entry, manifest, catalogue, out_dir) -> None
```

Behaviour of `generate`:
1. Run `AGENTS_CLI + ["create", instance.instance_name, "-y", "-s", "-d", <target>, "--cicd-runner", "skip", "--region", instance.answers.get("region", "us-central1"), "-o", str(out_dir / "agents")]` through `proc.run` with env `AGENTS_CLI_TELEMETRY=0`. Target comes from `DEPLOYMENT_TARGETS[entry.id]`; an unknown id raises `GenerationError`.
2. Verify `out_dir/agents/<instance_name>/app/agent.py` exists, else `GenerationError` including the tool's stderr.
3. Read the model id with regex `^MODEL = "([^"]+)"` (multiline) from that file; not found → `GenerationError`.
4. If `entry.template` is set, `render_tree(pack_path / "templates" / entry.template, out_dir, context)` where context is the per-instance context plus `agent_model` (from step 3), `agent_name` (`instance_name` with `-` → `_`), and `tools` (instances whose `answers.get("agent") == instance.instance_name`).
5. A `CalledProcessError` becomes `GenerationError` carrying stderr.

- [ ] **Step 1: Write the failing unit tests** — monkeypatch `trellis.proc.run` with a fake that records args and writes a minimal `agents/<name>/app/agent.py` containing `MODEL = "m-1"`:

```python
def test_command_line_and_env(tmp_path):
    assert calls[0].args[:3] == ["uvx", "google-agents-cli@1.13.0", "create"]
    assert ["-d", "agent_runtime"] == slice_after(calls[0].args, "-d") and "--cicd-runner" in calls[0].args
    assert calls[0].env["AGENTS_CLI_TELEMETRY"] == "0"
def test_cloud_run_target()
def test_overlay_gets_model_name_and_tools(tmp_path):     # overlay template writes those values; assert rendered
def test_missing_agent_py_raises(tmp_path)
def test_missing_model_line_raises(tmp_path)
def test_process_failure_becomes_generation_error(tmp_path)
```

- [ ] **Step 2: Write the integration test** (`@pytest.mark.integration`): real run for one `agentic.adk-agent-runtime` instance into `tmp_path`; assert `agents/<name>/app/agent.py`, `agents/<name>/pyproject.toml` and `agents/<name>/deployment/terraform` exist and `.github` does not exist under the agent directory.
- [ ] **Step 3: Run** `uv run pytest tests/unit/test_agents_cli_generator.py -v` — Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** unit tests — Expected: PASS. Then `uv run pytest -m integration tests/integration/test_agents_cli_real.py -v` — Expected: PASS (needs network). If `--cicd-runner skip` still writes `.github` inside the agent directory, delete that directory in `generate` and keep the assertion.
- [ ] **Step 6: Commit** `feat: agents-cli generator`.

---

### Task 9: Scaffold gate, scaffold, and update

**Files:**
- Create: `src/trellis/update.py`
- Test: `tests/unit/test_update.py`

**Interfaces — Consumes:** `generate_all`, `diff_snapshots`, `proc.run`. **Produces:**

```python
BASELINE = "trellis/baseline"
class ScaffoldError(Exception): ...
@dataclass
class UpdateResult: branch: str; conflicts: list[str]; removed: list[str]
def scaffold_blockers(m: Manifest) -> list[str]
def scaffold(m: Manifest, cat: Catalogue, repo: Path, generators: dict[str, Generator], today: date, overview: str = "") -> None
def plan_update(m: Manifest) -> ComponentDiff
def apply_update(m: Manifest, cat: Catalogue, generators: dict[str, Generator], today: date) -> UpdateResult
```

Behaviour:
- `scaffold_blockers`: one line per open assumption with `blocking=True` (`"Assumption A-003 is open: <statement>"`) and per unacknowledged risk of severity `blocker` (`"Blocker <rule_id> not acknowledged: <message>"`).
- `scaffold`: raise `ScaffoldError` if `scaffold_blockers` is non-empty, if `m.components` is empty, or if `repo` exists and contains anything. Otherwise: `generate_all` into `repo`; `git init`; `git checkout -b trellis/baseline`; `git add -A`; `git commit -m "trellis: baseline"`; `git checkout -b main`. `overview` is passed to `generate_all`. Then set `m.scaffold` (absolute `repo_path`, `generated_on=today`, versions, `snapshot=m.snapshot()`, `overview`). `apply_update` passes `m.scaffold.overview` to `generate_all`, so the architecture overview survives regeneration. If generation fails, `repo` must not exist afterwards unless it existed before.
- `plan_update`: `diff_snapshots(m.scaffold.snapshot, m.snapshot())`; `ScaffoldError` if `m.scaffold` is `None`.
- `apply_update`: `ScaffoldError` if blockers exist, the diff is empty, `git status --porcelain` is non-empty, or the current branch is `trellis/baseline`. Otherwise:
  1. Record the current branch as the working branch.
  2. `git worktree add <tmp> trellis/baseline`; delete everything in the worktree except `.git`; `generate_all` into it; `git add -A`; `git commit -m "trellis: baseline <today>"`; `git worktree remove --force <tmp>`.
  3. Branch name `trellis/update-<YYYY-MM-DD>`, adding `-2`, `-3`… if it exists. `git checkout -b <branch>` from the working branch.
  4. `git merge trellis/baseline --no-edit`. On non-zero exit, collect `git diff --name-only --diff-filter=U` as conflicts and leave the merge in progress.
  5. Update `m.scaffold.snapshot`, `generated_on`, versions. Return `UpdateResult` with `removed` = removed instance names from the diff.
- Git calls use `proc.run(..., cwd=repo)`. The merge call must tolerate a non-zero exit (catch `CalledProcessError`).

- [ ] **Step 1: Write the failing tests** — real git in `tmp_path` using the dummy pack and `TemplateGenerator`; `conftest.py` sets `GIT_AUTHOR_NAME/EMAIL` and `GIT_COMMITTER_NAME/EMAIL` for the session:

```python
def test_blockers_listed():       # open blocking assumption + unacknowledged blocker risk -> 2 lines; acknowledged/non-blocking -> 0
def test_scaffold_creates_baseline_and_main(tmp_path):
    scaffold(m, cat, repo, gens, D)
    assert branches(repo) == {"main", "trellis/baseline"} and current_branch(repo) == "main"
    assert m.scaffold.snapshot.components[0].instance_name == "w1"
def test_scaffold_refuses_non_empty_dir(tmp_path):
    (repo / "keep.txt").write_text("x"); pytest.raises(ScaffoldError); assert list(repo.iterdir()) == [repo / "keep.txt"]
def test_scaffold_refuses_with_blockers(tmp_path)
def test_scaffold_failure_leaves_no_repo(tmp_path)
def test_update_adds_component_and_keeps_hand_edit(tmp_path):
    scaffold(...); edit_and_commit(repo, "NOTES.md", "team notes")
    m.components.append(ci("w2", "dummy.widget", colour="red"))
    res = apply_update(m, cat, gens, D2)
    assert res.branch == "trellis/update-2026-11-11" and res.conflicts == []
    assert (repo / "widgets/w2/README.md").exists() and (repo / "NOTES.md").read_text() == "team notes"
def test_update_surfaces_conflict(tmp_path):
    # team edits widgets/w1/README.md and commits; manifest changes w1 colour; conflicts == ["widgets/w1/README.md"]
def test_update_removed_component_reported(tmp_path):     # res.removed == ["w1"]; file gone on update branch when untouched by team
def test_update_refuses_dirty_tree(tmp_path)
def test_update_refuses_on_baseline_branch(tmp_path)
def test_update_refuses_when_nothing_changed(tmp_path)
def test_second_update_same_day_gets_suffix(tmp_path):    # branch == "trellis/update-2026-11-11-2"
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_update.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: scaffold and baseline-branch update`.

---

### Task 10: Session core, `/status`, `/ingest`

**Files:**
- Create: `src/trellis/io.py`, `src/trellis/session.py`, `tests/fixtures/sow_initial.txt`, `tests/fixtures/sow_followup.txt`
- Test: `tests/unit/test_session_ingest.py`

**Interfaces — Produces:**

```python
# io.py
class IO(Protocol):
    def show(self, markdown: str) -> None: ...
    def ask_choice(self, prompt: str, options: list[str]) -> str: ...
    def ask_text(self, prompt: str, default: str | None = None) -> str: ...
    def read_command(self) -> str | None: ...          # None = end of input
class ScriptedIO:                                       # test double
    def __init__(self, inputs: list[str]); shown: list[str]
    # each ask_* and read_command pops the next input; ask_choice asserts the input is one of options; exhausting inputs raises AssertionError naming the prompt
# session.py
class Session:
    def __init__(self, home: Path, catalogue: Catalogue, llm: LLM, generators: dict[str, Generator], io: IO, today: Callable[[], date] = date.today, operator: str = "")
    manifest: Manifest | None
    def open(self, client: str, engagement: str) -> None      # loads or creates <home>/<client>/<engagement>/engagement.yaml
    def cmd_status(self) -> None
    def cmd_ingest(self, files: list[Path]) -> None
    def dispatch(self, line: str) -> bool                      # False when the session should end
    def run(self) -> None
```

Behaviour:
- `open`: `client` and `engagement` must match `NAME_RE` (else show an error and do nothing). Creates the directory and `documents/`.
- `dispatch`: a line starting with `/` is split with `shlex.split(posix=False)` and quotes stripped (Windows paths with backslashes and spaces must survive); unknown commands show the command list. Commands registered in this task: `/status`, `/ingest`, `/quit`. Any command before an engagement is open shows `Open an engagement first.`.
- `cmd_ingest(files)` for each file: missing file → show error, continue. Compute sha256; if a document with that hash exists → show `Already ingested: <name>` and continue. Copy to `documents/`, add `Document` (id via `next_id("D", ...)`), call `llm.extract_requirements`.
  - Zero drafts → show `No requirements found in <name>. If this is a scanned document, supply a text version.`; the document stays recorded; continue.
  - First requirements in the engagement: show them numbered; `ask_choice("Accept these requirements?", ["all", "review", "none"])`. `review` asks per draft `["accept", "edit", "reject"]`; `edit` uses `ask_text` with the draft text as default.
  - Engagement already has requirements: call `llm.compare_requirements(active, drafts)`; show the changes grouped by kind; for each, `ask_choice(..., ["apply", "skip"])`. Applying `added` adds a requirement. Applying `changed`/`contradicted` with a valid `replaces` supersedes it, moves the old id to the new id in every component's `requirement_ids`, calls `reopen_assumptions` for the old id, and for each affected component asks `ask_choice(f"Re-ask questions for {name}?", ["yes", "no"])`, clearing its answers on `yes`. A `replaces` that is not an active requirement is treated as `added`.
  - Save the manifest after each confirmed change.
- `cmd_status`: shows counts and lists — active requirements, components, open assumptions, risks by severity, scaffold state, and one suggested next command (`/ingest` when no requirements; `/assess` when unmapped requirements or pending questions exist; `/scaffold` when no blockers and no scaffold; `/update` when `plan_update` is non-empty).

- [ ] **Step 1: Write the fixtures** — two short plain-text SOWs (the fake LLM keys on file name, so content is for humans): initial asks for an internal assistant over SharePoint and BigQuery in the EU; follow-up adds Jira and changes the SharePoint requirement to federated search only.
- [ ] **Step 2: Write the failing tests**

```python
def test_first_ingest_accept_all(tmp_path):
    s = session(tmp_path, llm=FakeLLM(extractions={"sow_initial.txt": [draft("Search SharePoint"), draft("Query BigQuery")]}), inputs=["all"])
    s.open("acme", "assistant"); s.cmd_ingest([FIX / "sow_initial.txt"])
    assert [r.id for r in s.manifest.requirements] == ["R-001", "R-002"]
    assert (tmp_path / "acme/assistant/documents/sow_initial.txt").exists()
    assert load(tmp_path / "acme/assistant/engagement.yaml").requirements[1].text == "Query BigQuery"

def test_review_edit_and_reject(tmp_path):        # inputs ["review", "edit", "Search SharePoint Online", "reject"] -> one requirement with edited text
def test_same_file_twice_is_ignored(tmp_path):    # "Already ingested" shown; no duplicate documents or requirements
def test_zero_requirements_message(tmp_path):     # unknown file -> "No requirements found" shown; requirements == []; manifest loads
def test_missing_file_reports_and_continues(tmp_path)
def test_followup_supersedes_relinks_and_reopens(tmp_path):
    # existing: R-001 mapped to instance "sp" with a confirmed assumption related to R-001
    # changes: changed(replaces="R-001"), added; inputs ["apply", "yes", "apply"]
    assert s.manifest.requirements[0].status == "superseded"
    assert s.manifest.component("sp").requirement_ids == ["R-003"] and s.manifest.component("sp").answers == {}
    assert s.manifest.assumptions[0].status == "open"
def test_change_with_unknown_replaces_is_added(tmp_path)
def test_dispatch_handles_quoted_windows_path(tmp_path):   # '/ingest "C:\\Some Dir\\sow.pdf"' -> cmd_ingest receives Path("C:\\Some Dir\\sow.pdf")
def test_command_before_open(tmp_path)
def test_invalid_engagement_name_rejected(tmp_path)
```

- [ ] **Step 3: Run** `uv run pytest tests/unit/test_session_ingest.py -v` — Expected: FAIL.
- [ ] **Step 4: Implement `io.py` (protocol and `ScriptedIO` only) and `session.py`.**
- [ ] **Step 5: Run** — Expected: PASS.
- [ ] **Step 6: Commit** `feat: session core with ingest and status`.

---

### Task 11: `/assess`, `/revisit`, free-text questions

**Files:**
- Modify: `src/trellis/session.py`
- Test: `tests/unit/test_session_assess.py`

**Interfaces — Produces:** `Session.cmd_assess() -> None`, `Session.cmd_revisit(target: str) -> None`, `Session.ask(question: str) -> None`.

Behaviour of `cmd_assess`:
1. If `unmapped_requirements` is non-empty, call `llm.map_requirements(unmapped, catalogue.components())`. Drop proposals where `validate_proposal` returns a reason, showing `Ignored proposal for <catalogue_id>: <reason>`. Group valid proposals by their sorted `requirement_ids` tuple and sort each group with `sort_proposals`.
2. For each group: show the options with title, route, stage and rationale. One option → `ask_choice(..., ["accept", "skip"])`. Several → `ask_choice` among the catalogue ids plus `"skip"`. Accepted → `apply_mapping` with the other group members as `alternatives`; save.
3. Loop `pending_questions` until empty: `choice` questions via `ask_choice`, `text` via `ask_text` with the question's default; `apply_answer`; save. An `InterviewError` is shown and the question repeated.
4. For each open assumption: `ask_choice(statement, ["confirm", "reject", "defer"])`; `confirm`/`reject` → `resolve_assumption` with `self.operator`; save.
5. `run_rules`; for each unacknowledged `blocker`, show it and `ask_choice("Acknowledge this blocker?", ["yes", "no"])`; save.
6. Write `assessment.md` beside the manifest using `render_assessment(m, cat, summary=llm.draft_prose("assessment-summary", m))`; show the risks table and the file path.

`cmd_revisit(target)`: `target` is `<instance_name>.<question_id>`, a shared key, or an assumption id. Removes that answer (or sets the assumption to `open`), then runs steps 3–6. Unknown target → show valid targets.

`ask(question)`: shows `llm.answer_question(question, manifest, document paths)`. `dispatch` routes any non-slash, non-empty line here. Register `/assess` and `/revisit`.

- [ ] **Step 1: Write the failing tests**

```python
def test_assess_maps_interviews_runs_rules_and_writes_file(tmp_path):
    # FakeLLM mappings: one proposal dummy.widget "w1" for R-001 with assumption "Client owns the widget"
    # inputs: "accept", colour "blue", owner "pat", assumption "confirm"
    assert s.manifest.component("w1").answers == {"colour": "blue"} and s.manifest.shared_answers == {"test.owner": "pat"}
    assert s.manifest.assumptions[0].status == "confirmed"
    assert any(r.rule_id == "dummy.blue-widget" for r in s.manifest.risks)
    assert "dummy.blue-widget" in (eng_dir / "assessment.md").read_text(encoding="utf-8")

def test_invalid_proposals_are_ignored_with_warning(tmp_path):
    # proposals: unknown catalogue id; instance_name "../x"; requirement "R-999" -> no components; three "Ignored proposal" lines shown
def test_alternatives_offered_in_route_order_and_decision_recorded(tmp_path)
def test_skip_leaves_requirement_unmapped_and_rule_reports_it(tmp_path)
def test_invalid_choice_answer_reasked(tmp_path)
def test_deferred_assumption_stays_open(tmp_path)
def test_blocker_acknowledgement_saved(tmp_path)          # needs a dummy blocker rule: add `dummy.red-widget` (blocker, colour == "red") to the fixture pack
def test_assess_is_rerunnable_without_duplicates(tmp_path)
def test_revisit_instance_answer(tmp_path); def test_revisit_shared_answer(tmp_path); def test_revisit_unknown_target(tmp_path)
def test_free_text_routed_to_answer_question(tmp_path):   # dispatch("what regions are mentioned?") -> "fake answer" shown
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_session_assess.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest tests/unit -v` — Expected: PASS (all unit tests).
- [ ] **Step 5: Commit** `feat: assess, revisit and document questions`.

---

### Task 12: `/scaffold`, `/update`, terminal IO, entry point

**Files:**
- Modify: `src/trellis/session.py`, `src/trellis/io.py`
- Test: `tests/unit/test_session_scaffold.py`

**Interfaces — Produces:** `Session.cmd_scaffold(repo: Path) -> None`, `Session.cmd_update() -> None`, `class TerminalIO(IO)`, `def main(argv: list[str] | None = None) -> int`.

Behaviour:
- `cmd_scaffold(repo)`: show `scaffold_blockers` and stop if any. Otherwise call `update.scaffold(..., overview=llm.draft_prose("architecture-overview", m))`; save the manifest; show the repo path, the stub list, and the manual steps. `ScaffoldError`/`GenerationError` are shown, not raised.
- `cmd_update()`: show `plan_update` (added, removed, changed, shared changed); `ask_choice("Apply this update?", ["yes", "no"])`; call `apply_update`; save; show the branch, conflicts (with `Resolve these, commit, and open a pull request.`), and removed components. Errors shown, not raised.
- `TerminalIO`: `show` prints Rich `Markdown`; `ask_choice` uses a prompt_toolkit radio-list dialog falling back to a numbered prompt when stdin is not a TTY; `ask_text` uses `prompt(default=...)`; `read_command` uses a `PromptSession` with prompt `trellis> ` and returns `None` on EOF or Ctrl-D; Ctrl-C clears the line.
- `main`: optional positional `<client>/<engagement>`. Without it, list existing engagements under `TRELLIS_HOME` plus `new`, and ask. Builds the catalogue, generators (`TemplateGenerator`, `AgentsCliGenerator`), and `GeminiLLM` (Task 13; until then import lazily and show the configuration error). Operator name from `git config user.name`, falling back to the OS user. On start, calls `cmd_status`. Returns 0.

- [ ] **Step 1: Write the failing tests** (dummy pack, `TemplateGenerator`, real git in `tmp_path`):

```python
def test_scaffold_blocked_shows_reasons_and_creates_nothing(tmp_path)
def test_scaffold_then_update_flow(tmp_path):
    s.cmd_scaffold(repo)
    assert "fake prose [architecture-overview]" in (repo / "docs/architecture.md").read_text(encoding="utf-8")
    assert s.manifest.scaffold is not None and git_status(repo) == ""
    # add a component through a second assess, then:
    s.cmd_update()                                   # input "yes"
    assert current_branch(repo).startswith("trellis/update-")
    assert "fake prose [architecture-overview]" in (repo / "docs/architecture.md").read_text(encoding="utf-8")
def test_update_declined_changes_nothing(tmp_path)   # input "no"
def test_update_without_scaffold_shows_error(tmp_path)
def test_main_lists_engagements_and_opens(tmp_path, monkeypatch):   # TRELLIS_HOME=tmp; inject ScriptedIO via a factory parameter; choose existing engagement; "/quit"
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_session_scaffold.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -v` — Expected: PASS. Then run `uv run trellis` in a terminal with `TRELLIS_HOME` set to a temp directory, create an engagement, run `/status` and `/quit`. Expected: status shown, clean exit.
- [ ] **Step 5: Commit** `feat: scaffold and update commands, terminal interface`.

---

### Task 13: Gemini implementation

**Files:**
- Create: `src/trellis/gemini.py`
- Test: `tests/unit/test_gemini.py`, `tests/integration/test_gemini_real.py`

**Interfaces — Produces:** `class GeminiLLM(LLM)` with `__init__(self, client=None, model: str | None = None)`; `class LLMConfigError(Exception)`.

Decisions:
- Client: `google.genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location=os.environ.get("GOOGLE_CLOUD_LOCATION", "global"))`. Missing `GOOGLE_CLOUD_PROJECT` or `TRELLIS_MODEL` → `LLMConfigError` naming the variable.
- Structured calls use `config={"response_mime_type": "application/json", "response_schema": <pydantic wrapper model>}` and validate the parsed result with pydantic; a validation failure retries once, then raises `LLMError`.
- Documents: `.pdf` sent as bytes part with `application/pdf`; `.docx` converted to text with python-docx (paragraphs and table cells, in order); `.txt`/`.md` read as text; any other suffix → `LLMError("Unsupported document type")`.
- `map_requirements` prompt includes, per component: id, title, description, signals, route. It instructs: propose every plausible route as separate proposals for the same requirement ids; `instance_name` lowercase letters, digits, hyphens; put anything the SOW does not state but the mapping relies on into `assumptions`; do not invent catalogue ids.
- `extract_requirements` prompt: one atomic, testable requirement per item, quoting or closely paraphrasing the document; `location` is the page or section heading; include non-functional requirements (region, residency, encryption, identity, user counts, load).
- Prompts live as module-level constants.

- [ ] **Step 1: Write the failing unit tests** with a stub client whose `models.generate_content` returns objects with `.text`:

```python
def test_missing_model_env_raises(monkeypatch):           # LLMConfigError matching "TRELLIS_MODEL"
def test_extract_parses_structured_json(tmp_path)
def test_invalid_json_retried_once_then_raises(tmp_path)   # stub returns garbage twice -> LLMError; call count == 2
def test_docx_text_extraction(tmp_path):                   # build a docx with a paragraph and a table; both appear in the prompt contents
def test_unsupported_suffix(tmp_path)
def test_map_prompt_lists_component_ids()
```

- [ ] **Step 2: Write the integration test** (`@pytest.mark.integration`, skipped unless `GOOGLE_CLOUD_PROJECT` and `TRELLIS_MODEL` are set): `extract_requirements(FIX / "sow_initial.txt")` returns at least 2 drafts.
- [ ] **Step 3: Run** `uv run pytest tests/unit/test_gemini.py -v` — Expected: FAIL.
- [ ] **Step 4: Implement**, and wire `GeminiLLM` into `main` (a `LLMConfigError` at startup is shown with the variable to set, exit code 2).
- [ ] **Step 5: Run** — Expected: PASS.
- [ ] **Step 6: Commit** `feat: Gemini-backed LLM`.

---

### Task 14: Agentic pack — components and rules

**Files:**
- Create: `src/trellis/packs/agentic/pack.yaml` (`name: agentic`, `version: 0.1.0`, `domain: agentic`), `components/*.yaml` (one file per component), `rules.py`
- Test: `tests/unit/test_agentic_pack.py`

**Shared answer keys** (each defined as a `choice` question with exactly these options wherever it is asked):

| key | options | asked by |
|---|---|---|
| `ge.location` | global, us, eu, other | ge-app |
| `ge.edition` | business, standard, plus, frontline, payg | ge-app |
| `identity.idp` | google, entra, other | ge-app |
| `security.cmek` | yes, no | ge-app, both agents |
| `security.data_residency` | none, us, eu, in-country | ge-app, both agents |
| `security.vpc_sc` | yes, no | ge-app |
| `ge.existing_data_stores` | yes, no | ge-app |
| `ge.custom_mcp_policy_confirmed` | yes, no | ge-connector.custom-mcp |

**Components.** `verified_on: 2026-11-10` for all. Stage `unknown` marks items where Google's sources conflict or carry no stage tag.

| id | generator / template | route | stage | source_url |
|---|---|---|---|---|
| `agentic.adk-agent-runtime` | agents_cli / `agent_overlay` | none | ga | https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/runtime |
| `agentic.adk-agent-cloud-run` | agents_cli / `agent_overlay` | none | ga | https://adk.dev/ |
| `agentic.ge-app` | composed | none | ga | https://docs.cloud.google.com/gemini/enterprise/docs/editions |
| `agentic.ge-agent-registration` | composed | none | ga | https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-adk-agent |
| `agentic.tool.gcp-mcp.bigquery` | composed | gcp-mcp | ga | https://docs.cloud.google.com/mcp/supported-products |
| `agentic.tool.gcp-mcp.cloud-storage` | composed | gcp-mcp | unknown | https://docs.cloud.google.com/mcp/supported-products |
| `agentic.tool.vendor-mcp.atlassian` | composed | vendor-mcp | ga | https://developer.atlassian.com/cloud/rovo-mcp/ |
| `agentic.tool.vendor-mcp.salesforce` | composed | vendor-mcp | ga | https://developer.salesforce.com/blogs/2026/04/salesforce-hosted-mcp-servers-are-now-generally-available |
| `agentic.tool.vendor-mcp.github` | composed | vendor-mcp | ga | https://github.com/github/github-mcp-server |
| `agentic.tool.mcp-toolbox` | template / `mcp_toolbox` | self-hosted-mcp | unknown | https://github.com/googleapis/mcp-toolbox |
| `agentic.ge-connector.drive` | composed | ge-native | ga | https://docs.cloud.google.com/gemini/enterprise/docs/connectors/connect-third-party-data-source |
| `agentic.ge-connector.sharepoint` | composed | ge-native | ga | https://docs.cloud.google.com/gemini/enterprise/docs/connectors/ms-sharepoint |
| `agentic.ge-connector.confluence-cloud` | composed | ge-native | ga | https://docs.cloud.google.com/gemini/enterprise/docs/connectors/confluence-cloud |
| `agentic.ge-connector.jira-cloud` | composed | ge-native | ga | https://docs.cloud.google.com/gemini/enterprise/docs/release-notes |
| `agentic.ge-connector.servicenow` | composed | ge-native | ga | https://docs.cloud.google.com/gemini/enterprise/docs/connectors/servicenow |
| `agentic.ge-connector.salesforce` | none | ge-native | unknown | https://docs.cloud.google.com/gemini/enterprise/docs/connectors/salesforce |
| `agentic.ge-connector.custom-mcp` | none | ge-native | unknown | https://docs.cloud.google.com/gemini/enterprise/docs/connectors/custom-mcp-server/import-govern-mcp-server-agent-registry |
| `agentic.tool.vendor-mcp.slack` | none | vendor-mcp | unknown | https://docs.slack.dev/ai/slack-mcp-server/ |
| `agentic.tool.vendor-mcp.servicenow` | none | vendor-mcp | unknown | https://newsroom.servicenow.com/press-releases/details/2026/ServiceNow-opens-its-full-system-of-action-to-every-AI-Agent-in-the-enterprise/default.aspx |
| `agentic.tool.vendor-mcp.workday` | none | vendor-mcp | unknown | https://doc.workday.com/admin-guide/en-us/workday-ai/agents/external-agents/connect-an-external-agent-with-workday-mcp.html |
| `agentic.tool.vendor-mcp.box` | none | vendor-mcp | unknown | https://developer.box.com/guides/box-mcp |
| `agentic.tool.vendor-mcp.notion` | none | vendor-mcp | unknown | https://developers.notion.com/guides/mcp/get-started-with-mcp |
| `agentic.integration-connector.sap` | none | integration-connectors | ga | https://docs.cloud.google.com/integration-connectors/docs/connector-reference-overview |
| `agentic.integration-connector.workday` | none | integration-connectors | ga | https://docs.cloud.google.com/integration-connectors/docs/connector-reference-overview |
| `agentic.a2a-agent-external` | none | none | unknown | https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-a2a-agent |
| `agentic.workflow-builder-agent` | none | none | ga | https://docs.cloud.google.com/gemini/enterprise/docs/agent-designer |

**Per-component (non-shared) questions:**
- Both agents: `region` (text, default `us-central1`), `google_search_grounding` (choice yes/no), `expected_qpm` (text, default `10`, "Expected peak queries per minute"), `purpose` (text, "One sentence: what does this agent do?").
- `ge-agent-registration`: `agent` (text, "Instance name of the agent to register"), `user_oauth` (choice yes/no).
- Every `agentic.tool.*`: `agent` (text, "Instance name of the agent that uses this tool"), `mcp_url` (text). Defaults for `mcp_url`: bigquery `https://bigquery.googleapis.com/mcp`; atlassian `https://mcp.atlassian.com/v2/mcp`; github `https://api.githubcopilot.com/mcp/`; no default for cloud-storage, salesforce, mcp-toolbox (the operator supplies the URL).
- `mcp-toolbox` adds: `database` (choice: alloydb, cloud-sql-postgres, cloud-sql-mysql, spanner, bigquery, postgres, other).
- `ge-connector.sharepoint`, `confluence-cloud`, `jira-cloud`, `servicenow`: `mode` (choice ingestion/federated), `actions` (choice yes/no). `ge-connector.drive`: none beyond shared.
- `manual_steps` (exact text): every vendor MCP tool — `Register an OAuth client with the vendor and configure tool authentication in app/trellis_tools.py.`; every `ge-connector.*` — `Create the connector's OAuth or app registration in the source system and place the credentials in Secret Manager.`; `ge-app` — `Import default_assistant with terraform import before the first apply (see infra/README.md).`; both agents — `Implement the Model Armor check in app/trellis_guard.py; console settings do not cover custom agents.`

**Rules** (`rules.py`; evidence is the instance name unless stated):

| id | severity | condition | source_url |
|---|---|---|---|
| `agentic.cmek-global` | blocker | `security.cmek == yes` and `ge.location == global` [evidence `ge.location=global`] | https://docs.cloud.google.com/gemini/enterprise/docs/cmek |
| `agentic.residency-search-grounding` | blocker | `security.data_residency != none` (and answered) and an agent instance has `google_search_grounding == yes` | https://docs.cloud.google.com/gemini/enterprise/docs/compliance-security-controls |
| `agentic.m365-ingestion-needs-entra-wif` | blocker | a `ge-connector.sharepoint` instance has `mode == ingestion` and `identity.idp` is answered and not `entra` | https://docs.cloud.google.com/gemini/enterprise/docs/configure-identity-provider |
| `agentic.workspace-needs-google-identity` | blocker | a `ge-connector.drive` instance exists and `identity.idp` is answered and not `google` | same |
| `agentic.frontline-agent-registration` | high | `ge.edition == frontline` and a `ge-agent-registration` instance exists | https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-adk-agent |
| `agentic.connector-location` | blocker | `ge.location == other` and any `agentic.ge-connector` instance exists | https://docs.cloud.google.com/gemini/enterprise/docs/locations |
| `agentic.vpc-sc-existing-data-stores` | high | `security.vpc_sc == yes` and `ge.existing_data_stores == yes` [evidence `ge.existing_data_stores=yes`] | https://docs.cloud.google.com/gemini/enterprise/docs/use-vpc-service-controls |
| `agentic.agent-runtime-quota` | medium | an `adk-agent-runtime` instance has integer `expected_qpm > 90` (non-numeric is ignored) | https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/agent-quotas |
| `agentic.region-mismatch` | blocker | a `ge-agent-registration` instance's `agent` names an `adk-agent-runtime` instance whose `region` does not start with `us-` when `ge.location == us`, or `europe-` when `ge.location == eu` | https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-adk-agent |
| `agentic.registration-target-missing` | high | a `ge-agent-registration` or `agentic.tool` instance's `agent` answer names no agent instance in the manifest | — |
| `agentic.custom-mcp-policy` | medium | a `ge-connector.custom-mcp` instance exists and `ge.custom_mcp_policy_confirmed != yes` | https://docs.cloud.google.com/gemini/enterprise/docs/connectors/custom-mcp-server/import-govern-mcp-server-agent-registry |

Messages are one plain sentence stating the constraint and what to change (for example: `CMEK is not available in the global location; choose the us or eu multi-region or drop the CMEK requirement.`).

- [ ] **Step 1: Write the failing tests** — `load_catalogue()` loads the pack with no `CatalogueError` (components with templates not yet written are created in Task 15; in this task set their `generator`/`template` as specified and create empty template directories with a `.gitkeep`); every component has a stage and `verified_on`; then for each rule one firing and one non-firing manifest, e.g.:

```python
def test_m365_ingestion_rule():
    m = manifest_with(ci("sp", "agentic.ge-connector.sharepoint", mode="ingestion"), shared={"identity.idp": "google"})
    assert fired(m, "agentic.m365-ingestion-needs-entra-wif") == ["sp"]
    m.shared_answers["identity.idp"] = "entra";  assert fired(m, "agentic.m365-ingestion-needs-entra-wif") == []
def test_m365_rule_silent_when_idp_unanswered()
def test_quota_boundary():          # "90" -> no risk; "91" -> risk; "lots" -> no risk
def test_region_mismatch():         # ge.location us + region europe-west1 -> risk; us-central1 -> none; ge.location global -> none
def test_every_rule_with_platform_claim_has_source_url()   # all agentic.* rules except registration-target-missing
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_agentic_pack.py -v` — Expected: FAIL.
- [ ] **Step 3: Write the component files and `rules.py`.** Signals: 3–6 plain phrases a SOW would use for each component.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: agentic pack catalogue and feasibility rules`.

---

### Task 15: Agentic pack — templates

**Files:**
- Create under `src/trellis/packs/agentic/templates/`:
  - `agent_overlay/agents/{{ component.instance_name }}/app/{agent.py.j2,trellis_tools.py.j2,trellis_guard.py}`
  - `mcp_toolbox/connectors/{{ component.instance_name }}/{tools.yaml.j2,README.md.j2}`
  - `_repo/README.md.j2`, `_repo/.gitignore`, `_repo/.github/workflows/{checks.yaml.j2,deploy.yaml.j2}`, `_repo/scripts/register_agents.sh.j2`, `_repo/infra/README.md.j2`, `_repo/infra/ge-agent-platform/{0-prereqs,1-apps}/**` (vendored), `_repo/infra/ge-agent-platform/VENDORED.md`, `_repo/infra/ge-agent-platform/1-apps/trellis.auto.tfvars.j2`
- Test: `tests/unit/test_agentic_templates.py`, `tests/integration/test_agentic_terraform.py`

**Decisions:**
- **Vendoring:** clone `https://github.com/GoogleCloudPlatform/genai-factory` and check out the commit whose short hash is `4c94dbf` ("chore: update Cloud Foundation Fabric to v60.0.0"). Copy `ge-agent-platform/0-prereqs` and `ge-agent-platform/1-apps` unchanged, excluding `.terraform`. Copy the repo `LICENSE` beside them. `VENDORED.md` records repo URL, full commit hash (`git rev-parse HEAD`), date, licence. None of the vendored files may end in `.j2`.
- **`trellis.auto.tfvars.j2`:** before writing, read the vendored `1-apps/variables.tf` for the exact shapes of `gemini_enterprise_apps` and `gemini_enterprise_data_connectors`, and `1-apps/README.md` for examples. Render one app per `agentic.ge-app` instance (key = instance name; location from `shared["ge.location"]`) and one connector per `agentic.ge-connector.*` instance with a template (data source: drive → the blueprint's Google Drive value; sharepoint → `sharepoint`; confluence-cloud, jira-cloud, servicenow → the blueprint's values), attached to every `ge-app` instance. Federated versus ingestion follows the `mode` answer. Values Trellis cannot know (tenant ids, instance URLs, secret names) are rendered as `"REPLACE_ME"` with a trailing `# trellis: manual` comment. If `shared["ge.location"]` is `other`, render `"REPLACE_ME"`.
- **`agent.py.j2`:** keep the upstream Apache header. `MODEL = "{{ agent_model }}"`; `root_agent = Agent(name="{{ agent_name }}", model=Gemini(model=MODEL, retry_options=types.HttpRetryOptions(attempts=3)), instruction=<the `purpose` answer wrapped in a short instruction>, tools=TRELLIS_TOOLS, before_model_callback=check_prompt)`; `app = App(root_agent=root_agent, name="app")`. The `purpose` text is emitted with the `tojson` filter so quotes cannot break the file. When `google_search_grounding == yes`, emit a comment block stating that ADK built-in search cannot share an agent with other tools and must be wrapped in its own agent via `AgentTool`; do not add the tool.
- **`trellis_tools.py.j2`:** `TRELLIS_TOOLS = [...]` with one `McpToolset(connection_params=StreamableHTTPConnectionParams(url=<mcp_url via tojson>))` per item in `tools`, each preceded by a comment naming the tool instance and catalogue id; for `vendor-mcp` routes add `# trellis: manual — configure OAuth for this server`. An empty or missing `mcp_url` renders `"REPLACE_ME"`. Confirm the import path for `McpToolset` and `StreamableHTTPConnectionParams` against the `google-adk` version pinned in a generated agent's `pyproject.toml` (run the Task 8 integration generation, `uv sync` in the agent directory, and import them) and use what that version exposes.
- **`trellis_guard.py`:** `def check_prompt(callback_context, llm_request): return None` with a docstring stating it is the Model Armor call-site and currently passes everything through.
- **`mcp_toolbox`:** `tools.yaml.j2` with a `sources` entry of the kind matching the `database` answer and placeholder connection fields; README with the manual deploy steps and the note that the image reference must be taken from the MCP Toolbox release page.
- **`checks.yaml.j2`:** on `pull_request`; a matrix over agent instance names; steps: checkout, `astral-sh/setup-uv`, `uv sync` and `uv run pytest tests/unit` with `working-directory: agents/<name>`. No job is rendered when there are no agents.
- **`deploy.yaml.j2`:** `workflow_dispatch` with an `agent` choice input; `google-github-actions/auth` using repository variables `GCP_WORKLOAD_IDENTITY_PROVIDER` and `GCP_SERVICE_ACCOUNT`; then `uvx google-agents-cli@1.13.0 deploy` in the agent directory.
- **`register_agents.sh.j2`:** one `uvx google-agents-cli@1.13.0 publish gemini --registration-type adk --agent-runtime-id "$AGENT_RUNTIME_ID_<NAME>" --gemini-app-id "$GEMINI_APP_ID" --display-name <name>` per `ge-agent-registration` instance; `set -euo pipefail`; a header comment explaining the variables and that each call uses daily registration quota.
- **`_repo/README.md.j2`:** layout of the repo; first-time order (prereqs stage → import default assistant → apps stage → deploy agents → register); the Windows note `git config --global core.longpaths true`; pointer to `docs/`.
- **`infra/README.md.j2`:** the exact `terraform import` command from the vendored `1-apps/README.md` for each `ge-app` instance.

- [ ] **Step 1: Write the failing unit tests** — build a manifest with agent `helpdesk` (runtime), tools `bq` (bigquery → helpdesk) and `jira-tool` (atlassian → helpdesk), `ge` (ge-app, shared location `eu`, idp `entra`), `sp` (sharepoint, ingestion), `reg` (registration → helpdesk); call `generate_all` with `TemplateGenerator` and a stub `agents_cli` generator that writes a minimal agent directory and then renders the overlay exactly as Task 8 does:

```python
def test_overlay_agent_compiles_and_wires_tools(tmp_path):
    src = (out / "agents/helpdesk/app/trellis_tools.py").read_text(encoding="utf-8")
    compile(src, "trellis_tools.py", "exec")
    assert "https://bigquery.googleapis.com/mcp" in src and "https://mcp.atlassian.com/v2/mcp" in src
    assert "configure OAuth" in src
    compile((out / "agents/helpdesk/app/agent.py").read_text(encoding="utf-8"), "agent.py", "exec")
def test_purpose_with_quotes_does_not_break_agent_py(tmp_path):   # purpose = 'Answer "IT" questions\nfast'
def test_tfvars_lists_app_and_connector(tmp_path):                 # contains '"ge"' app key, sharepoint, and "eu"
def test_register_script_has_one_call_per_registration(tmp_path)
def test_workflows_reference_agent_directories(tmp_path):          # yaml.safe_load both; matrix contains "helpdesk"
def test_no_agents_renders_valid_workflows(tmp_path)               # manifest with only ge-app + connector
def test_vendored_tree_copied_verbatim_with_notice(tmp_path):      # VENDORED.md and LICENSE present; main.tf byte-identical to the pack copy
def test_infra_readme_has_import_command(tmp_path)
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_agentic_templates.py -v` — Expected: FAIL.
- [ ] **Step 3: Vendor the blueprint and write the templates.**
- [ ] **Step 4: Run** unit tests — Expected: PASS.
- [ ] **Step 5: Write and run the integration test** (`@pytest.mark.integration`, skipped when `terraform` is not on PATH): generate the manifest above into `tmp_path`, run `terraform init -backend=false` and `terraform validate` in `infra/ge-agent-platform/1-apps` via `proc.run`. Expected: `Success! The configuration is valid.` Fix the tfvars template until it passes.
- [ ] **Step 6: Commit** `feat: agentic pack templates`.

---

### Task 16: Assessment-only packs

**Files:**
- Create: `src/trellis/packs/{foundations,data,ml_search}/pack.yaml` and `components/*.yaml` (versions `0.1.0`; no `rules.py`, no `templates/`)
- Test: `tests/unit/test_assessment_packs.py`

All components: `generator: none`, `route: none`, no `stage` (so stage rules stay silent; `core.no-template` reports them). Each has 3–6 `signals` and 2–4 questions that an architect would need answered to size the work. Shared keys reuse the agentic ones where the meaning is identical (`security.cmek`, `security.data_residency`, `security.vpc_sc`, `identity.idp`) with identical options.

| pack | component ids |
|---|---|
| foundations | `foundations.org-hierarchy`, `foundations.project-factory`, `foundations.shared-vpc-networking`, `foundations.hybrid-connectivity`, `foundations.identity-federation`, `foundations.org-policies-security-baseline`, `foundations.vpc-service-controls`, `foundations.logging-monitoring`, `foundations.cicd-baseline` |
| data | `data.bigquery-warehouse`, `data.batch-ingestion`, `data.cdc-replication`, `data.stream-processing`, `data.sql-transformation`, `data.orchestration`, `data.governance-catalogue`, `data.bi-semantic-layer` |
| ml_search | `ml.custom-training-pipeline`, `ml.online-serving`, `ml.batch-prediction`, `ml.model-evaluation`, `ml.rag-corpus`, `ml.enterprise-search-app`, `ml.vector-search`, `ml.document-processing` |

Required questions (others at the author's discretion): `foundations.org-hierarchy` — `existing_org` (choice yes/no, "Does the client already have a Google Cloud organization?"); `foundations.hybrid-connectivity` — `link_type` (choice vpn/interconnect/none); `data.bigquery-warehouse` — `location` (text), `source_systems` (text); `data.cdc-replication` — `source_database` (text); `ml.enterprise-search-app` — `sources` (text); `ml.document-processing` — `document_types` (text), `monthly_volume` (text).

These packs ship no rules in this cycle: a rule must cite a verified source, and the research behind this plan covered only the agentic stack. This departs from spec section 5 ("a starter set of rules") and is recorded under Amendments.

- [ ] **Step 1: Write the failing tests**

```python
def test_all_builtin_packs_load():
    cat = load_catalogue(); assert {p.name for p in cat.packs} == {"agentic", "foundations", "data", "ml_search"}
@pytest.mark.parametrize("cid", [...every id in the table...])
def test_component_present_and_assess_only(cid):
    c = load_catalogue().get(cid); assert c.generator == "none" and c.signals and c.questions
def test_shared_keys_consistent_across_packs():       # load_catalogue() raising nothing is the assertion; plus security.cmek options == ["yes","no"]
def test_scaffold_emits_stub_for_assess_only_component(tmp_path):   # docs/stubs/<name>.md exists; core.no-template risk present
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_assessment_packs.py -v` — Expected: FAIL.
- [ ] **Step 3: Write the packs.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: assessment-only packs for foundations, data, ML and search`.

---

### Task 17: End-to-end golden flow, extensibility check, README

**Files:**
- Create: `tests/golden/test_flow.py`, `tests/golden/expected/{assessment.md,traceability.md,tree.txt}`, `README.md`
- Test: `tests/golden/test_flow.py`

- [ ] **Step 1: Write the failing golden test** — one scripted session against the built-in packs with `FakeLLM`, `ScriptedIO`, fixed dates, and the stub `agents_cli` generator from Task 15's tests (move it to `tests/conftest.py`):
  1. `/ingest sow_initial.txt` → requirements: assistant for IT questions; search SharePoint; query BigQuery; data must stay in the EU; landing zone required.
  2. `/assess` → mappings accepted: `helpdesk` (adk-agent-runtime), `bq` (gcp-mcp.bigquery), `ge` (ge-app), `sp` (ge-connector.sharepoint, ingestion), `reg` (registration), `lz` (foundations.org-hierarchy). Answers: `ge.location=eu`, `identity.idp=google`, `region=us-central1`, residency `eu`, grounding `no`.
  3. Assert risks include `agentic.m365-ingestion-needs-entra-wif` (blocker), `agentic.region-mismatch` (blocker), `core.no-template` for `lz`; `/scaffold` is refused.
  4. `/revisit identity.idp` → `entra`; `/revisit helpdesk.region` → `europe-west1`; assert both blockers are gone.
  5. `/scaffold <tmp>/client-repo` succeeds. Compare `assessment.md` and `docs/traceability.md` to the expected files, and the sorted relative file list (excluding `.git` and the vendored `infra/ge-agent-platform/{0-prereqs,1-apps}` contents) to `tree.txt`.
  6. `/ingest sow_followup.txt` → adds a Jira requirement; `/assess` accepts `jira-tool` (vendor-mcp.atlassian → helpdesk); `/update` → yes. Assert the branch is `trellis/update-<date>`, no conflicts, and `agents/helpdesk/app/trellis_tools.py` contains `https://mcp.atlassian.com/v2/mcp`.

  Expected files are regenerated only when `TRELLIS_UPDATE_GOLDEN=1` is set; the test otherwise compares exactly.

- [ ] **Step 2: Write the extensibility test** in the same file: load the catalogue with `TRELLIS_PACKS` pointing at `tests/fixtures/packs`, run ingest → assess → scaffold for a `dummy.widget` requirement, and assert the widget file is generated. The dummy pack lives entirely under `tests/`, which is the proof that no core change is needed.
- [ ] **Step 3: Run** `uv run pytest tests/golden -v` — Expected: FAIL (no expected files). Run once with `TRELLIS_UPDATE_GOLDEN=1`, read the three generated expected files in full and confirm they are correct (risk rows, statuses, tree), then run again without the variable — Expected: PASS.
- [ ] **Step 4: Write `README.md`** — what Trellis is; install (`uv sync`, `uv run trellis`); the environment variables from Global Constraints; the commands table; how the baseline branch and update branches work; how to add a pack (directory layout, component fields, rule decorator, template conventions including `_repo`); how to run integration tests; known limits (assessment-only packs; manual steps; agent registration and CMEK behaviour not yet verified against a live project).
- [ ] **Step 5: Run the full suite** `uv run pytest -v` — Expected: PASS. Then, where tools are available, `uv run pytest -m integration -v` and note in the commit message which integration tests ran.
- [ ] **Step 6: Commit** `test: end-to-end golden flow; docs: README`.

---

## After this plan

Manual acceptance (spec section 10) needs a sandbox Google Cloud project, a Gemini Enterprise licence, gcloud and Terraform: run a real SOW through `trellis`, apply the generated infra, deploy the agent, and run `scripts/register_agents.sh`. Record the outcome, and the answer to the CMEK question, in the spec.
