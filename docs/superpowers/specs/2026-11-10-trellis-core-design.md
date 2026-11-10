# Trellis core design

Date: 2026-11-10
Status: draft for review
Scope of this spec: cycle 1 — the core CLI, the agentic pack with full scaffolding, and assessment-only catalogue entries for foundations, data platform, and ML and search.

## 1. Purpose

Trellis is an internal interactive CLI for a Google Cloud consultancy. It turns a client Statement of Work (SOW), and supporting documents that arrive later, into:

1. An **assessment**: which building blocks the SOW implies, what is infeasible or risky for this client, and which assumptions need confirming.
2. A **scaffold**: a deployable client repo built from reusable official assets, plus an architecture document, an assumptions log, and a SOW-to-component traceability table.
3. **Updates** to that scaffold when later documents change the picture.

Success means: two engagements with similar needs reuse the same assets, and an engagement with different needs is served by adding a pack, not by changing the tool.

## 2. Background and constraints

Research on 2026-11-10 established the following. Items marked *unverified* are closed by the spikes in section 11.

- `google-research/harness2` is a benchmark-tuning research framework: batch only, no operator prompts, POSIX-only. It is not used.
- Agent Starter Pack is archived. Its successor, `google/agents-cli` (Apache-2.0), scaffolds ADK agent projects, deploys to Agent Runtime, Cloud Run or GKE, and accepts any Git repo as a remote template. It only covers agent projects, so Trellis uses it as one generator. *Unverified: Windows behaviour, non-interactive use, local-path templates.*
- `GoogleCloudPlatform/genai-factory` and Cloud Foundation Fabric (both Apache-2.0) provide Terraform for Gemini Enterprise apps, data stores, Agent Runtime and MCP on Cloud Run. Trellis templates build on these modules.
- Vertex AI is now "Gemini Enterprise Agent Platform"; Agent Engine is "Agent Runtime". API and Terraform resource names are unchanged (`google_vertex_ai_reasoning_engine`, `discoveryengine.googleapis.com`).
- Registering a custom agent into Gemini Enterprise has no Terraform resource. It needs a `v1alpha` REST call or `agents-cli publish gemini`. *Unverified: exact call shape.*
- Google's documentation contradicts itself on launch stage for several connectors and features. Trellis therefore records stage as a dated, sourced claim, never as fixed fact.

Fixed decisions:

- Python, cross-platform including Windows.
- Gemini accessed through the company's own Google Cloud project using Application Default Credentials.
- SOWs and supporting documents are PDF or DOCX.
- Generated agents are ADK Python.
- Client repos are on GitHub; pipelines are GitHub Actions.
- Apps and APIs (web backends, Apigee as a product deliverable) are out of scope.

## 3. Architecture overview

```
documents ──▶ session ──▶ engagement manifest ──▶ generators ──▶ client repo
                 ▲                 ▲                    ▲
                LLM            catalogue              packs
                              (components,          (templates)
                                 rules)
```

Units and their single responsibilities:

| Unit | Responsibility | Depends on |
|---|---|---|
| `manifest` | Schema, load, save, snapshot and diff of the engagement manifest | — |
| `catalogue` | Discover packs, load component entries and rules | — |
| `llm` | Narrow interface to Gemini with a fake for tests | — |
| `interview` | Decide the next question from manifest + catalogue; apply answers | manifest, catalogue, llm |
| `rules` | Run feasibility rules over a manifest, return risks | manifest, catalogue |
| `generators` | Produce files for one component | manifest, catalogue |
| `docs` | Render assessment, architecture, assumptions, traceability from a manifest | manifest |
| `update` | Baseline-branch regeneration and merge | generators, manifest |
| `session` | Interactive loop and slash commands; no business logic | all of the above |

## 4. Engagement manifest

One directory per engagement in a company engagements repo or folder:

```
<client>/<engagement>/
  engagement.yaml
  documents/            # copies of ingested files
  assessment.md         # rendered
```

`engagement.yaml` (pydantic model, `schema_version: 1`):

