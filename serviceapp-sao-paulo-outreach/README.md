# ServiceApp São Paulo Outreach Agent

Daily lead discovery and approval-based outreach for ServiceApp, focused on service providers in São Paulo, Brazil.

## Privacy and safety
- Contact records are stored in PostgreSQL (Render), **never in this public Git repository**.
- Candidate discovery targets businesses and self-employed service providers using public company sources.
- Personal email addresses are excluded. Generic business inboxes are preferred (e.g. contato@, comercial@, atendimento@).
- WhatsApp numbers are prepared as click-to-chat links only; automated WhatsApp sends are not implemented. A public phone number alone is not consent for marketing.
- Email sends require a human to launch the manual GitHub Actions `Send approved campaign` workflow. The approval email link opens GitHub Actions; the operator must sign in and click `Run workflow`.
- A hard cap of 10 outbound emails per São Paulo calendar day, duplicate prevention, suppression list, and Resend event monitoring are implemented.
- Before sending, the owner must ensure outreach is lawful under applicable rules (including Brazil's LGPD and email-provider policies), confirm a lawful basis, and honor opt-outs promptly. This is not legal advice.
- Avoid scraping websites that disallow it; only use public business contact information and the search provider's terms.

## Setup
Create GitHub repository secrets:
- `TAVILY_API_KEY` — Tavily Search API
- `RESEND_API_KEY` — Resend API key
- `DATABASE_URL` — Render PostgreSQL external connection string (use the external URL, not internal hostname, for GitHub Actions)
- `ADMIN_EMAIL` — inbox receiving daily approval reports
- `EMAIL_FROM` — verified Resend sender, e.g. `ServiceApp <office@serviceapp.mobi>`
- `APP_PLAY_URL` — Google Play listing URL
- `APP_APPLE_URL` — App Store URL (if published; otherwise provide a waitlist/landing URL)
- `GITHUB_REPOSITORY` — automatically supplied by Actions; no need to set manually.

The Render Free Postgres database created for this project expires on **2026-12-28**. Export/migrate data or upgrade before then; free database is temporary. Do not send campaigns until required secrets are set and test email is successful.

## Add repository secrets
In GitHub open **Settings → Secrets and variables → Actions → New repository secret**. Add the following. Never paste passwords or API keys into a chat or commit them into files.

| Secret name | Value |
|---|---|
| `TAVILY_API_KEY` | Tavily API key from its dashboard |
| `RESEND_API_KEY` | Resend API key |
| `DATABASE_URL` | Render Postgres **External Database URL** from the database dashboard |
| `ADMIN_EMAIL` | Suggested approval inbox: `reports@serviceapp.mobi` |
| `EMAIL_FROM` | Verified sender: `ServiceApp <office@serviceapp.mobi>` (confirm sender/domain is verified in Resend) |
| `APP_PLAY_URL` | `https://play.google.com/store/apps/details?id=pl.serviceapp` |
| `APP_APPLE_URL` | Actual App Store URL if published; leave unset until then (temporary info link is shown) |

After setting secrets, open the repository **Actions** tab and ensure Actions are enabled. Run the daily collection workflow manually once to test the discovery + owner email path. Check that the approval report reaches the inbox. Do **not** run the send workflow until the candidate list and legal basis/opt-out are reviewed.

The send workflow is manual: open the daily approval email → click the GitHub Actions link → select **Run workflow** → enter `SEND` in the required confirmation field → click **Run workflow`. No email recipients are sent until that explicit run.

## Daily schedule
GitHub Actions runs at 12:00 UTC (09:00 São Paulo) to discover up to 20 candidates, update the database, and email a proposal for up to 10 eligible contacts. You can run collection manually.

## Approval / sending
Open the approval email and click the GitHub Actions link. In GitHub, choose `Run workflow`. This is a deliberate second click in GitHub; email links cannot securely trigger sends by themselves in this implementation.
The send workflow sends only today's campaign, checks the database, skips duplicates and suppressed addresses, and enforces the daily maximum. It uses Resend and records message IDs.

## Delivery events
A daily sync reads Resend events (delivery, bounce, complaint) and updates suppression. Hard bounces and complaints suppress the contact; soft bounce is marked temporary. Email replies such as "stop" are not automatically parsed: the operator must add those contacts to the suppression list using the CLI/admin database workflow (manual implementation step).

## WhatsApp
The daily proposal includes click-to-chat links with message text only for business numbers where the business publicly offers WhatsApp as a contact method. No automated send/API/WhatsApp account automation is used. Use only in line with WhatsApp Business rules and consent requirements.

## Commands
```
python agent.py collect
python agent.py propose
python agent.py send
python agent.py sync
```
