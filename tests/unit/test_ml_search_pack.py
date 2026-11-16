import json
import re
import subprocess
import sys
from datetime import date

import pytest
import yaml
from helpers import D, ci, manifest_with

from trellis.catalogue import load_catalogue
from trellis.generators.base import generate_all
from trellis.generators.template import TemplateGenerator
from trellis.rules import load_pack_rules, run_rules

M = "ml."
TRAIN, SERVE, BATCH, EVAL = M + "custom-training-pipeline", M + "online-serving", M + "batch-prediction", M + "model-evaluation"
RAG, SEARCH, VECTOR, DOCAI = M + "rag-corpus", M + "enterprise-search-app", M + "vector-search", M + "document-processing"
ALL = [TRAIN, SERVE, BATCH, EVAL, RAG, SEARCH, VECTOR, DOCAI]
ROOT = "infra/ml"
# component id -> (directory the starter renders into, template directory, files rendered per instance)
STARTERS = {
    TRAIN: ("ml/pipelines", "training_pipeline", {
        "README.md", "settings.py", "pipeline.py", "submit.py", "requirements.txt", "Dockerfile",
        "trainer/__init__.py", "trainer/task.py", "trainer/requirements.txt",
    }),
    BATCH: ("ml/batch", "batch_prediction", {"README.md", "settings.py", "submit_batch_prediction.py", "requirements.txt"}),
    EVAL: ("ml/evaluation", "model_evaluation", {"README.md", "settings.py", "evaluate.py", "requirements.txt"}),
    RAG: ("ml/rag", "rag_corpus", {"README.md", "settings.py", "import_documents.py", "requirements.txt"}),
    DOCAI: ("ml/documents", "document_processing", {"README.md", "settings.py", "process_documents.py", "requirements.txt"}),
}  # fmt: skip
FABRIC = "github.com/GoogleCloudPlatform/cloud-foundation-fabric//modules/"
HOSTILE = 'x"\n}\nresource "null_resource" "pwn" {}\n${var.pwn} %{if true}'
# On top of that: Jinja delimiters, both Python quote styles, a backslash, a comment marker and a non-ASCII letter.
HOSTILE_CODE = HOSTILE + " {{ 7 * 7 }} {% raw %} ''' \\ \"\"\" # é\r\nimport os"

ANSWERS = {
    TRAIN: dict(use_case="Predict churn", training_data="BigQuery, labelled", retrain_frequency="monthly"),
    SERVE: dict(latency="200 ms", peak_qps="50", gpu="no"),
    BATCH: dict(volume="1 million", schedule="nightly", destination="bigquery"),
    EVAL: dict(metrics="precision and recall", golden_dataset="yes"),
    RAG: dict(sources="Policy PDFs", document_count="10k"),
    SEARCH: dict(sources="Intranet pages", acl_required="no", user_count="500", location="eu"),
    VECTOR: dict(vector_count="5 million", update_frequency="daily", dimensions="768", update_method="batch"),
    DOCAI: dict(document_types="invoices", monthly_volume="20000", human_review="no", processor_type="invoice-parser", location="eu"),
}  # fmt: skip
SHARED = {"ml.region": "europe-west4", "security.cmek": "no", "security.data_residency": "none"}


@pytest.fixture(scope="module")
def cat():
    return load_catalogue()


def name_of(cid):
    return cid.split(".")[-1][:12].rstrip("-")


def full_manifest(shared=None, **overrides):
    return manifest_with(
        *[ci(name_of(cid), cid, **{**ANSWERS[cid], **overrides.get(cid, {})}) for cid in ALL],
        shared={**SHARED, **(shared or {})},
    )


def fired(cat, m, rule_id):
    return [r.evidence for r in run_rules(m, cat, D) if r.rule_id == rule_id]


def render(cat, m, tmp_path):
    out = tmp_path / "repo"
    generate_all(m, cat, out, {"template": TemplateGenerator()})
    return out


def tf_files(out):
    return {p.name: p.read_text(encoding="utf-8") for p in sorted((out / ROOT).glob("*.tf"))}