- `client`, `engagement`, `created`, `updated`
- `documents[]`: `id`, `filename`, `sha256`, `added`
- `requirements[]`: `id` (stable, e.g. `R-012`), `text`, `source` (`document_id`, page or section), `status` (`active` | `superseded` | `withdrawn`), `superseded_by`
- `components[]`: `catalogue_id`, `instance_name`, `answers{}` (keyed by question id), `requirement_ids[]`
- `assumptions[]`: `id`, `statement`, `status` (`open` | `confirmed` | `rejected`), `blocking` (bool), `confirmed_by`, `confirmed_on`, `related_ids[]`
- `risks[]`: `rule_id`, `severity` (`blocker` | `high` | `medium` | `info`), `message`, `evidence`, `source_url`, `acknowledged` (bool)
- `decisions[]`: `id`, `topic`, `choice`, `rationale`, `decided_on`
- `scaffold`: `repo_path`, `generated_on`, `pack_versions{}`, `generator_versions{}`, `snapshot` (the `components` and relevant `decisions` used for the last generation)

Rules for the manifest:

- Requirement ids never change or get reused. A changed requirement creates a new id and marks the old one `superseded`.
- `risks` is recomputed on every rule run; only `acknowledged` is preserved, matched on `rule_id` + `evidence`.
- The manifest is saved after every confirmed operator answer, so a session can be quit at any point.

## 5. Catalogue and packs

A pack is a directory discovered under `packs/` (and any extra paths in user config):

```
packs/<pack>/
  pack.yaml             # name, version, domain
  components/*.yaml
  rules.py
  templates/            # absent in assessment-only packs
```

Component entry:

```yaml
id: agentic.ge-connector.sharepoint
domain: agentic
title: Gemini Enterprise SharePoint Online connector
description: ...
signals: ["SharePoint", "Microsoft 365 documents", "intranet search"]
route: ge-native            # gcp-mcp | vendor-mcp | ge-native | integration-connectors | self-hosted-mcp | none
stage:
  value: ga
  verified_on: 2026-11-10
  source_url: https://docs.cloud.google.com/gemini/enterprise/docs/connectors/ms-sharepoint
questions:
  - id: mode
    text: Ingest content into a data store, or federated search only?
    type: choice
    options: [ingestion, federated]
  - id: client_idp
    text: Which identity provider does the client use for workforce sign-in?
    type: choice
    options: [google, entra, other]
    shared: identity.idp       # answered once per engagement, reused across components
generator: template            # agents_cli | template | none
template: ge_connector_sharepoint
```

Feasibility rules are plain functions in `rules.py`:

```python
@rule(id="agentic.m365-ingestion-needs-entra-wif", severity="blocker")
def m365_ingestion_needs_entra(manifest) -> list[Risk]: ...
```

A rule receives the manifest and returns zero or more risks, each with evidence and a source URL. There is no rule DSL.

**Connector route preference.** When several catalogue entries could satisfy a requirement, the interview proposes them in this order and records the choice as a decision:

1. Google-managed remote MCP (anything on Google Cloud)
2. Vendor-official remote MCP (SaaS)
3. Gemini Enterprise native connector (when ACL-aware enterprise search or a GA connector with actions is needed)
4. Integration Connectors (systems with no better route, such as SAP and Workday)
5. Self-hosted MCP Toolbox for Databases (client databases)

**Cycle 1 pack contents.**

Agentic pack, with templates:

- ADK Python agent on Agent Runtime (via `agents_cli`)
- ADK Python agent on Cloud Run (via `agents_cli`)
- Gemini Enterprise app with licence config and identity settings (Terraform)
- Agent registration into Gemini Enterprise (post-apply script)
- Tool wiring: Google-managed MCP (BigQuery, Cloud Storage as the first two); vendor MCP (Atlassian, Salesforce, GitHub); MCP Toolbox for Databases on Cloud Run
- Gemini Enterprise native connectors: Google Drive, SharePoint Online, Confluence Cloud, Jira Cloud, ServiceNow
- Model Armor call-site in agent code (console settings do not cover custom agents)

Agentic pack, catalogue entry only (assessable, scaffold emits a documented stub): remaining vendor MCP servers, Integration Connectors, A2A agents hosted elsewhere, Workflow Builder agents.

Seed rules for the agentic pack:

