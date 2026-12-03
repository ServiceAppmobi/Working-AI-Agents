# ServiceApp São Paulo Outreach Agent

Daily discovery for ServiceApp Email Campaign in the 39 municipalities of the Região Metropolitana de São Paulo. Dynamics 365 Dataverse is the system of record. This version is a **draft**: campaign sending and automatic growth are disabled until the safety prerequisites below are implemented and verified.

## CRM storage

Leads are created in the Dynamics Lead entity using native fields (companyname, emailaddress1, telephone1, websiteurl, subject, description) plus custom columns below. Create these columns in the Lead table first; this environment uses publisher prefix `cr841_`. The City field is mapped to the existing logical column `cr841_displayname`; override with `CRM_FIELD_CITY` if needed. Set GitHub secret `CRM_FIELD_PREFIX` to `cr841_` (include trailing underscore).

| Suffix (prefix + suffix) | Type | Purpose |
|---|---|---|
| `cr841_displayname` (special mapping) | Text | City |
| serviceappcategory | Text | Category |
| serviceappsourceurl | Text/URL | Source URL |
| serviceappwhatsapppublic | Yes/No | Public WhatsApp |
| serviceappstatus | Text | new/proposed/sending/sent/failed/suppressed |
| serviceappdiscoveredat | Text | ISO discovery date, campaign filter |
| serviceappconfidence | Decimal | Confidence score |
| serviceappsuppressed | Yes/No | Do not contact |
| serviceappsuppressionreason | Text | Bounce/complaint/opt-out |
| serviceappdeliverystatus | Text | Event state |
| serviceapplastsentat | Text | Send timestamp |
| serviceappresendid | Text | Resend message ID |

## GitHub Actions secrets

Required:
- DATAVERSE_URL — organization/environment URL (e.g. https://org.crm.dynamics.com)
- DATAVERSE_TENANT_ID — Entra tenant ID
- DATAVERSE_CLIENT_ID — Entra app registration ID
- DATAVERSE_CLIENT_SECRET — client secret
- CRM_FIELD_PREFIX — set to `cr841_` for Hexagon DSD Ltd (include trailing underscore)
- CRM_FIELD_CITY — optional override; defaults to `cr841_displayname` in this environment
- TAVILY_API_KEY, RESEND_API_KEY, ADMIN_EMAIL, EMAIL_FROM
- APP_PLAY_URL, APP_APPLE_URL

Entra app must be configured for client-credentials access, created as a Dataverse application user, and assigned a security role permitting Lead create/read/update. Custom columns must exist before running; the agent does not create schema columns automatically.

## Campaign safety and current limitations

- Initial daily targets are at most 20 sends and 22 new discoveries; discovery can return fewer. Search rotates through the 39 municipalities and records only candidates whose search result mentions the municipality. Search snippets and categories require verification, and city is not a verified street address or precise location.
- Email collection currently accepts role-based addresses matching the source domain; candidates without an email can also be saved. It does not collect every personal email. A public email is not consent or a legal basis.
- A human must review the category, contact suitability and document the legal basis in Dynamics before any marketing. The CRM fields, review process and eligibility checks are not yet implemented; no outreach may run until they are.
- `campaign_policy.py` specifies intended limits (each healthy week: round the prior send limit up by 10%; discovery target is send limit plus 10%, rounded up). The policy is **not yet connected to a durable weekly state** and must not be used to claim automatic growth is active.
- Agreed stop thresholds over the preceding seven days: one complaint, two hard bounces or two opt-outs; also stop when data is missing. These are policy targets, **not operational safeguards yet**. Resend's latest-event sync alone does not provide complete historical event counts, bounce type, reliable event timestamps or evidence of complete delivery. Implement persistent, authenticated event ingestion and reconciliation before enabling sending.
- The unsubscribe endpoint requires deployment and shared `UNSUBSCRIBE_SIGNING_SECRET` and Dataverse credentials in the approval web service. It has not been validated against the live CRM. Replies requesting opt-out still require manual handling; deduplication and suppression across all matching CRM records must be verified before sending.
- The daily email report currently shows discoveries and explicitly marks campaign metrics unknown. It is not a delivery/bounce/complaint/opt-out report.
- `send` and `approve-send` are deliberately blocked, regardless of workflow inputs. No automatic outbound is scheduled.
- Review LGPD, the appropriate legal basis and marketing compliance with qualified counsel before outreach. Respect site restrictions and data minimization.

## Schedule

Daily discovery/report is scheduled at 09:00 São Paulo; the legacy event sync runs at 09:30. Sending remains disabled.

## Migration status

The existing Dataverse integration previously confirmed authentication and Lead read access. Verify all required fields and controlled create/update permissions before deploying this draft. The last delivery sync tested on 2026-12-03 returned Resend HTTP 401; sending may work independently, but event access remains unverified.
