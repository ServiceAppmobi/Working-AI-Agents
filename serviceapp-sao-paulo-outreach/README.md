# ServiceApp São Paulo Outreach Agent

Daily lead discovery/review outreach for ServiceApp in São Paulo. Dynamics 365 Dataverse is the sole system of record. The outreach workflows do not use Render Postgres.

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

## Guardrails

- Maximum 20 prospects discovered/day; outbound max 10/day.
- Role-based business emails only; excludes personal mailbox providers and requires email domain to match source website.
- WhatsApp click-to-chat only; no automatic sending.
- Email send is manual: GitHub workflow requires input SEND.
- Resend delivery/bounce/complaint events update CRM; reply-based opt-out is not automatically parsed. Manually set suppression on opt-out replies.
- Review LGPD/legal basis and marketing compliance before sending; not legal advice. Respect site restrictions.

## Schedule

Daily lead collection/report at 09:00 São Paulo; event sync at 09:30. Send campaign manually after review.

## Migration status

The legacy PostgreSQL agent implementation has been removed from this project. The CRM implementation is committed and CI-validated. GitHub Actions has confirmed Entra client-credentials authentication and read access to the Dataverse Lead table. A follow-up metadata check for all 12 custom columns and a controlled create/update test record are still pending. No campaign emails have been sent.