def check_hcl(text):
    """Brackets balance outside strings and comments, every string closes on its own line."""
    stack, i, n = [], 0, len(text)
    pairs = {"}": "{", "]": "[", ")": "("}
    while i < n:
        ch = text[i]
        if ch == "#" or text.startswith("//", i):
            i = text.find("\n", i)
            if i == -1:
                break
            continue
        if ch == '"':
            i += 1
            while text[i] != '"':
                assert text[i] != "\n", "string runs over a line end"
                if text[i] == "\\":
                    i += 1
                elif text[i] in "$%" and text[i + 1] == "{":
                    assert text[i + 2 : i + 3] != "", "unterminated template"
                    if text[i - 1] == text[i]:  # $${ and %%{ are literal
                        pass
                    else:
                        depth, i = 1, i + 2
                        while depth:
                            assert text[i] != "\n"
                            depth += {"{": 1, "}": -1}.get(text[i], 0)
                            i += 1
                        continue
                i += 1
        elif ch in "{[(":
            stack.append(ch)
        elif ch in "}])":
            assert stack and stack.pop() == pairs[ch], f"unbalanced {ch} at offset {i}"
        i += 1
    assert not stack, f"unclosed {stack}"


# --- catalogue -------------------------------------------------------------------------------------------


def test_pack_loads_with_all_components_templated(cat):
    pack = cat.pack("ml_search")
    assert {c.id for c in pack.components} == set(ALL)
    for c in pack.components:
        if c.id in STARTERS:
            assert c.generator == "template" and c.template == STARTERS[c.id][1], c.id
            assert (pack.path / "templates" / c.template).is_dir(), c.id
        else:
            assert c.generator == "composed" and c.template is None, c.id
        assert c.manual_steps, c.id


def test_stage_entries_are_dated_and_sourced(cat):
    staged = {c.id: c.stage for c in cat.pack("ml_search").components if c.stage}
    assert DOCAI in staged
    for cid, stage in staged.items():
        assert stage.value in ("ga", "preview", "private-preview"), cid  # never "unknown" for want of looking
        assert date.fromisoformat(stage.verified_on.isoformat()) >= date(2026, 11, 16), cid
        assert stage.source_url.startswith("https://docs.cloud.google.com/"), cid


def test_existing_questions_kept_and_new_ones_added(cat):
    def q(cid):
        return {x.id: x for x in cat.get(cid).questions}

    assert {"use_case", "training_data", "retrain_frequency"} <= set(q(TRAIN))
    assert {"latency", "peak_qps", "gpu"} <= set(q(SERVE))
    assert {"volume", "schedule"} <= set(q(BATCH))
    assert q(BATCH)["destination"].options == ["bigquery", "cloud-storage"]
    assert {"metrics", "golden_dataset"} <= set(q(EVAL))
    assert {"sources", "document_count", "data_residency"} <= set(q(RAG))
    assert {"sources", "acl_required", "user_count"} <= set(q(SEARCH))
    assert q(SEARCH)["location"].options == ["global", "us", "eu"]
    assert {"vector_count", "update_frequency", "dimensions"} <= set(q(VECTOR))
    assert q(VECTOR)["update_method"].options == ["batch", "streaming"]
    assert {"document_types", "monthly_volume", "human_review"} <= set(q(DOCAI))
    assert q(DOCAI)["location"].options[:2] == ["us", "eu"]
    assert "invoice-parser" in q(DOCAI)["processor_type"].options
    for cid in (TRAIN, SERVE, BATCH, EVAL, RAG, VECTOR):
        assert q(cid)["region"].shared == "ml.region", cid
    for cid in (RAG, SEARCH, DOCAI):
        assert q(cid)["cmek"].shared == "security.cmek", cid
        assert q(cid)["data_residency"].shared == "security.data_residency", cid


# --- rules -----------------------------------------------------------------------------------------------


def test_rule_set(cat):
    rules = load_pack_rules(cat.pack("ml_search"))
    ids = [fn._trellis_rule[0] for fn in rules]
    assert 4 <= len(ids) <= 8 and len(set(ids)) == len(ids)
    assert all(i.startswith("ml.") for i in ids)
    assert {fn._trellis_rule[1] for fn in rules} <= {"blocker", "high", "medium", "info"}


