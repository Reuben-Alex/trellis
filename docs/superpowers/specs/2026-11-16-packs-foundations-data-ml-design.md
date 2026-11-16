# Foundations, data and ML/search packs: templates and rules

Date: 2026-11-16
Builds on: `2026-11-10-trellis-core-design.md` (read its sections 5 and 8 and all Amendments first).

## Intent

The `foundations`, `data` and `ml_search` packs are assessment-only today: 25 components with interview
questions, no templates, no feasibility rules. This work brings each to the level of the `agentic` pack so
that a SOW covering landing-zone, data-platform or ML/search work produces real infrastructure in the
scaffold and real feasibility findings in the assessment.

## Decisions

- **Infrastructure only.** Templates are Terraform. No application code (no Dataform SQL, DAGs, pipeline or
  training code) in this pass.
- **Reuse official modules.** Use Cloud Foundation Fabric modules pinned to `v60.0.0`
  (`github.com/GoogleCloudPlatform/cloud-foundation-fabric//modules/<name>?ref=v60.0.0`). Use plain
  `google` / `google-beta` provider resources only where Fabric has no module.
- **Every rule cites a source.** A rule that states a platform fact must carry a `source_url` to an official
  Google page that was actually fetched and read during this work (2026-11-16). No rule from memory.
- **No core changes.** Everything lives inside the pack directory. If a pack seems to need a change under
  `src/trellis/*.py`, that is reported, not made.

### Approaches considered

1. **One Terraform root per pack, one file per component (chosen).** Each pack's `templates/_repo/` renders
   `infra/<area>/` with one `<component>.tf.j2` per component. A component file renders to nothing when the
   engagement has no instance of it, so the file is not written. Simple, composable, and each root validates
   on its own.
2. **Vendor Fabric FAST stages** (as the agentic pack vendors genai-factory). Rejected: FAST is a large,
   opinionated multi-stage landing zone that assumes its own bootstrap; it cannot be driven by a handful of
   interview answers, and vendoring it would copy thousands of files into every client repo.
