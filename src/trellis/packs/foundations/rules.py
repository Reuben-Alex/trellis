"""Feasibility rules for the foundations pack. Each platform claim cites the page it was read from (2026-11-16)."""

from trellis.rules import Finding, rule

DOCS = "https://docs.cloud.google.com"
ORG = "foundations.org-hierarchy"
PROJECTS = "foundations.project-factory"
VPC = "foundations.shared-vpc-networking"
HYBRID = "foundations.hybrid-connectivity"
IDENTITY = "foundations.identity-federation"
VPC_SC = "foundations.vpc-service-controls"
LOGGING = "foundations.logging-monitoring"

VPN_TUNNEL_GBPS = 3
LOG_RETENTION_MAX_DAYS = 3650


def _no_organization(ctx):
    return [c for c in ctx.instances(ORG) if c.answers.get("existing_org") == "no"]


def _number(text):
    text = (text or "").strip()
    return int(text) if text.isdigit() else None


@rule(id="foundations.organization-prerequisite", severity="high")
def organization_prerequisite(ctx):
    return [
        Finding(
            message="An organization resource is only available to Google Workspace and Cloud Identity customers and is tied to one domain; the client must create that account and verify its domain before any landing-zone work can start.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/resource-manager/docs/creating-managing-organization",
        )
        for c in _no_organization(ctx)
    ]


@rule(id="foundations.needs-organization", severity="blocker")
def needs_organization(ctx):
    if not _no_organization(ctx):
        return []
    findings = [
        Finding(
            message="Shared VPC connects projects within the same organization; it cannot be set up until the client has an organization.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/vpc/docs/shared-vpc",
        )
        for c in ctx.instances(VPC)
    ]
    if ctx.shared("identity.idp") in ("entra", "other"):
        findings += [
            Finding(
                message="Workforce identity pools are configured at the organization level; sign-in from the client's identity provider cannot be set up until the client has an organization.",
                evidence=c.instance_name,
                source_url=f"{DOCS}/iam/docs/workforce-identity-federation",
            )
            for c in ctx.instances(IDENTITY)
        ]
    return findings


@rule(id="foundations.billing-account-missing", severity="blocker")
def billing_account_missing(ctx):
    return [
        Finding(
            message="Projects must be linked to an active Cloud Billing account before most services can be used; the client must provide a billing account before projects are created.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/billing/docs/how-to/modify-project",
        )
        for c in ctx.instances(PROJECTS)
        if c.answers.get("billing_ready") == "no"
    ]


@rule(id="foundations.vpc-sc-no-dry-run", severity="high")
def vpc_sc_no_dry_run(ctx):
    return [
        Finding(
            message="Enabling VPC Service Controls without testing can break existing applications and cause an outage; agree a dry-run phase before the perimeter is enforced.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/vpc-service-controls/docs/enable",
        )
        for c in ctx.instances(VPC_SC)
        if c.answers.get("dry_run_phase") == "no"
    ]


@rule(id="foundations.vpn-tunnel-bandwidth", severity="medium")
def vpn_tunnel_bandwidth(ctx):
    findings = []
    for c in ctx.instances(HYBRID):
        gbps = _number(c.answers.get("bandwidth_gbps"))
        if c.answers.get("link_type") == "vpn" and gbps is not None and gbps > VPN_TUNNEL_GBPS:
            findings.append(
                Finding(
                    message=f"A Cloud VPN tunnel carries 250,000 packets per second, roughly 1 to 3 Gbps, and the limit cannot be raised; {gbps} Gbps needs several tunnels or an Interconnect.",
                    evidence=c.instance_name,
                    source_url=f"{DOCS}/network-connectivity/docs/vpn/quotas",
                )
            )
    return findings


@rule(id="foundations.dedicated-interconnect-colocation", severity="medium")
def dedicated_interconnect_colocation(ctx):
    return [
        Finding(
            message="Dedicated Interconnect requires the client's network to physically meet Google's network in a colocation facility, on 10-Gbps or 100-Gbps circuits; confirm the client has that presence or use Partner Interconnect.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/network-connectivity/docs/interconnect/concepts/dedicated-overview",
        )
        for c in ctx.instances(HYBRID)
        if c.answers.get("link_type") == "interconnect" and c.answers.get("interconnect_type") == "dedicated"
    ]


@rule(id="foundations.log-retention-max", severity="medium")
def log_retention_max(ctx):
    findings = []
    for c in ctx.instances(LOGGING):
        days = _number(c.answers.get("retention_days"))
        if days is not None and days > LOG_RETENTION_MAX_DAYS:
            findings.append(
                Finding(
                    message=f"A log bucket retains logs for at most {LOG_RETENTION_MAX_DAYS} days; retaining them for {days} days needs an export to Cloud Storage or BigQuery as well.",
                    evidence=c.instance_name,
                    source_url=f"{DOCS}/logging/docs/buckets",
                )
            )
    return findings


@rule(id="foundations.cmek-log-bucket-global", severity="blocker")
def cmek_log_bucket_global(ctx):
    if ctx.shared("security.cmek") != "yes":
        return []
    return [
        Finding(
            message="CMEK cannot be enabled for log buckets in the global location, and cannot be added after a bucket is created; make the central log bucket regional.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/logging/docs/routing/managed-encryption-storage",
        )
        for c in ctx.instances(LOGGING)
        if c.answers.get("log_bucket_location") == "global"
    ]