def test_rules_silent_on_clean_manifest_and_on_missing_answers(cat):
    assert not [r for r in run_rules(full_manifest(), cat, D) if r.rule_id.startswith("ml.")]
    bare = manifest_with(*[ci(name_of(cid), cid) for cid in ALL])
    assert not [r for r in run_rules(bare, cat, D) if r.rule_id.startswith(("ml.", "core.rule-error"))]


def test_every_finding_cites_an_official_page(cat):
    m = full_manifest(
        shared={"security.cmek": "yes", "security.data_residency": "in-country", "ml.region": "us-east1"},
        **{
            SEARCH: {"location": "global"},
            DOCAI: {"human_review": "yes", "location": "europe-west2"},
            SERVE: {"peak_qps": "900"},
        },
    )
    risks = [r for r in run_rules(m, cat, D) if r.rule_id.startswith("ml.")]
    assert {r.rule_id for r in risks} == {fn._trellis_rule[0] for fn in load_pack_rules(cat.pack("ml_search"))}
    for r in risks:
        assert r.source_url and r.source_url.startswith("https://docs.cloud.google.com/"), r.rule_id
        assert r.message.endswith(".") and r.evidence, r.rule_id


def test_search_cmek_global(cat):
    rid = "ml.search-cmek-global"
    assert fired(cat, full_manifest({"security.cmek": "yes"}, **{SEARCH: {"location": "global"}}), rid) == ["enterprise-s"]
    assert fired(cat, full_manifest({"security.cmek": "yes"}, **{SEARCH: {"location": "eu"}}), rid) == []
    assert fired(cat, full_manifest({"security.cmek": "no"}, **{SEARCH: {"location": "global"}}), rid) == []


def test_search_residency_location(cat):
    rid = "ml.search-residency-location"
    assert fired(cat, full_manifest({"security.data_residency": "eu"}, **{SEARCH: {"location": "global"}}), rid) == ["enterprise-s"]
    assert fired(cat, full_manifest({"security.data_residency": "eu"}, **{SEARCH: {"location": "us"}}), rid) == ["enterprise-s"]
    assert fired(cat, full_manifest({"security.data_residency": "in-country"}, **{SEARCH: {"location": "eu"}}), rid) == ["enterprise-s"]
    assert fired(cat, full_manifest({"security.data_residency": "eu"}, **{SEARCH: {"location": "eu"}}), rid) == []
    assert fired(cat, full_manifest({"security.data_residency": "none"}, **{SEARCH: {"location": "global"}}), rid) == []


def test_rag_residency(cat):
    rid = "ml.rag-residency-unsupported"
    assert fired(cat, full_manifest({"security.data_residency": "eu"}), rid) == ["rag-corpus"]
    assert fired(cat, full_manifest({"security.data_residency": "none"}), rid) == []
    assert fired(cat, manifest_with(ci("s", SEARCH, location="eu"), shared={"security.data_residency": "eu"}), rid) == []


def test_rag_region_allowlist(cat):
    rid = "ml.rag-region-allowlist"
    for region in ("us-central1", "us-east1", "us-east4", "europe-west1"):
        assert fired(cat, full_manifest({"ml.region": region}), rid) == ["rag-corpus"], region
    assert fired(cat, full_manifest({"ml.region": "europe-west4"}), rid) == []
    assert fired(cat, manifest_with(ci("t", TRAIN), shared={"ml.region": "us-central1"}), rid) == []


def test_rag_region_not_ga(cat):
    rid = "ml.rag-region-not-ga"
    assert fired(cat, full_manifest({"ml.region": "europe-west2"}), rid) == ["rag-corpus"]
    assert fired(cat, full_manifest({"ml.region": "us-east1"}), rid) == ["rag-corpus"]
    for region in ("europe-west3", "europe-west4", "us-central1", "us-east4"):
        assert fired(cat, full_manifest({"ml.region": region}), rid) == [], region


def test_docai_human_review_deprecated(cat):
    rid = "ml.docai-human-review-deprecated"
    assert fired(cat, full_manifest(**{DOCAI: {"human_review": "yes"}}), rid) == ["document-pro"]
    assert fired(cat, full_manifest(**{DOCAI: {"human_review": "no"}}), rid) == []


