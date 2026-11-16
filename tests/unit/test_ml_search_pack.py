import re

import pytest
from helpers import D, ci, manifest_with

from trellis.catalogue import load_catalogue
from trellis.generators.base import generate_all
from trellis.rules import load_pack_rules, run_rules

M = "ml."
TRAIN, SERVE, BATCH, EVAL = M + "custom-training-pipeline", M + "online-serving", M + "batch-prediction", M + "model-evaluation"
RAG, SEARCH, VECTOR, DOCAI = M + "rag-corpus", M + "enterprise-search-app", M + "vector-search", M + "document-processing"
ALL = [TRAIN, SERVE, BATCH, EVAL, RAG, SEARCH, VECTOR, DOCAI]
ROOT = "infra/ml"
FABRIC = "github.com/GoogleCloudPlatform/cloud-foundation-fabric//modules/"
HOSTILE = 'x"\n}\nresource "null_resource" "pwn" {}\n${var.pwn} %{if true}'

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
    generate_all(m, cat, out, {})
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
        assert c.generator == "composed", c.id
        assert c.manual_steps, c.id
        if c.stage:
            assert c.stage.verified_on.isoformat() == "2026-11-16" and c.stage.source_url.startswith("https://")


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
