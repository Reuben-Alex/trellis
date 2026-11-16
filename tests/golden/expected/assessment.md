# Assessment: acme / assistant

## Summary

Drafted by the model. [assessment-summary]

## Risks

| Severity | Rule | Finding | Evidence | Source | Acknowledged |
|---|---|---|---|---|---|
| high | foundations.organization-prerequisite | An organization resource is only available to Google Workspace and Cloud Identity customers and is tied to one domain; the client must create that account and verify its domain before any landing-zone work can start. | lz | https://docs.cloud.google.com/resource-manager/docs/creating-managing-organization | no |

## Proposed components

| Instance | Component | Route | Stage | Requirements |
|---|---|---|---|---|
| helpdesk | ADK agent on Agent Runtime | none | ga (checked 2026-11-10) | R-001 |
| sp | Gemini Enterprise SharePoint Online connector | ge-native | ga (checked 2026-11-10) | R-002 |
| bq | BigQuery tools (Google-managed MCP) | gcp-mcp | ga (checked 2026-11-10) | R-003 |
| ge | Gemini Enterprise app | none | ga (checked 2026-11-10) | R-004 |
| lz | Organization and folder hierarchy | none | ga (checked 2026-11-17) | R-005 |
| reg | Agent registration in Gemini Enterprise | none | ga (checked 2026-11-10) | R-001, R-004 |

## Unmapped requirements

None.

## Open assumptions

None.