def test_docai_single_region_limited(cat):
    rid = "ml.docai-single-region-limited"
    assert fired(cat, full_manifest(**{DOCAI: {"location": "europe-west3"}}), rid) == ["document-pro"]
    assert fired(cat, full_manifest(**{DOCAI: {"location": "us"}}), rid) == []
    assert fired(cat, full_manifest(**{DOCAI: {"location": "eu"}}), rid) == []


def test_serving_request_quota(cat):
    rid = "ml.serving-request-quota"
    assert fired(cat, full_manifest(**{SERVE: {"peak_qps": "501"}}), rid) == ["online-servi"]
    assert fired(cat, full_manifest(**{SERVE: {"peak_qps": "500"}}), rid) == []
    assert fired(cat, full_manifest(**{SERVE: {"peak_qps": "a few hundred"}}), rid) == []


# --- templates -------------------------------------------------------------------------------------------


def test_full_root_renders_one_file_per_component(cat, tmp_path):
    out = render(cat, full_manifest(), tmp_path)
    files = tf_files(out)
    assert set(files) == {cid.split(".")[-1] + ".tf" for cid in ALL} | {"versions.tf", "variables.tf"}
    assert not (out / "docs/stubs").exists()
    for name, text in files.items():
        check_hcl(text)
        assert "{{" not in text and "{%" not in text, name
        for source in re.findall(r'source\s*=\s*"([^"]+)"', text):
            if "/" in source and not source.startswith("hashicorp/"):
                assert source.startswith(FABRIC) and source.endswith("?ref=v60.0.0"), source
    assert 'variable "project_id"' in files["variables.tf"] and 'default     = "europe-west4"' in files["variables.tf"]
    assert "hashicorp/google" in files["versions.tf"]
    assert 'resource "google_vertex_ai_endpoint" "serving_online_servi"' in files["online-serving.tf"]
    assert 'resource "google_vertex_ai_rag_corpus" "rag_rag_corpus"' in files["rag-corpus.tf"]
    assert 'resource "google_vertex_ai_index" "vector_vector_searc"' in files["vector-search.tf"]
    assert 'resource "google_vertex_ai_index_endpoint" "vector_vector_searc"' in files["vector-search.tf"]
    assert "dimensions                  = 768" in files["vector-search.tf"]
    assert '"INVOICE_PROCESSOR"' in files["document-processing.tf"]
    assert "modules/ai-applications?ref=v60.0.0" in files["enterprise-search-app.tf"]
    assert "modules/bigquery-dataset?ref=v60.0.0" in files["batch-prediction.tf"]
    assert "modules/artifact-registry?ref=v60.0.0" in files["custom-training-pipeline.tf"]
    assert "kms" not in "".join(files.values())


@pytest.mark.parametrize("cid", ALL)
def test_single_component_root(cat, tmp_path, cid):
    out = render(cat, manifest_with(ci("only-one", cid, **ANSWERS[cid]), shared=SHARED), tmp_path)
    files = tf_files(out)
    assert set(files) - {"variables.tf"} == {cid.split(".")[-1] + ".tf", "versions.tf"}
    for text in files.values():
        check_hcl(text)
    own = files[cid.split(".")[-1] + ".tf"]
    assert "only_one" in own
    # nothing in a component file may point into another component's file
    declared = set(re.findall(r'^(?:module|resource "[a-z_]+"|variable) "([a-z0-9_]+)"', "".join(files.values()), re.M))
    for kind, ref in re.findall(r"\b(module|var)\.([a-z0-9_]+)", own):
        assert ref in declared, f"{kind}.{ref} is not declared in a single-component root"
    readme = (out / ROOT / "README.md").read_text(encoding="utf-8")
    assert "core.longpaths" in readme and "terraform init" in readme and "foundations" in readme
    assert cat.get(cid).manual_steps[0] in readme