| Rule | Severity |
|---|---|
| CMEK required and Gemini Enterprise location is `global` | blocker |
| Data residency required and Google Search grounding selected | blocker |
| Microsoft 365 ingestion without Entra ID via Workforce Identity Federation | blocker |
| Workspace connectors without Google Identity | blocker |
| Frontline edition users expected to register or build agents | high |
| Any selected component whose stage is preview | high |
| Connector location outside global/us/eu | blocker |
| VPC Service Controls required and data stores already exist | high |
| Expected load above Agent Runtime query quota (90/min per project per region) | medium |
| Agent Runtime region does not match Gemini Enterprise app location | blocker |
| Custom MCP connector needed but org-policy override not confirmed | medium |
| Stage `verified_on` older than 60 days | info |

Foundations, data platform, and ML and search packs: components with signals and questions, plus a starter set of rules; `generator: none`. Their content is listed in the implementation plan, not here.

## 6. LLM boundary

`llm.py` exposes four operations, each returning structured data validated by pydantic:

- `extract_requirements(document) -> list[RequirementDraft]` with source locations
- `map_requirements(requirements, catalogue_index) -> list[MappingProposal]`
- `answer_question(question, documents, manifest) -> str` for operator questions about the material
- `draft_prose(section, manifest) -> str` for the architecture document

Rules:

- Every proposal is shown to the operator and enters the manifest only after confirmation. The operator can edit or reject.
- Requirements the model cannot map are listed as unmapped, never dropped.
- Feasibility rules, manifest changes, generation and merging are code, with no model involvement.
- Documents are sent to Gemini natively (PDF) or after text extraction (DOCX). Model id is a config value.

## 7. Interactive session

`trellis` or `trellis <client>/<engagement>` opens a session built on prompt_toolkit and Rich.

- On start: choose or create an engagement, then show status and the suggested next step.
- The session asks one question at a time. Choice questions render as a selectable list; others are free text.
- Free text that is not an answer is treated as a question about the engagement and routed to `answer_question`.
- Slash commands:

| Command | Behaviour |
|---|---|
| `/ingest <files...>` | Copy files into the engagement, extract requirements, confirm them with the operator. For a later document, show the requirement diff (added, changed, contradicted), reopen affected assumptions, and queue the affected interview questions. |
| `/assess` | Propose component mappings, run the interview for unanswered questions, run rules, render `assessment.md`. Safe to re-run. |
| `/scaffold <repo-path>` | Refuse if any blocking assumption is open or any blocker risk is unacknowledged. Otherwise generate the client repo and docs. |
| `/update` | Apply manifest changes to the existing scaffold (section 9). |
| `/status` | Requirements, components, open assumptions, risks, scaffold state. |
| `/revisit <question-or-assumption-id>` | Change an earlier answer; dependent rules re-run. |
| `/quit` | Exit. State is already saved. |

`session.py` contains no business logic; each command calls into the units in section 3. This keeps the session testable with scripted input and replaceable later.

## 8. Generators and the generated repo

Interface:

```python
class Generator(Protocol):
    name: str
    def version(self) -> str: ...
    def generate(self, component: ComponentInstance, manifest: Manifest, out_dir: Path) -> None: ...
```

- `agents_cli`: runs a pinned `agents-cli` as a subprocess with `AGENTS_CLI_TELEMETRY=0`, `-y -s --cicd-runner skip`, using the pack's template. Output lands in `agents/<instance_name>/`, including that agent's own `deployment/terraform/`.
- `template`: renders a pack template directory with Jinja2, with the component's answers and the manifest as context.

Generated repo layout:

```
agents/<name>/                 # one per agent component
connectors/<name>/             # tool wiring or connector config
infra/                         # shared Terraform (Gemini Enterprise app, connectors), on Fabric modules
  environments/dev/
scripts/register_agent.*       # post-apply registration, wraps `agents-cli publish gemini`
.github/workflows/             # emitted by Trellis; runs checks and deploys per agent directory
docs/architecture.md
docs/assumptions.md
docs/traceability.md
.trellis/scaffold.yaml         # pack and generator versions, manifest snapshot
```

