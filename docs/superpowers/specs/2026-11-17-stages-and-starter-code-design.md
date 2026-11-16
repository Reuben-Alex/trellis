# Launch stages, starter code, and stage refresh

Date: 2026-11-17
Builds on: `2026-11-10-trellis-core-design.md` and `2026-11-16-packs-foundations-data-ml-design.md`.

## Intent

Three roadmap items:

1. Record launch-stage data for the 25 components of the `foundations`, `data` and `ml_search` packs.
2. Generate starter code for the `data` and `ml_search` packs, so a scaffold is useful to an engineer on day
   one and not only to whoever applies the Terraform.
3. Give maintainers a way to re-verify recorded launch stages against Google's documentation.

## 1. Launch-stage data

- For each component add `stage: {value, verified_on: 2026-11-17, source_url}` **only** where an official
  Google page read during this work states the launch stage (a release note saying "generally available",
  a Preview banner, a launch-stage table). Record `preview` or `private-preview` where the page says so.
- Where no page states it, leave `stage` out. Do not record `unknown` as a substitute for not having looked,
  and do not infer GA from the absence of a banner.
- A component spanning several products takes the least mature stage among the products its template
  actually creates.

## 2. Starter code

**Approaches considered**

1. **Per-instance templates beside the Terraform (chosen).** A component that gets starter code changes from
   `generator: composed` to `generator: template` with a `template:` directory, rendered once per instance.
   Its Terraform stays in the pack's `_repo` root, which finds instances by catalogue id regardless of
   generator.
2. **Render starter code from `_repo`.** Rejected: `_repo` is rendered once, so it cannot create one
   directory per instance.
3. **Separate "code" components.** Rejected: doubles the catalogue and the interview for no gain.

**Conventions**

- Rendered locations: `data/<kind>/<instance-name>/` and `ml/<kind>/<instance-name>/`, for example
  `data/dataform/<name>/`, `data/dags/<name>/`, `ml/pipelines/<name>/`.
- Each starter is small, runnable in principle, and obviously a skeleton: one worked example of the pattern,
  a README saying what to change, no business logic invented from the SOW.
- Answers reach code through `tojson` or an equivalent safe encoding for the target language. Values Trellis
  cannot know are `REPLACE_ME` with a `trellis: manual` comment in that language's comment syntax.
- Only add starter code where there is a real artefact for an engineer to extend. Pure-infrastructure
  components keep `generator: composed`.
- Verify as far as this machine allows and say exactly how far: Python must compile; YAML and JSON must
  parse; where a real toolchain check is practical without credentials (for example compiling a pipeline
  definition, or a Dataform compile through `npx`), run it as an integration test.

## 3. `trellis refresh-stages`

A maintainer command, outside any engagement session:

```
trellis refresh-stages [--pack <name>]
```

- For each component that has a `stage`, fetch `stage.source_url`, reduce the page to text, and ask the model
  for the launch stage of that component together with the sentence it relied on.
- **Evidence guard:** the quoted sentence must occur in the fetched text (whitespace-insensitive). If it does
  not, the reading is discarded and reported as unverified; nothing changes.
- Show three groups: changed, confirmed unchanged, and could not check (fetch failed, unverified reading, or
  the model answered `unknown`). For each changed entry the maintainer accepts or skips. Confirmed entries
  have `verified_on` bumped after one confirmation for the whole group.
- Accepted changes are written back into the component's YAML by editing the `stage` block in place; the rest
  of the file is left byte-for-byte as it was.
- Components without a `stage` are counted and reported, not touched.
- The model interface gains one method, `read_stage`, implemented by `GeminiLLM` and `FakeLLM`.

## Non-goals

- Discovering new source URLs, or checking anything other than launch stage.
- Running `refresh-stages` automatically or on a schedule.
- Verifying starter code against live Google Cloud services.