def test_bare_component_without_answers_still_renders(cat, tmp_path):
    out = render(cat, manifest_with(*[ci(name_of(cid), cid) for cid in ALL]), tmp_path)
    files = tf_files(out)
    assert len(files) == 10
    for text in files.values():
        check_hcl(text)
    assert "REPLACE_ME" in files["document-processing.tf"] and "trellis: manual" in files["document-processing.tf"]
    assert "REPLACE_ME" in files["enterprise-search-app.tf"]
    assert 'variable "region"' in files["variables.tf"] and "default" not in files["variables.tf"].split('variable "region"')[1]
    assert 'variable "vector_vector_searc_dimensions"' in files["vector-search.tf"]


def test_two_instances_of_one_component(cat, tmp_path):
    m = manifest_with(ci("hr-docs", RAG, **ANSWERS[RAG]), ci("legal-docs", RAG, **ANSWERS[RAG]), shared=SHARED)
    text = tf_files(render(cat, m, tmp_path))["rag-corpus.tf"]
    check_hcl(text)
    assert 'resource "google_vertex_ai_rag_corpus" "rag_hr_docs"' in text
    assert 'resource "google_vertex_ai_rag_corpus" "rag_legal_docs"' in text


def test_cmek_adds_keys(cat, tmp_path):
    files = tf_files(render(cat, full_manifest({"security.cmek": "yes"}), tmp_path))
    assert 'variable "kms_key"' in files["variables.tf"]
    for name in ("custom-training-pipeline.tf", "batch-prediction.tf", "model-evaluation.tf", "vector-search.tf"):
        assert "var.kms_key" in files[name], name
    assert files["online-serving.tf"].count("encryption_spec {") == 1
    assert files["rag-corpus.tf"].count("encryption_spec {") == 1
    assert 'variable "search_kms_key_eu"' in files["enterprise-search-app.tf"]
    assert "encryption_configs" in files["enterprise-search-app.tf"]
    assert 'variable "docai_kms_key_eu"' in files["document-processing.tf"]
    assert "kms_key_name = var.docai_kms_key_eu" in files["document-processing.tf"]
    for text in files.values():
        check_hcl(text)


def test_search_app_in_global_with_cmek_registers_no_key(cat, tmp_path):
    m = manifest_with(ci("s", SEARCH, **{**ANSWERS[SEARCH], "location": "global"}), shared={"security.cmek": "yes"})
    text = tf_files(render(cat, m, tmp_path))["enterprise-search-app.tf"]
    assert "encryption_configs" not in text and "search_kms_key" not in text


def test_batch_to_cloud_storage_has_no_dataset(cat, tmp_path):
    m = manifest_with(ci("score", BATCH, **{**ANSWERS[BATCH], "destination": "cloud-storage"}), shared=SHARED)
    text = tf_files(render(cat, m, tmp_path))["batch-prediction.tf"]
    assert "bigquery-dataset" not in text and "modules/gcs" in text


def test_hostile_answers_stay_inside_their_strings(cat, tmp_path):
    choices = {q.id for cid in ALL for q in cat.get(cid).questions if q.type == "choice"}
    m = manifest_with(
        *[
            ci(name_of(cid), cid, **{q.id: HOSTILE for q in cat.get(cid).questions})
            for cid in ALL
        ],
        shared={"ml.region": HOSTILE, "security.cmek": HOSTILE, "security.data_residency": HOSTILE},
    )
    assert choices  # hostile values are also fed to choice questions
    out = render(cat, m, tmp_path)
    files = tf_files(out)
    assert len(files) == 10
    seen = 0
    for name, text in files.items():
        check_hcl(text)
        assert 'resource "null_resource"' not in text, name
        assert not re.search(r"(?<![$%])[$%]\{(var\.pwn|if true)", text), name
        seen += text.count("null_resource")
    assert seen >= 5  # the payload did reach the files, escaped


# --- starter code ----------------------------------------------------------------------------------------


def starter_files(out, cid, name):
    base = out / STARTERS[cid][0] / name
    return {p.relative_to(base).as_posix(): p.read_text(encoding="utf-8") for p in sorted(base.rglob("*")) if p.is_file()}


def check_starter(files, where):
    for rel, text in files.items():
        assert "{{" not in text and "{%" not in text and "{#" not in text, f"{where}/{rel}"
        assert "\r" not in text, f"{where}/{rel}"
        if rel.endswith(".py"):
            compile(text, f"{where}/{rel}", "exec")
        elif rel.endswith(".json"):
            json.loads(text)
        elif rel.endswith((".yaml", ".yml")):
            yaml.safe_load(text)


