# Trellis

Trellis is an interactive command-line tool for Google Cloud engagements. It reads a Statement of Work
(SOW) and any documents that arrive later, works out which building blocks are involved, asks you the
questions that matter, flags what is infeasible or risky, and then generates a client repo from reusable
assets. When later documents change the picture, it updates that repo without discarding your team's work.

Design and rationale: `docs/superpowers/specs/2026-11-10-trellis-core-design.md`.

## Install and run

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/) and git.

```shell
uv sync
uv run trellis                      # choose or create an engagement
uv run trellis acme/assistant       # open one directly
```

| Variable | Purpose | Default |
|---|---|---|
| `TRELLIS_MODEL` | Gemini model id to use. Required. | none |
| `GOOGLE_CLOUD_PROJECT` | Your company's project that hosts Gemini. Required. | none |
| `GOOGLE_CLOUD_LOCATION` | Location for model calls | `global` |
| `TRELLIS_HOME` | Where engagements are stored | `~/trellis-engagements` |
| `TRELLIS_PACKS` | Extra pack directories, separated by the OS path separator | none |

Model calls use Application Default Credentials (`gcloud auth application-default login`). SOW contents
are sent only to Gemini in your own project.

## The session

Trellis asks one question at a time. Every confirmed answer is saved immediately, so you can quit and
resume at any point. Anything you type that is not a command is treated as a question about the
engagement's documents.

| Command | What it does |
|---|---|
| `/ingest <files...>` | Adds PDF, DOCX, TXT or MD documents and extracts requirements for you to confirm. For a later document it shows what was added, changed or contradicted. |
| `/assess` | Proposes components for each requirement, asks their questions, runs the feasibility rules and writes `assessment.md`. Safe to re-run. |
| `/revisit <target>` | Changes an earlier answer (`helpdesk.region`), a shared answer (`identity.idp`) or an assumption (`A-003`). |
| `/remove <instance>` | Removes a component that was mapped by mistake. Run `/assess` afterwards to map what it covered. |
| `/withdraw <requirement-id>` | Marks a requirement as no longer wanted. |
| `/scaffold <repo-path>` | Generates the client repo. Refuses while a question is unanswered, a blocking assumption is open or a blocker is unacknowledged. Shows the drafted architecture overview and asks before using it. |
| `/update` | Applies changes since the last scaffold to the existing repo. |
| `/status` | Shows where the engagement stands and the suggested next step. |
| `/quit` | Leaves the session. |

Nothing the model proposes enters the engagement until you confirm it. Feasibility rules, the engagement
state, generation and merging are plain code.

## What a scaffold contains

- `agents/<name>/`: an ADK agent per agent component, created with Google's `agents-cli` (pinned to 1.13.0)
  and wired to its tools in `app/trellis_tools.py`.
- `infra/`: Google's genai-factory Gemini Enterprise blueprint, copied unmodified at a pinned commit, plus a
  generated variables file.
- `scripts/register_agents.sh`: registers deployed agents in Gemini Enterprise.
- `.github/workflows/`: pull request checks and on-demand deployment.
- `docs/`: architecture, assumptions log, SOW-to-component traceability, and a stub for each component that
  has no template yet.

Values Trellis cannot know are written as `REPLACE_ME` with a `trellis: manual` comment. Trellis generates;
it does not deploy.

## How updates work

`/scaffold` commits the generated files to a branch named `trellis/baseline` and starts `main` from it.
`/update` regenerates onto `trellis/baseline`, creates `trellis/update-<date>` from your current branch and
merges the baseline into it. Your team's changes are kept; clashes appear as ordinary merge conflicts for a
pull request. Trellis never resolves conflicts and never pushes. Do not commit to `trellis/baseline`.

## Packs

All domain knowledge lives in packs under `src/trellis/packs/` (or any directory in `TRELLIS_PACKS`):

```
<pack>/
  pack.yaml              name, version, domain
  components/*.yaml      catalogue entries
  rules.py               feasibility rules (optional)
  templates/             templates (optional)
```

| Pack | Coverage |
|---|---|
| `agentic` | ADK agents, Gemini Enterprise, connectors and MCP tools. Full scaffolding for 15 components, assessment for 11 more, 11 feasibility rules. |
| `foundations`, `data`, `ml_search` | Assessment only: they drive the interview and appear in the assessment, and the scaffold contains a stub for each. No feasibility rules yet. |

A component entry has an `id`, `title`, `description`, `signals` (phrases a SOW would use), `questions`,
an integration `route`, a launch `stage` with the date and URL it was verified from, and a `generator`:

- `agents_cli`: created by agents-cli, then `template` is rendered over it
- `template`: `templates/<template>/` is rendered once per instance
- `composed`: rendered inside another template
- `none`: assessment only

A question marked `shared: <key>` is asked once per engagement. A question of `type: instance` with
`instance_of: <id prefix>` must be answered with the name of an existing component, and is offered as a
list. A rule is a function decorated with
`@rule(id=..., severity=...)` that receives a context (`ctx.manifest`, `ctx.shared(key)`,
`ctx.instances(prefix)`) and returns `Finding` objects; cite the page each platform claim comes from.

Template conventions: every path segment is a Jinja2 template; files ending in `.j2` are rendered, others
are copied byte for byte; a template that renders to nothing writes no file; `templates/_repo/` is
rendered once per scaffold with the whole engagement.

Adding a pack requires no change to the code under `src/trellis/` outside `packs/`.

## Tests

```shell
uv run pytest                    # unit and end-to-end tests with a fake model and fake agents-cli
uv run pytest -m integration     # real agents-cli and uv (needs network); terraform and Gemini tests skip if unavailable
```

To refresh the end-to-end test's expected files after an intended change, run
`TRELLIS_UPDATE_GOLDEN=1 uv run pytest tests/golden` and review the diff.

## Known limits

- Launch stages and connector details were verified on 2026-11-10; entries older than 60 days are flagged.
  Google's own pages disagree about some stages; those entries are marked `unknown`.
- Registering an agent in Gemini Enterprise, CMEK through Terraform, and the generated deploy workflow have
  not been run against a live Google Cloud project.
- The `data_source` values for the Drive, Jira and ServiceNow connectors are unconfirmed and marked for
  manual checking in the generated variables file.
- Tool authentication (OAuth for vendor MCP servers) and the Model Armor check are left as marked stubs.
- On Windows, Terraform needs `git config --global core.longpaths true`.
