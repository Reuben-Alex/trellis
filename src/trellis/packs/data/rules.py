"""Feasibility rules for the data pack. Each platform claim cites the page it was read from (2026-11-16)."""

from trellis.rules import Finding, rule

DOCS = "https://docs.cloud.google.com"
LOOKER_OVERVIEW = f"{DOCS}/looker/docs/looker-core-overview"
WAREHOUSE = "data.bigquery-warehouse"
BATCH = "data.batch-ingestion"
CDC = "data.cdc-replication"
ORCHESTRATION = "data.orchestration"
BI = "data.bi-semantic-layer"


def _in_residency(location: str, residency: str) -> bool:
    multi_region, region_prefix = {"eu": ("eu", "europe-"), "us": ("us", "us-")}[residency]
    return location == multi_region or location.startswith(region_prefix)


@rule(id="data.residency-location-mismatch", severity="blocker")
def residency_location_mismatch(ctx):
    residency = ctx.shared("security.data_residency")
    if residency not in ("eu", "us"):
        return []
    findings = []
    for wh in ctx.instances(WAREHOUSE):
        location = wh.answers.get("location", "").strip().lower()
        if location and not _in_residency(location, residency):
            findings.append(
                Finding(
                    message=f"BigQuery location '{location}' is outside the required {residency.upper()} residency, and a dataset's location cannot be changed after creation; choose a location inside the residency boundary.",
                    evidence=wh.instance_name,
                    source_url=f"{DOCS}/bigquery/docs/locations",
                )
            )
    return findings


@rule(id="data.transfer-min-interval", severity="high")
def transfer_min_interval(ctx):
    return [
        Finding(
            message="Recurring Cloud Storage transfers into BigQuery cannot run more often than every 15 minutes; relax the load interval or move this source to streaming or change data capture.",
            evidence=b.instance_name,
            source_url=f"{DOCS}/bigquery/docs/cloud-storage-transfer",
        )
        for b in ctx.instances(BATCH)
        if b.answers.get("schedule") == "under-15-minutes"
    ]


@rule(id="data.cdc-unsupported-source", severity="blocker")
def cdc_unsupported_source(ctx):
    return [
        Finding(
            message="Datastream replicates from MySQL, Oracle, PostgreSQL, SQL Server, MongoDB and Spanner databases only; use a different replication tool for this source or drop it from scope.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/datastream/docs/sources",
        )
        for c in ctx.instances(CDC)
        if c.answers.get("source_engine") == "other"
    ]


@rule(id="data.cdc-no-private-connectivity", severity="medium")
def cdc_no_private_connectivity(ctx):
    return [
        Finding(
            message="Without private connectivity Datastream reaches the source through an IP allowlist, which exposes the database on a public IP address, or through a forward SSH tunnel, which needs a bastion host the client must run; agree one of these with the client's security team or provide a VPN or Interconnect.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/datastream/docs/network-connectivity-options",
        )
        for c in ctx.instances(CDC)
        if c.answers.get("private_connectivity") == "no"
    ]


@rule(id="data.airflow-1-not-supported", severity="high")
def airflow_1_not_supported(ctx):
    return [
        Finding(
            message="The current generation of Google's managed Airflow service (Cloud Composer 3) runs Airflow 2 and Airflow 3 only; plan to migrate the client's Airflow 1 DAGs before they can be scheduled.",
            evidence=o.instance_name,
            source_url=f"{DOCS}/composer/docs/composer-versioning-overview",
        )
        for o in ctx.instances(ORCHESTRATION)
        if o.answers.get("airflow_version") == "1"
    ]


@rule(id="data.looker-standard-user-limit", severity="high")
def looker_standard_user_limit(ctx):
    findings = []
    for bi in ctx.instances(BI):
        raw = bi.answers.get("user_count", "").strip()
        if bi.answers.get("looker_edition") == "standard" and raw.isdigit() and int(raw) > 50:
            findings.append(
                Finding(
                    message=f"The Looker (Google Cloud core) Standard edition is designed for up to 50 internal platform users, but {raw} are expected; choose the Enterprise or Embed edition.",
                    evidence=bi.instance_name,
                    source_url=LOOKER_OVERVIEW,
                )
            )
    return findings


@rule(id="data.looker-standard-no-private-networking", severity="blocker")
def looker_standard_no_private_networking(ctx):
    vpc_sc = ctx.shared("security.vpc_sc") == "yes"
    return [
        Finding(
            message="Private connections and VPC Service Controls are available only in the Looker (Google Cloud core) Enterprise and Embed editions; change the edition or accept a public instance outside the perimeter.",
            evidence=bi.instance_name,
            source_url=LOOKER_OVERVIEW,
        )
        for bi in ctx.instances(BI)
        if bi.answers.get("looker_edition") == "standard" and (vpc_sc or bi.answers.get("network") == "private")
    ]


@rule(id="data.looker-cmek-edition", severity="blocker")
def looker_cmek_edition(ctx):
    if ctx.shared("security.cmek") != "yes":
        return []
    return [
        Finding(
            message="CMEK on Looker (Google Cloud core) requires the Enterprise or Embed edition and can only be enabled when the instance is created; change the edition or drop the CMEK requirement for BI.",
            evidence=bi.instance_name,
            source_url=f"{DOCS}/looker/docs/looker-core-cmek",
        )
        for bi in ctx.instances(BI)
        if bi.answers.get("looker_edition") == "standard"
    ]