`docs/traceability.md` is a table of requirement id, requirement text, source location, component instances, and status. Requirements with no component appear with status "not addressed".

Error handling: if any generator fails, the scaffold is aborted and the output directory is left untouched (generation happens in a temp directory and is moved into place on success).

## 9. Updating an existing scaffold

At `/scaffold`:

1. Initialise git in the client repo if needed.
2. Commit generator output to branch `trellis/baseline`.
3. Create the working branch (`main`) from it.

At `/update`:

1. Diff the manifest against `scaffold.snapshot`: components added, removed, reconfigured.
2. Show the diff and ask for confirmation. Stop if the client repo has uncommitted changes.
3. Regenerate the full output onto `trellis/baseline` and commit.
4. Create `trellis/update-<date>` from the working branch and merge `trellis/baseline` into it.
5. Report the result: clean merge, or the list of conflicted files. Trellis does not resolve conflicts and does not push; the team opens a pull request.
6. Update `scaffold.snapshot`.

Rules:

- Files for removed components are deleted on the baseline, so the merge proposes their removal. If the team has modified them, git raises a conflict rather than deleting silently.
- The three docs are fully re-rendered each time.
- This mechanism is the same for every generator and does not rely on any tool's own upgrade feature.

## 10. Testing

- **Unit:** manifest round-trip and diff; each rule against hand-built manifests (one firing case, one non-firing case); catalogue loading and validation; interview question ordering and shared-answer reuse.
- **Golden:** a scripted session with the fake LLM runs `/ingest` and `/assess` on a fixture SOW and must produce the expected manifest and `assessment.md`. `/scaffold` output must match a golden tree (with `agents_cli` replaced by a stub generator).
- **Update:** scaffold from a SOW fixture; commit a hand edit; ingest a second fixture that adds a connector; `/update` must add the component, keep the hand edit, and surface a deliberately clashing edit as a conflict.
- **Integration (opt-in, needs tools and credentials):** real `agents-cli` generation; `terraform validate` on generated infra; the generated agent's own tests pass.
- **Manual acceptance:** one end-to-end run against a sandbox Google Cloud project, including registration into a Gemini Enterprise app.
- **Extensibility:** adding a dummy pack requires no change under `src/trellis/`.

## 11. Spikes before the implementation plan

Each spike produces a short written finding appended to this spec. Any finding that contradicts a section above reopens that section.

1. `agents-cli` on Windows: install, non-interactive `create`, template from a local path versus a Git URL, licence file present, output layout.
2. `genai-factory` Gemini Enterprise blueprint: minimal configuration passes `terraform validate`; which modules to pin.
3. Gemini Enterprise agent registration: confirm the REST call shape and whether `agents-cli publish gemini` can be scripted; resolve the conflicting reports on Terraform CMEK support.

### Spike findings (2026-11-10, Windows 11, no Google Cloud credentials)

**Spike 1 — agents-cli: pass.**
- `uvx google-agents-cli` 1.13.0 installs and runs on Windows. Packaged licence is Apache-2.0.
- `create <name> -y -s -d agent_runtime --cicd-runner github_actions --region <r> -o <dir>` exits 0 with no credentials and no prompts. It spends a few seconds retrying the Compute Engine metadata server first.
- The template argument accepts `local@/path/to/template` and Git URLs (from `create --help`). A custom local template was not exercised; the first implementation task for the `agents_cli` generator must do so.
- Output per agent: `app/`, `tests/`, `deployment/terraform/{cicd,shared,single-project}`, `.github/workflows/{pr_checks,staging,deploy-to-prod}.yaml`, `agents-cli-manifest.yaml`, `deployment_metadata.json`.
- **Consequence for section 8:** agents-cli assumes one agent per repo. Each agent's Terraform stays under `agents/<name>/deployment/terraform/`. GitHub only reads workflows from the repo root, so the `agents_cli` generator generates with `--cicd-runner skip` and Trellis's own `template` generator emits root `.github/workflows/` files that run per agent directory.

