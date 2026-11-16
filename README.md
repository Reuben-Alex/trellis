<div align="center">

# Trellis

**From Statement of Work to a deployable Google Cloud repo, with the hard questions asked first.**

Trellis reads a client SOW, works out which building blocks it implies, interviews you about the gaps,
flags what won't work for this client, and then generates a client repo from reusable, official assets.
When later documents change the picture, it updates that repo without discarding your team's work.

![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-informational)
![Status](https://img.shields.io/badge/status-alpha-orange)
![Tests](https://img.shields.io/badge/tests-384%20passing-brightgreen)

[Quick start](#quick-start) ·
[How it works](#how-it-works) ·
[Commands](#commands) ·
[Packs](#packs) ·
[Writing a pack](#writing-a-pack) ·
[Status](#status-and-known-limits)

</div>

---

## Why Trellis

A Statement of Work is written before anyone has checked it against the client's real situation.
It asks for CMEK in a location that doesn't support it, or for SharePoint ingestion without the identity
setup that requires, and the team finds out in week three. Meanwhile every engagement starts from an
empty repo, even when it looks a lot like the last one.

Trellis addresses both:

- **Assess before you commit.** Feasibility rules, each citing the Google documentation page it comes
  from, run against the SOW and your answers. Blockers stop the scaffold until they are resolved or
  explicitly acknowledged.
- **Reuse instead of rebuild.** Scaffolds are assembled from Google's own tooling
  ([agents-cli](https://github.com/google/agents-cli), the
  [genai-factory](https://github.com/GoogleCloudPlatform/genai-factory) Terraform blueprints) and from
  packs your company maintains.
- **Stay unlocked.** Everything domain-specific lives in packs. Supporting a new kind of engagement means
  adding a pack, not changing the tool.

## Features

| | |
|---|---|
| **Interactive by design** | One question at a time. Every confirmed answer is saved immediately, so you can quit and resume anywhere. Type a plain question to ask about the documents. |
| **Two stages, one engagement** | Assess a draft SOW before signing; scaffold at kickoff from the same answers. |
| **You confirm, code decides** | The model extracts, proposes and drafts. Nothing it produces is accepted until you confirm it. Rules, state, generation and merging are plain code. |
| **Traceable** | Every scaffold ships an architecture document, an assumptions log, and a table tracing each SOW requirement to the component that addresses it. |
| **Updatable** | Later documents flow into the existing repo through a merge. Your team's changes survive; clashes surface as ordinary git conflicts. |
| **Official building blocks** | Google-managed MCP servers, vendor-official MCP servers, native Gemini Enterprise connectors, in a deliberate order of preference. |

## Quick start

**Prerequisites:** Python 3.12+, [uv](https://docs.astral.sh/uv/), git, and access to Gemini through a
Google Cloud project of your own.

```shell
git clone <this-repo> trellis && cd trellis
uv sync

# Model access: your own project, Application Default Credentials
gcloud auth application-default login
export GOOGLE_CLOUD_PROJECT=<your-project>
export TRELLIS_MODEL=<gemini-model-id>

uv run trellis
```

On Windows PowerShell, set variables with `$env:GOOGLE_CLOUD_PROJECT = "<your-project>"`.

A first session looks like this (abridged and illustrative):

```text
trellis> /ingest "C:\clients\acme\SOW v3.pdf"
Requirements found:
1. Deliver an internal assistant that answers employees' IT questions. (1.1)
2. The assistant must search documents held in SharePoint Online. (1.2)
3. All data must remain in the European Union. (2.1)
Accept these requirements?  1. all  2. review  3. none

trellis> /assess
For R-002 (The assistant must search documents held in SharePoint Online.):
- agentic.ge-connector.sharepoint as sp — Gemini Enterprise SharePoint Online connector (route: ge-native, ga)
Accept this component?  1. accept  2. skip
[sp] Ingest content into a data store, or federated search only?
[all components] Which identity provider does the client's workforce sign in with?
...
Blocker agentic.m365-ingestion-needs-entra-wif (sp): Ingesting SharePoint content requires Entra ID
through Workforce Identity Federation; switch the identity provider to Entra or use federated search.

trellis> /revisit identity.idp
trellis> /scaffold C:\work\acme-assistant
Scaffold written to C:\work\acme-assistant (branches: main, trellis/baseline).
```

## How it works

```mermaid
flowchart LR
    D[SOW and later documents] --> I["/ingest"]
    I --> M[(Engagement manifest)]
    M --> A["/assess"]
    C[Packs: catalogue, rules, templates] --> A
    A --> M
    A --> R[assessment.md]
    M --> S["/scaffold"]
    C --> S
    S --> G[Client repo]
    M --> U["/update"]
    U -->|merge via trellis/baseline| G
```

- **The engagement manifest** (`engagement.yaml`) is the single source of truth: documents, requirements
  with their source locations, chosen components and answers, assumptions, risks and decisions. The
  assessment and every generated document are rendered from it.
- **Packs** supply the catalogue of components, the feasibility rules and the templates.
- **Generators** turn components into files. `agents_cli` drives Google's agents-cli; `template` renders
  pack templates.

### What a scaffold contains

```text
agents/<name>/              ADK agent created by agents-cli, wired to its tools in app/trellis_tools.py
connectors/<name>/          MCP Toolbox configuration for a client database
infra/ge-agent-platform/    Google's Gemini Enterprise blueprint (unmodified, pinned) + generated variables
infra/foundations/          Landing zone Terraform, one file per component in the engagement
infra/data/                 Data platform Terraform
infra/ml/                   ML and search Terraform
data/, ml/                  Starter code per component instance (Dataform, DAGs, Beam, pipelines, scripts)
scripts/register_agents.sh  Registers deployed agents in Gemini Enterprise
.github/workflows/          Pull request checks and on-demand deployment
docs/architecture.md        Components, decisions, manual steps
docs/assumptions.md         What was assumed, and who confirmed it
docs/traceability.md        Every SOW requirement and what addresses it
docs/stubs/                 Components identified but not yet templated
```

Values Trellis cannot know are written as `REPLACE_ME` with a `trellis: manual` comment.
Trellis generates; it does not deploy.

### How updates work

`/scaffold` commits the generated files to a branch named `trellis/baseline` and starts `main` from it.
`/update` regenerates onto `trellis/baseline`, creates `trellis/update-<date>` from your current branch,
and merges the baseline into it. Trellis never resolves conflicts and never pushes: you review the branch
and open a pull request. Do not commit to `trellis/baseline`.

## Commands

| Command | What it does |
|---|---|
| `/ingest <files...>` | Adds PDF, DOCX, TXT or MD documents and extracts requirements for you to confirm. For a later document, shows what was added, changed or contradicted. |
| `/assess` | Proposes components for each requirement, asks their questions, runs the feasibility rules and writes `assessment.md`. Safe to re-run. |
| `/revisit <target>` | Changes an earlier answer (`helpdesk.region`), a shared answer (`identity.idp`) or an assumption (`A-003`). |
| `/remove <instance>` | Removes a component that was mapped by mistake. |
| `/withdraw <requirement-id>` | Marks a requirement as no longer wanted. |
| `/scaffold <repo-path>` | Generates the client repo. Refuses while a question is unanswered, a blocking assumption is open, or a blocker is unacknowledged. |
| `/update` | Applies changes since the last scaffold to the existing repo. |
| `/status` | Shows where the engagement stands and the suggested next step. |
| `/quit` | Leaves the session. |

Anything that is not a command is treated as a question about the engagement's documents.

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `TRELLIS_MODEL` | Gemini model id. **Required.** | none |
| `GOOGLE_CLOUD_PROJECT` | The project that hosts Gemini. **Required.** | none |
| `GOOGLE_CLOUD_LOCATION` | Location for model calls | `global` |
| `TRELLIS_HOME` | Where engagements are stored | `~/trellis-engagements` |
| `TRELLIS_PACKS` | Extra pack directories, separated by the OS path separator | none |

SOW contents are sent only to Gemini in the project you configure.

## Packs

| Pack | Coverage |
|---|---|
| `agentic` | ADK agents on Agent Runtime and Cloud Run, Gemini Enterprise apps, native connectors, MCP tools. Full scaffolding for 15 components, assessment for 11 more, 11 feasibility rules. |
| `foundations` | Folders, projects, Shared VPC, VPN or Interconnect, workforce identity federation, organization policies, VPC Service Controls, central logging, CI/CD baseline. Terraform for all 9 components, 8 feasibility rules. |
| `data` | BigQuery warehouse, batch ingestion, Datastream replication, Pub/Sub streaming, Dataform, managed Airflow, governance, Looker. Terraform for all 8 components, starter code for 3 (Dataform project, Airflow DAG, Beam streaming pipeline), 8 feasibility rules. |
| `ml_search` | Training pipeline infrastructure, online serving, batch prediction, evaluation, RAG corpus, search app, vector search, Document AI. Terraform for all 8 components, starter code for 5 (Kubeflow training pipeline, batch prediction, evaluation, RAG import, document processing), 8 feasibility rules. |

The `foundations`, `data` and `ml_search` packs generate Terraform built on
[Cloud Foundation Fabric](https://github.com/GoogleCloudPlatform/cloud-foundation-fabric) modules pinned to
`v60.0.0`, with one file per component under `infra/foundations/`, `infra/data/` and `infra/ml/`. Each root
is independent and validates on its own; apply foundations first.

Where an engineer has something to extend, a component also gets starter code, one directory per
instance: `data/dataform/<name>/`, `data/dags/<name>/`, `data/streaming/<name>/`, `ml/pipelines/<name>/`,
`ml/batch/<name>/`, `ml/evaluation/<name>/`, `ml/rag/<name>/` and `ml/documents/<name>/`. Starters are
deliberately skeletons: one worked example of the pattern, no business logic, and placeholders that fail
loudly (the training pipeline's register step raises until someone writes it).

A component with no template (11 in the agentic pack) still drives the interview and appears in the
assessment; the scaffold contains a stub for it, and traceability marks its requirements
"identified, not scaffolded".

**Integration route preference.** When several components could satisfy a requirement, Trellis offers
them in this order and records your choice as a decision:

1. Google-managed MCP server
2. Vendor-official MCP server
3. Native Gemini Enterprise connector
4. Integration Connectors
5. Self-hosted MCP Toolbox for Databases

### Keeping launch stages current

Each catalogue entry records the launch stage of what it creates, the date it was checked and the page it
was read from. Entries older than 60 days are flagged in assessments. To re-check them:

```shell
uv run trellis refresh-stages              # every pack
uv run trellis refresh-stages --pack data  # one pack
```

For each entry Trellis fetches the source page and asks the model for the stage and the sentence that states
it. A reading whose quoted sentence is not actually on the page is discarded. You then accept or skip each
proposed change, and confirm the unchanged ones in one step; accepted results are written back into the
component's YAML, touching only its `stage` block. Entries it could not check are listed for you to verify
by hand. Review the result with `git diff` before committing.

## Writing a pack

A pack is a directory under `src/trellis/packs/`, or under any directory listed in `TRELLIS_PACKS`:

```text
<pack>/
  pack.yaml              name, version, domain
  components/*.yaml      catalogue entries
  rules.py               feasibility rules (optional)
  templates/             templates (optional)
```

**A component:**

```yaml
id: agentic.ge-connector.sharepoint
domain: agentic
title: Gemini Enterprise SharePoint Online connector
description: Makes SharePoint Online content searchable with the source system's permissions.
signals: [SharePoint, Microsoft 365 documents, intranet documents]   # phrases a SOW would use
route: ge-native
stage:
  value: ga
  verified_on: 2026-11-10
  source_url: https://docs.cloud.google.com/gemini/enterprise/docs/connectors/ms-sharepoint
generator: composed        # agents_cli | template | composed | none
questions:
  - id: mode
    text: Ingest content into a data store, or federated search only?
    type: choice
    options: [ingestion, federated]
  - id: idp
    text: Which identity provider does the client's workforce sign in with?
    type: choice
    options: [google, entra, other]
    shared: identity.idp     # asked once per engagement
```

Question types are `choice`, `text`, and `instance` (the answer must name an existing component whose id
starts with `instance_of`; offered as a list).

**A rule:**

```python
from trellis.rules import Finding, rule

@rule(id="agentic.cmek-global", severity="blocker")
def cmek_global(ctx):
    if ctx.shared("security.cmek") == "yes" and ctx.shared("ge.location") == "global":
        return [Finding(
            message="CMEK is not available in the global location; choose the us or eu multi-region.",
            evidence="ge.location=global",
            source_url="https://docs.cloud.google.com/gemini/enterprise/docs/cmek",
        )]
    return []
```

Severities are `blocker`, `high`, `medium` and `info`. Cite the page every platform claim comes from.

**Templates:** every path segment is a Jinja2 template; files ending in `.j2` are rendered, others are
copied byte for byte; a template that renders to nothing writes no file; `templates/_repo/` is rendered
once per scaffold with the whole engagement.

## Project layout

```text
src/trellis/
  session.py        interactive loop and commands (no business logic)
  manifest.py       engagement manifest: schema, load, save, diff
  catalogue.py      pack discovery and component models
  interview.py      which question comes next; applying answers and mappings
  rules.py          rule engine and core rules
  llm.py, gemini.py model interface and its Gemini implementation
  docs.py           assessment, architecture, assumptions, traceability
  update.py         scaffold and baseline-branch update
  generators/       agents_cli and template generators
  packs/            built-in packs
docs/superpowers/   design spec and implementation plan
tests/              unit, end-to-end and integration tests
```

## Development

```shell
uv run pytest                    # unit and end-to-end tests: fake model, fake agents-cli, real git
uv run pytest -m integration     # real agents-cli and uv (needs network); terraform and Gemini tests skip if unavailable
```

To refresh the end-to-end test's expected files after an intended change, run
`TRELLIS_UPDATE_GOLDEN=1 uv run pytest tests/golden` and review the diff.

Design and rationale: [`docs/superpowers/specs/2026-11-10-trellis-core-design.md`](docs/superpowers/specs/2026-11-10-trellis-core-design.md).

## Status and known limits

Trellis is alpha. What has and has not been exercised:

| Area | State |
|---|---|
| Core flow (ingest, assess, scaffold, update) | Covered by 384 automated tests with a fake model |
| agents-cli generation, generated agent import | Verified against the real tools |
| Generated Terraform for all four packs | Passes real `terraform validate`; never planned or applied against a live project |
| Generated starter code | Checked with the real toolchains: Dataform compile, Kubeflow pipeline compile, Beam graph build, Airflow 2 and 3 import, SDK call signatures. Never run against Google Cloud |
| `refresh-stages` | Page fetching and quote matching verified against the live pages for all recorded stages; the model step has only run against a stub |
| Gemini calls | Tested against a stub client only; not yet run against the live API |
| Deploying, registering an agent in Gemini Enterprise, CMEK through Terraform | Not yet run against a live Google Cloud project |
| macOS and Linux | Not yet run; developed and tested on Windows |

Also worth knowing:

- Launch stages and connector details were verified on 2026-11-10. Entries older than 60 days are flagged.
  Where Google's own pages disagree about a stage, the entry is marked `unknown`.
- The `data_source` values for the Drive, Jira and ServiceNow connectors are unconfirmed and marked for
  manual checking in the generated variables file.
- Tool authentication (OAuth for vendor MCP servers) and the Model Armor check are generated as marked stubs.
- In the foundations, data and ML Terraform, IAM role choices, baseline organization policies and firewall
  defaults are starting points to review, and some placeholders pass `validate` but must be replaced before
  `plan`.
- Rules for the foundations, data and ML packs were checked against Google's documentation on 2026-11-16,
  and launch stages on 2026-11-17. Sixteen of those 25 components have a recorded stage; for the other nine
  no Google page states one, so none is recorded.
- On Windows, Terraform needs `git config --global core.longpaths true`.

## Roadmap

- Launch stages for the nine foundations, data and ML components where Google publishes no stage statement
- Git hosts other than GitHub

## Acknowledgements

Trellis builds on Google's [Agent Development Kit](https://adk.dev/),
[agents-cli](https://github.com/google/agents-cli),
[genai-factory](https://github.com/GoogleCloudPlatform/genai-factory) and
[Cloud Foundation Fabric](https://github.com/GoogleCloudPlatform/cloud-foundation-fabric), all under the
Apache License 2.0. The genai-factory files included in generated repos are unmodified copies; see
`VENDORED.md` beside them.

## Licence

Internal company tool. No open-source licence has been chosen.