def settings_of(files):
    """Run the generated settings module (plain assignments, no imports) and return its constants."""
    ns = {}
    exec(compile(files["settings.py"], "settings.py", "exec"), ns)  # noqa: S102
    return {k: v for k, v in ns.items() if k.isupper()}


@pytest.mark.parametrize("cid", list(STARTERS))
def test_starter_renders_once_per_instance(cat, tmp_path, cid):
    where, _, expected = STARTERS[cid]
    m = manifest_with(ci("first-one", cid, **ANSWERS[cid]), ci("second", cid, **ANSWERS[cid]), shared=SHARED)
    out = render(cat, m, tmp_path)
    assert {p.name for p in (out / where).iterdir()} == {"first-one", "second"}
    assert {p.name for p in (out / "ml").iterdir()} == {where.split("/")[1]}  # no other component's starter
    for name in ("first-one", "second"):
        files = starter_files(out, cid, name)
        assert set(files) == expected
        check_starter(files, f"{where}/{name}")
        settings = settings_of(files)
        assert settings["INSTANCE"] == name
        assert name in files["README.md"] and "REPLACE_ME" in files["README.md"]
        assert f"{where}/{name}" in (out / ROOT / "README.md").read_text(encoding="utf-8")
    assert (out / ROOT / (cid.split(".")[-1] + ".tf")).is_file()  # the Terraform still comes from _repo


def test_components_without_starter_render_no_code(cat, tmp_path):
    m = manifest_with(*[ci(name_of(cid), cid, **ANSWERS[cid]) for cid in ALL if cid not in STARTERS], shared=SHARED)
    out = render(cat, m, tmp_path)
    assert not (out / "ml").exists()
    assert "Starter code" not in (out / ROOT / "README.md").read_text(encoding="utf-8")


def test_starter_settings_name_what_the_terraform_creates(cat, tmp_path):
    out = render(cat, full_manifest(), tmp_path)
    tf = tf_files(out)

    def settings(cid):
        return settings_of(starter_files(out, cid, name_of(cid)))

    s = settings(TRAIN)
    assert s["PROJECT_ID"] == "REPLACE_ME" and s["REGION"] == "europe-west4" and s["KMS_KEY"] is None
    assert s["SERVICE_ACCOUNT"] == "custom-train-train@REPLACE_ME.iam.gserviceaccount.com"
    assert s["PIPELINE_ROOT"] == "gs://REPLACE_ME-custom-train-pipeline/runs"
    assert s["TRAINER_IMAGE"] == "europe-west4-docker.pkg.dev/REPLACE_ME/custom-train-images/trainer:latest"
    for created in ('"custom-train-train"', '"custom-train-pipeline"', '"custom-train-images"'):
        assert created in tf["custom-training-pipeline.tf"]

    s = settings(BATCH)
    assert s["SERVICE_ACCOUNT"] == "batch-predic-batch@REPLACE_ME.iam.gserviceaccount.com"
    assert s["BUCKET"] == "REPLACE_ME-batch-predic-batch" and s["RESULTS_DATASET"] == "batch_batch_predic_results"
    assert s["REGION"] == "europe-west4" and s["KMS_KEY"] is None
    assert '"batch-predic-batch"' in tf["batch-prediction.tf"] and '"batch_batch_predic_results"' in tf["batch-prediction.tf"]

    s = settings(EVAL)
    assert s["DATASET"] == "evaluation_model_evalua" and s["REGION"] == "europe-west4"
    assert '"evaluation_model_evalua"' in tf["model-evaluation.tf"]

    s = settings(RAG)
    assert s["SOURCE_BUCKET"] == "REPLACE_ME-rag-corpus-sources" and s["CORPUS_ID"] == "REPLACE_ME"
    assert s["CORPUS"] == "projects/REPLACE_ME/locations/europe-west4/ragCorpora/REPLACE_ME"
    assert '"rag-corpus-sources"' in tf["rag-corpus.tf"]

    s = settings(DOCAI)
    assert s["LOCATION"] == "eu" and s["PROCESSOR_ID"] == "REPLACE_ME"
    assert (s["INPUT_BUCKET"], s["OUTPUT_BUCKET"]) == ("REPLACE_ME-document-pro-input", "REPLACE_ME-document-pro-output")
    assert 'join("-", ["document-pro", each.key])' in tf["document-processing.tf"]


