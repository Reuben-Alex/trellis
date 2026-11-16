"""Feasibility rules for the ML and search pack. Each platform claim cites the page it was read from (2026-11-16)."""

from trellis.rules import Finding, rule

SEARCH_DOCS = "https://docs.cloud.google.com/generative-ai-app-builder/docs"
RAG_OVERVIEW = "https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/rag-overview"
DOCAI_DOCS = "https://docs.cloud.google.com/document-ai/docs"
PLATFORM_QUOTAS = "https://docs.cloud.google.com/gemini-enterprise-agent-platform/machine-learning/quotas"

SEARCH = "ml.enterprise-search-app"
RAG = "ml.rag-corpus"
DOCAI = "ml.document-processing"
SERVING = "ml.online-serving"

# RAG Engine region table as published on 2026-11-16.
RAG_ALLOWLIST_REGIONS = ("us-central1", "us-east1", "us-east4", "europe-west1")
RAG_GA_REGIONS = ("europe-west3", "europe-west4", "us-central1", "us-east4")
DOCAI_MULTI_REGIONS = ("us", "eu")
ONLINE_REQUESTS_PER_MINUTE = 30_000


@rule(id="ml.search-cmek-global", severity="blocker")
def search_cmek_global(ctx):
    if ctx.shared("security.cmek") != "yes":
        return []
    return [
        Finding(
            message="Agent Search supports CMEK only for apps and data stores in the us or eu multi-region, not in global; move the search app to us or eu or drop the CMEK requirement.",
            evidence=c.instance_name,
            source_url=f"{SEARCH_DOCS}/cmek",
        )
        for c in ctx.instances(SEARCH)
        if c.answers.get("location") == "global"
    ]


@rule(id="ml.search-residency-location", severity="blocker")
def search_residency_location(ctx):
    residency = ctx.shared("security.data_residency")
    if residency in (None, "none"):
        return []
    findings = []
    for c in ctx.instances(SEARCH):
        location = c.answers.get("location")
        if not location or location == residency:
            continue
        if residency == "in-country":
            message = "Agent Search keeps data at rest only in the us or eu multi-region and offers no single-country location; agree us or eu with the client or use a different search product."
        else:
            message = f"Agent Search keeps data at rest in a multi-region only when the app uses that multi-region; the app is in {location} but the client requires {residency}, so move it to {residency}."
        findings.append(Finding(message=message, evidence=c.instance_name, source_url=f"{SEARCH_DOCS}/locations"))
    return findings


@rule(id="ml.rag-residency-unsupported", severity="blocker")
def rag_residency_unsupported(ctx):
    if ctx.shared("security.data_residency") in (None, "none"):
        return []
    return [
        Finding(
            message="RAG Engine does not support data residency controls; relax the residency requirement for this corpus or build retrieval on a service that supports it.",
            evidence=c.instance_name,
            source_url=RAG_OVERVIEW,
        )
        for c in ctx.instances(RAG)
    ]


@rule(id="ml.rag-region-allowlist", severity="high")
def rag_region_allowlist(ctx):
    region = ctx.shared("ml.region")
    if region not in RAG_ALLOWLIST_REGIONS:
        return []
    return [
        Finding(
            message=f"RAG Engine in {region} is open only to allowlisted projects; a new project must be added to the allowlist or use another region such as europe-west4.",
            evidence=c.instance_name,
            source_url=RAG_OVERVIEW,
        )
        for c in ctx.instances(RAG)
    ]


@rule(id="ml.rag-region-not-ga", severity="medium")
def rag_region_not_ga(ctx):
    region = ctx.shared("ml.region")
    if not region or region in RAG_GA_REGIONS:
        return []
    return [
        Finding(
            message=f"RAG Engine is generally available only in {', '.join(RAG_GA_REGIONS)}; in {region} it is in preview or not offered, so confirm the region or move the corpus.",
            evidence=c.instance_name,
            source_url=RAG_OVERVIEW,
        )
        for c in ctx.instances(RAG)
    ]


@rule(id="ml.docai-human-review-deprecated", severity="high")
def docai_human_review_deprecated(ctx):
    return [
        Finding(
            message="Document AI Human-in-the-Loop has been deprecated since 16 January 2024; plan and price a review step outside Document AI.",
            evidence=c.instance_name,
            source_url=f"{DOCAI_DOCS}/deprecation",
        )
        for c in ctx.instances(DOCAI)
        if c.answers.get("human_review") == "yes"
    ]


@rule(id="ml.docai-single-region-limited", severity="medium")
def docai_single_region_limited(ctx):
    return [
        Finding(
            message=f"Document AI has limited support in single regions such as {c.answers['location']}: not every processor and version is offered there; confirm the chosen processor is available or use the us or eu multi-region.",
            evidence=c.instance_name,
            source_url=f"{DOCAI_DOCS}/regions",
        )
        for c in ctx.instances(DOCAI)
        if c.answers.get("location") and c.answers["location"] not in DOCAI_MULTI_REGIONS
    ]


@rule(id="ml.serving-request-quota", severity="medium")
def serving_request_quota(ctx):
    findings = []
    for c in ctx.instances(SERVING):
        raw = c.answers.get("peak_qps", "").strip()
        if raw.isdigit() and int(raw) * 60 > ONLINE_REQUESTS_PER_MINUTE:
            findings.append(
                Finding(
                    message=f"A peak of {raw} requests per second exceeds the default quota of 30,000 online inference requests per minute per project and region on public endpoints; request a quota increase early.",
                    evidence=c.instance_name,
                    source_url=PLATFORM_QUOTAS,
                )
            )
    return findings
