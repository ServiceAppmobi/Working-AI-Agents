# ServiceApp Property Management — Latin America Lead Agent

Product landing page: https://serviceapp.mobi/

## Coverage
Brazil, Chile, Colombia, Peru, Argentina and Uruguay. Search terms are localized for condominium/property administrators.

## Daily procedure
- Runs daily at 10:00 São Paulo time (13:00 UTC).
- Finds up to 20 new business prospects per day across all six countries combined.
- Searches public business websites and extracts role-based company email addresses only when the email domain matches the website domain.
- Stores prospects in Dynamics 365 Dataverse Lead with subject "ServiceApp Property Management LATAM".
- Sends a daily report only to the owner email. The report links directly to https://serviceapp.mobi/.
- No emails, WhatsApp messages or other outreach are sent to prospects automatically.

## Reused GitHub Actions secrets
DATAVERSE_URL, DATAVERSE_TENANT_ID, DATAVERSE_CLIENT_ID, DATAVERSE_CLIENT_SECRET, CRM_FIELD_PREFIX, TAVILY_API_KEY, RESEND_API_KEY, ADMIN_EMAIL, EMAIL_FROM.

Uses existing ServiceApp custom Lead columns; does not create or alter Dataverse schema.

## Guardrails
- Daily cap: 20 new records total across all six countries, not 20 per country.
- Deduplicates by email against existing Lead records.
- Excludes personal mailbox domains and social-media domains.
- No automatic prospect contact. Leads are research candidates, not verified buyers.
- Verify fit, contact basis and local marketing/privacy requirements before outreach.