3. **One root per component instance.** Rejected: components reference each other (a subnet's network, a
   dataset's project), which is natural inside one root and awkward across many.

## Conventions (all three packs)

**Layout rendered into the client repo**

| Pack | Directory | Root files |
|---|---|---|
| `foundations` | `infra/foundations/` | `versions.tf`, `variables.tf`, `README.md`, one `.tf` per component present |
| `data` | `infra/data/` | same |
| `ml_search` | `infra/ml/` | same |

- Source lives in `src/trellis/packs/<pack>/templates/_repo/infra/<dir>/`.
- Component files are named after the component id's last segment, e.g. `bigquery-warehouse.tf.j2`.
- Components whose template is implemented change from `generator: none` to `generator: composed`.
  A component that cannot sensibly be expressed in Terraform stays `generator: none`, with the reason in its
  `description`.
- Each root must pass `terraform validate` with **every** component present and with **any single**
  component present on its own. Cross-file references must therefore be guarded in the template or avoided
  (prefer variables such as `var.project_id` over references into another component's file).
- Several instances of one component are supported: loop over `instances_of("<id>")`; Terraform names use
  the instance name with `-` replaced by `_`.
- Answers reach HCL through the `tojson` filter. Values Trellis cannot know are `"REPLACE_ME"` with a
  trailing `# trellis: manual — <what to supply>` comment. Never guess identifiers.
- Roots are independent: each declares the variables it needs (`project_id`, `region`, and for foundations
  `organization_id`, `billing_account`). The README states the apply order (foundations, then data/ML).
- `README.md.j2` per root: what is in it, the apply steps, the manual steps, and the Windows long-path note
  (`git config --global core.longpaths true`).

**Catalogue entries**

- Keep every existing component id and every question id that `tests/unit/test_assessment_packs.py` names.
- Add questions where a template or rule needs an answer; prefer `choice` questions; reuse the shared keys
  `security.cmek`, `security.data_residency`, `security.vpc_sc`, `identity.idp` with their existing options.
- Add `manual_steps` (plain sentences) for anything the operator must do by hand.
- Add `stage` (value, `verified_on: 2026-11-16`, `source_url`) only where the launch stage was read from an
  official page during this work. Otherwise leave it out.
- Component YAML is edited directly; it is the source of truth.

**Rules** (`src/trellis/packs/<pack>/rules.py`)

- 4 to 8 rules per pack, each a real constraint that makes a SOW infeasible or risky: regional
  availability, residency, CMEK support, quotas, prerequisites (an organization, a billing account,
  connectivity), lead times, feature limits.
- Follow the agentic pack's `rules.py` for style: `@rule(id="<pack-prefix>.<slug>", severity=...)`, one plain
  sentence stating the constraint and what to change, deterministic `evidence`, `source_url`.
- A rule is silent when the answer it depends on is missing.
- Rule ids use the component id prefix: `foundations.`, `data.`, `ml.`.

**Tests**

- `tests/unit/test_<pack>_pack.py`: the pack loads; for each rule a firing and a non-firing case; templates
  render for a manifest with every component and for single-component manifests; rendered `.tf` files have
  balanced braces and brackets and no leftover `{{` or `{%`; a hostile answer (quotes, newline, `${`) does not
  break out of its string.
- `tests/integration/test_<pack>_real.py` (`@pytest.mark.integration`, skipped when `terraform` is not on
  PATH): `terraform init -backend=false` and `terraform validate` on the root generated with every component,
  and on at least two single-component roots.
- TDD: write each test, watch it fail, then implement.

## Starting map (a hint, not a mandate)

| Component | Fabric module or resource |
|---|---|
| `foundations.org-hierarchy` | `organization`, `folder` |
| `foundations.project-factory` | `project` or `project-factory` |
| `foundations.shared-vpc-networking` | `net-vpc`, `net-vpc-firewall`, `net-cloudnat` |
| `foundations.hybrid-connectivity` | `net-vpn-ha`, `net-vlan-attachment` |
| `foundations.identity-federation` | `google_iam_workforce_pool*`, `cloud-identity-group` |
| `foundations.org-policies-security-baseline` | `organization` (`org_policies`) |
| `foundations.vpc-service-controls` | `vpc-sc` |
| `foundations.logging-monitoring` | `logging-bucket`, organization log sinks |
| `foundations.cicd-baseline` | workload identity pool for GitHub, `iam-service-account` |
| `data.bigquery-warehouse` | `bigquery-dataset` |
| `data.batch-ingestion` | `gcs`, `google_bigquery_data_transfer_config` |
| `data.cdc-replication` | `google_datastream_*` |
| `data.stream-processing` | `pubsub` |
| `data.sql-transformation` | `dataform-repository` |
| `data.orchestration` | `google_composer_environment` |
| `data.governance-catalogue` | `dataplex`, `data-catalog-policy-tag` |
| `data.bi-semantic-layer` | `looker-core` |
| `ml.custom-training-pipeline` | `gcs`, `artifact-registry`, `iam-service-account` |
| `ml.online-serving` | `google_vertex_ai_endpoint` |
| `ml.batch-prediction` | `gcs`, `bigquery-dataset`, `iam-service-account` |
| `ml.model-evaluation` | `bigquery-dataset` |
| `ml.rag-corpus` | `google_vertex_ai_rag_corpus` |
| `ml.enterprise-search-app` | `ai-applications` |
| `ml.vector-search` | `google_vertex_ai_index`, `google_vertex_ai_index_endpoint` |
| `ml.document-processing` | `google_document_ai_processor`, `gcs` |

## Non-goals

- Application or pipeline code.
- Deploying anything, or verifying against a live Google Cloud project.
- Changes to the core, to the agentic pack, or to other packs.

## Left to the builder

Which module variables to set, the exact set of rules (within the constraints above), which extra questions
to add, and file-level structure inside each root.