**Spike 2 — genai-factory: pass with one Windows condition.**
- `ge-agent-platform` at commit `4c94dbf` (Fabric v60.0.0): both `0-prereqs` and `1-apps` pass `terraform validate` on Terraform 1.17.1.
- `terraform init` fails on Windows with "Filename too long" when fetching Fabric modules unless git long paths are enabled. Trellis sets `core.longpaths=true` through `GIT_CONFIG_*` environment variables for its own subprocesses, and the generated README tells the team to enable it.
- The blueprint covers the Gemini Enterprise app, data stores and connectors (including SharePoint, Outlook and custom MCP), Agent Registry and Agent Gateway. Templates reference Fabric modules pinned to `v60.0.0` and follow this blueprint's variable shapes.
- Gemini Enterprise creates `default_assistant` itself; it must be imported with `terraform import` before the first apply. The scaffold emits this as a documented bootstrap step.

**Spike 3 — registration: partly closed.**
- `agents-cli publish gemini` is fully flag-driven (`--agent-runtime-id`, `--gemini-app-id`, `--registration-type adk|a2a`, `--authorization-id`, `--agent-card-url`). `scripts/register_agent` wraps this command instead of hand-written REST calls.
- Not executed: no credentials and no gcloud on this machine. It is covered by the manual acceptance run in section 10.
- CMEK conflict unresolved. The blueprint exposes `kms_key_name` on data connectors only. The CMEK rule in section 5 stays; a catalogue note records that Terraform support for app-level CMEK is unconfirmed until tested in a real project.

### Amendments made while writing the implementation plan (2026-11-10)

- Built-in packs live inside the package at `src/trellis/packs/` so they ship with it; extra packs come from the `TRELLIS_PACKS` environment variable. This replaces the root `packs/` directory in section 5.
- The manifest gains `shared_answers` (answers to questions marked `shared`) and `scaffold.overview` (the drafted architecture overview, kept across updates).
- Component entries gain `manual_steps` (rendered into the architecture document) and question `default`. `generator` values are `agents_cli`, `template`, `composed` (rendered inside another template) and `none`.
- A pack may have a `templates/_repo/` directory rendered once per scaffold with the whole manifest. Shared infrastructure and workflows live there.
- Shared Terraform is not written by hand: the `ge-agent-platform` blueprint from genai-factory is vendored at a pinned commit into the scaffold, and Trellis renders only its variables file.
- Tool wiring (MCP servers) is rendered into each agent's `app/trellis_tools.py`, not a top-level `connectors/` directory. Only MCP Toolbox keeps a `connectors/<name>/` directory.
- The LLM interface gains `compare_requirements` for later documents. Mapping proposals may carry assumptions, which enter the manifest as open blocking assumptions.
- Rules receive a context (manifest, catalogue, date) rather than the manifest alone. Core adds `core.unmapped-requirement`, `core.stage-unknown` and `core.no-template`.
- The foundations, data platform, and ML and search packs ship **no feasibility rules** in cycle 1. A rule must cite a verified source, and the research so far covered only the agentic stack. Those packs still drive the interview and appear in the assessment.
- The Gemini model id has no default; `TRELLIS_MODEL` must be set.

### Amendments from the whole-branch review (2026-11-10)

- `/scaffold` and `/update` also refuse while any interview question is unanswered. The feasibility rules are silent on missing answers, so generating then would bypass them.
- Questions may have `type: instance` with `instance_of`: the answer must name an existing component. All "which agent" questions use it, and a dangling reference is a blocker.
- New commands `/remove <instance>` and `/withdraw <requirement-id>`.
- A snapshot carries a digest of requirements, assumptions and decisions, so `/update` runs when only those changed and the three documents are re-rendered.
- The drafted architecture overview is shown to the operator and used only if accepted.
- A document whose requirements were never accepted can be ingested again.
- A failed scaffold leaves the target absent, or empty if it existed; git identity is checked before generating.
- Any unexpected error inside a command is shown and the session continues.

## 12. Out of scope for cycle 1

- Templates for foundations, data platform, and ML and search (later cycles, one spec each).
- Apps and APIs workloads.
- Git hosts other than GitHub.
- Deploying on the operator's behalf: Trellis generates; the team applies Terraform and runs pipelines.
- Automatic refresh of catalogue stage data from Google's documentation.
- Multi-operator concurrent editing of one engagement.