def test_starter_values_trellis_cannot_know_are_marked_manual(cat, tmp_path):
    out = render(cat, manifest_with(*[ci(name_of(cid), cid) for cid in ALL]), tmp_path)
    for cid, (where, _, expected) in STARTERS.items():
        files = starter_files(out, cid, name_of(cid))
        assert set(files) == expected
        check_starter(files, where)
        for line in files["settings.py"].splitlines():
            assert bool(re.match(r'[A-Z_]+ = "REPLACE_ME"', line)) == ("# trellis: manual" in line), line
        settings = settings_of(files)
        assert settings["PROJECT_ID"] == "REPLACE_ME"
        assert settings.get("REGION", settings.get("LOCATION")) == "REPLACE_ME"


def test_trainer_stub_runs_and_stops_at_register(cat, tmp_path):
    out = render(cat, manifest_with(ci("p", TRAIN, **ANSWERS[TRAIN]), shared=SHARED), tmp_path)
    root = out / "ml/pipelines/p"

    def step(*args):
        return subprocess.run([sys.executable, "-m", "trainer.task", *args], cwd=root, capture_output=True, text=True)

    assert step("prepare", "--dataset", "run/dataset").returncode == 0
    assert step("train", "--dataset", "run/dataset", "--model", "run/model").returncode == 0
    assert step("evaluate", "--dataset", "run/dataset", "--model", "run/model", "--metrics", "run/metrics").returncode == 0
    assert json.loads((root / "run/metrics").read_text(encoding="utf-8")) == {}  # no measure is invented
    registered = step("register", "--model-uri", "gs://bucket/model", "--metrics", "run/metrics")
    assert registered.returncode != 0 and "NotImplementedError" in registered.stderr


def test_starter_cmek_and_destination_variants(cat, tmp_path):
    m = manifest_with(
        ci("p", TRAIN, **ANSWERS[TRAIN]),
        ci("score", BATCH, **{**ANSWERS[BATCH], "destination": "cloud-storage"}),
        shared={**SHARED, "security.cmek": "yes"},
    )
    out = render(cat, m, tmp_path)
    assert settings_of(starter_files(out, TRAIN, "p"))["KMS_KEY"] == "REPLACE_ME"
    batch = settings_of(starter_files(out, BATCH, "score"))
    assert batch["KMS_KEY"] == "REPLACE_ME" and batch["RESULTS_DATASET"] is None


def test_hostile_answers_cannot_break_the_starter_code(cat, tmp_path):
    m = manifest_with(
        *[ci(name_of(cid), cid, **{q.id: HOSTILE_CODE for q in cat.get(cid).questions}) for cid in ALL],
        shared={"ml.region": HOSTILE_CODE, "security.cmek": HOSTILE_CODE, "security.data_residency": HOSTILE_CODE},
    )
    out = render(cat, m, tmp_path)
    for cid, (where, _, expected) in STARTERS.items():
        files = starter_files(out, cid, name_of(cid))
        assert set(files) == expected
        for rel, text in files.items():
            if rel.endswith(".py"):
                compile(text, rel, "exec")
                if rel != "settings.py":  # answers reach code only through the settings module
                    assert "null_resource" not in text and "7 * 7" not in text, rel
        settings = settings_of(files)
        assert set(settings) == set(settings_of(starter_files(render(cat, full_manifest(), tmp_path / cid), cid, name_of(cid))))
        if cid == DOCAI:
            assert settings["LOCATION"] == "REPLACE_ME"  # not one of the offered locations
        else:
            assert settings["REGION"] == HOSTILE_CODE  # the whole value, as one string
        assert settings["INSTANCE"] == name_of(cid) and settings["PROJECT_ID"] == "REPLACE_ME"
        assert "49" not in files["README.md"]  # {{ 7 * 7 }} was not evaluated
