"""Feasibility rules for the agentic pack. Each platform claim cites the page it was read from (2026-11-10)."""

from trellis.rules import Finding, rule

DOCS = "https://docs.cloud.google.com/gemini/enterprise/docs"
AGENT = "agentic.adk-agent"
RUNTIME = "agentic.adk-agent-runtime"
REGISTRATION = "agentic.ge-agent-registration"
CONNECTOR = "agentic.ge-connector"


def _agents(ctx):
    return [c for c in ctx.manifest.components if c.catalogue_id.startswith(AGENT)]


@rule(id="agentic.cmek-global", severity="blocker")
def cmek_global(ctx):
    if ctx.shared("security.cmek") == "yes" and ctx.shared("ge.location") == "global":
        return [
            Finding(
                message="CMEK is not available in the global location; choose the us or eu multi-region or drop the CMEK requirement.",
                evidence="ge.location=global",
                source_url=f"{DOCS}/cmek",
            )
        ]
    return []


@rule(id="agentic.residency-search-grounding", severity="blocker")
def residency_search_grounding(ctx):
    if ctx.shared("security.data_residency") in (None, "none"):
        return []
    return [
        Finding(
            message="Data residency guarantees do not apply when Grounding with Google Search is on; turn grounding off or relax the residency requirement.",
            evidence=a.instance_name,
            source_url=f"{DOCS}/compliance-security-controls",
        )
        for a in _agents(ctx)
        if a.answers.get("google_search_grounding") == "yes"
    ]


@rule(id="agentic.m365-ingestion-needs-entra-wif", severity="blocker")
def m365_ingestion_needs_entra(ctx):
    if ctx.shared("identity.idp") in (None, "entra"):
        return []
    return [
        Finding(
            message="Ingesting SharePoint content requires Entra ID through Workforce Identity Federation; switch the identity provider to Entra or use federated search.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/configure-identity-provider",
        )
        for c in ctx.instances(f"{CONNECTOR}.sharepoint")
        if c.answers.get("mode") == "ingestion"
    ]


@rule(id="agentic.workspace-needs-google-identity", severity="blocker")
def workspace_needs_google_identity(ctx):
    if ctx.shared("identity.idp") in (None, "google"):
        return []
    return [
        Finding(
            message="Google Workspace sources require Google Identity as the identity provider; each location supports one provider type.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/configure-identity-provider",
        )
        for c in ctx.instances(f"{CONNECTOR}.drive")
    ]


@rule(id="agentic.frontline-agent-registration", severity="high")
def frontline_agent_registration(ctx):
    if ctx.shared("ge.edition") != "frontline":
        return []
    return [
        Finding(
            message="Frontline licences carry no agent-registration quota; registration must be done under Standard or Plus licences.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/register-and-manage-an-adk-agent",
        )
        for c in ctx.instances(REGISTRATION)
    ]


@rule(id="agentic.connector-location", severity="blocker")
def connector_location(ctx):
    if ctx.shared("ge.location") != "other":
        return []
    return [
        Finding(
            message="Gemini Enterprise connectors run only in the global, us and eu locations; pick one of those or request allowlisting for an in-country region.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/locations",
        )
        for c in ctx.instances(CONNECTOR)
    ]


@rule(id="agentic.vpc-sc-existing-data-stores", severity="high")
def vpc_sc_existing_data_stores(ctx):
    if ctx.shared("security.vpc_sc") == "yes" and ctx.shared("ge.existing_data_stores") == "yes":
        return [
            Finding(
                message="Data stores created before a VPC Service Controls perimeter must be deleted and recreated inside it; plan for re-ingestion.",
                evidence="ge.existing_data_stores=yes",
                source_url=f"{DOCS}/use-vpc-service-controls",
            )
        ]
    return []


@rule(id="agentic.agent-runtime-quota", severity="medium")
def agent_runtime_quota(ctx):
    findings = []
    for a in ctx.instances(RUNTIME):
        raw = a.answers.get("expected_qpm", "").strip()
        if raw.isdigit() and int(raw) > 90:
            findings.append(
                Finding(
                    message=f"Expected load of {raw} queries per minute exceeds the default Agent Runtime quota of 90 per project per region; request a quota increase early.",
                    evidence=a.instance_name,
                    source_url="https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/agent-quotas",
                )
            )
    return findings


@rule(id="agentic.region-mismatch", severity="blocker")
def region_mismatch(ctx):
    required = {"us": "us-", "eu": "europe-"}.get(ctx.shared("ge.location") or "")
    if required is None:
        return []
    findings = []
    for reg in ctx.instances(REGISTRATION):
        agent = ctx.manifest.component(reg.answers.get("agent", ""))
        if agent is None or agent.catalogue_id != RUNTIME:
            continue
        region = agent.answers.get("region", "")
        if region and not region.startswith(required):
            findings.append(
                Finding(
                    message=f"Agent '{agent.instance_name}' runs in {region}, but a Gemini Enterprise app in the {ctx.shared('ge.location')} location can only register agents in {required}* regions.",
                    evidence=reg.instance_name,
                    source_url=f"{DOCS}/register-and-manage-an-adk-agent",
                )
            )
    return findings


@rule(id="agentic.registration-target-missing", severity="blocker")
def registration_target_missing(ctx):
    agent_names = {a.instance_name for a in _agents(ctx)}
    candidates = ctx.instances(REGISTRATION) + ctx.instances("agentic.tool") + ctx.instances("agentic.integration-connector")
    return [
        Finding(
            message=f"'{c.answers['agent']}' is not an agent in this engagement; point this component at an existing agent instance.",
            evidence=c.instance_name,
        )
        for c in candidates
        if c.answers.get("agent") and c.answers["agent"] not in agent_names
    ]


@rule(id="agentic.custom-mcp-policy", severity="medium")
def custom_mcp_policy(ctx):
    if ctx.shared("ge.custom_mcp_policy_confirmed") == "yes":
        return []
    return [
        Finding(
            message="Custom MCP connectors are disabled by an organization policy by default; the client must lift it and allowlist egress domains.",
            evidence=c.instance_name,
            source_url=f"{DOCS}/connectors/custom-mcp-server/import-govern-mcp-server-agent-registry",
        )
        for c in ctx.instances(f"{CONNECTOR}.custom-mcp")
    ]
