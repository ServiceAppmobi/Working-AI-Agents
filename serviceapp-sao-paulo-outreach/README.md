# ServiceApp São Paulo Outreach Agent

Daily discovery for ServiceApp Email Campaign in the 39 municipalities of the Região Metropolitana de São Paulo. Dynamics 365 Dataverse is the system of record. The scheduled workflow collects leads, sends eligible campaign emails, and emails a private report to the owner.

## CRM storage

Leads are created in the Dynamics Lead entity using native fields (companyname, emailaddress1, telephone1, websiteurl, subject, description) plus custom columns below. The agent classifies São Paulo numbers using the Brazilian numbering plan: an 11-digit national number with a 9 as the first subscriber digit is mobile. Mobile numbers are written to both `telephone1` and the native Dynamics `mobilephone` field; 10-digit landlines remain in `telephone1` only. The CRM preflight (`test_crm`) verifies both native phone fields exist before the workflow proceeds. Create these columns in the Lead table first; this environment uses publisher prefix `cr841_`. The City field is mapped to the existing logical column `cr841_displayname`; override with `CRM_FIELD_CITY` if needed. Set GitHub secret `CRM_FIELD_PREFIX` to `cr841_` (include trailing underscore).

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
- TAVILY_API_KEY, RESEND_API_KEY, ADMIN_EMAIL, EMAIL_FROM — EMAIL_FROM is a required secret; there is no code default sender. For the next 2-3 days, until `mobile.serviceapp.mobi` is authenticated in Resend (SPF/DKIM), keep the previous, verified sender address in the EMAIL_FROM secret. Once `mobile.serviceapp.mobi` is authenticated in Resend, set EMAIL_FROM to `ServiceApp <info@mobile.serviceapp.mobi>`.
- APP_PLAY_URL, APP_APPLE_URL
- SEND_TIME_BUDGET_SECONDS — optional soft budget for pre-send verification plus sending in one run (default 720). Twenty sends at the fixed 60-second delay need about 19 minutes of delays alone, so the full 20/day cap in one run also needs workflow `timeout-minutes` above that (collect+send+report: 45; send-only: 30) and a matching budget (for example 1800 / 1500). Without that, contacts beyond the budget are deferred untouched to the next run instead of the job being cancelled mid-send.

Resend rejections are logged with the provider error name and message plus the sender domain (never the API key). Provider-level rejections (HTTP 401/403/429 — bad or restricted key, unverified sender domain, quota) abort the run after the first attempt and leave the contact as `new` for retry; they do not mark the batch `failed`. Contacts left `failed` by earlier provider errors are retried before new contacts (unknown-delivery rows excluded).

Entra app must be configured for client-credentials access, created as a Dataverse application user, and assigned a security role permitting Lead create/read/update. Custom columns must exist before running; the agent does not create schema columns automatically.

## Campaign behavior and current limitations

- The daily send cap is a deliverability warmup ramp: 5 sends/day initially, increasing by 5 after each completed healthy week, up to 20/day. Discovery target is 22 new contacts with all three required fields: name, Brazilian phone number, and a valid email address. Search rotates through the 39 municipalities and records only candidates whose search result mentions the municipality. The target can be lower if public search results do not expose enough complete records.
- Collection rejects candidates missing any required field and reads Tavily's extracted page text as well as its search snippet, including directory results where the email domain differs from the source website. Long source-page URLs are retained: the CRM URL fields store the origin when a path exceeds their 100-character limit, while the exact source URL remains in the lead description and report. Both business-domain and personal email addresses are accepted. The report's city is the municipality found in the search result, not a verified street address or precise location.
- Invalid source URLs, URLs too long to preserve safely, and incomplete or duplicate results are skipped without stopping the remaining search. The collection log reports aggregate rejection and search-failure counts; if every search fails, the workflow fails visibly rather than reporting a successful collection.
- If the target is not met after searching each municipality once, a second pass uses different service queries, stopping as soon as the target is reached. This can use up to 78 Tavily searches per run and does not guarantee enough complete, new contacts.
- The daily workflow sends the prepared campaign to CRM contacts in `new` status with a complete name/email/phone and no suppression flag. It sends at most 20 emails per day (a hard cap that does not increase over time), records the Resend message ID and status in Dynamics, and uses a stable idempotency key per contact. Service category recognition is not an additional send requirement.
- The email includes a `mailto:` unsubscribe link and header; incoming requests must currently be handled manually and the matching contact marked suppressed in Dynamics. The signed unsubscribe endpoint is not wired into this campaign.
- The send cap follows the healthy-week ramp (5, 10, 15, then 20/day maximum); the discovery target stays fixed at 22 complete contacts/day. A week is healthy only when all recorded sends in that week are delivered and none are suppressed.
- Resend's latest-event sync alone does not provide complete historical event counts, reliable event timestamps or evidence of complete delivery. Bounces are classified from the event payload when Resend provides type/subtype/message; a bounce with no evidence is treated as permanent so a possibly dead address is not mailed again. A `sent` status means the provider accepted the send request; it does not prove delivery.
- The daily email report shows today's new CRM contacts, all-time campaign totals, the full campaign contact list, recorded sends and the last delivery status stored in Dynamics. Missing delivery information is marked unknown, not zero. This is not a complete bounce/complaint/opt-out event report.
- Search results and contact categories are not independently verified. Respect site restrictions and data minimization.

## Email verification and suppression

Before every campaign send, each candidate address is verified
(`email_verification.py`) so sends are not wasted on dead or full
mailboxes and domain quality is protected:

1. **Syntax** — strict address validation.
2. **MX** — recipient domain MX records via DNS-over-HTTPS
   (dns.google), cached in-process for the run. No MX (including a
   null MX) rejects the address; a failed DNS lookup only skips it
   for this run.
3. **SMTP probe** — `EHLO` + `MAIL FROM` + `RCPT TO` against the best
   MX host, then `RSET`/`QUIT`; no message is sent. A second `RCPT`
   with a random local part detects catch-all domains. Definitive
   answers (user unknown, mailbox full) reject the address.
   Timeouts are short (`EMAIL_SMTP_TIMEOUT`, default 5s, at most two
   MX hosts) and results are cached per run.
4. **Suppression list** — before sending, the address is checked
   against every CRM campaign contact, not just its own row. Hard
   bounce, mailbox full, user unknown, complaint and Resend
   `suppressed` events, plus definitive pre-send verification
   failures, mark the contact suppressed permanently: it never
   receives mail again.
5. **Soft bounces** — transient bounces pause the contact (3 days,
   then 7 days) and allow at most 3 attempts in total; after that it
   is suppressed permanently. State is encoded in the existing
   `suppressionreason` column (`soft_bounce:count=N;next_retry=DATE;...`),
   so no new CRM columns are needed, and retries use a fresh Resend
   idempotency key. Re-running the status sync does not double-count
   the same bounce.

Role addresses (`info@`, `contato@`, ...) and catch-all domains are
flagged with lower confidence, not rejected. Personal addresses
(Gmail etc.) are welcome and never rejected for being personal —
ServiceApp targets small entrepreneurs and private individuals — and
there is no requirement that the email domain match the source
website. Verification confidence is written to the CRM confidence
column when a send starts.

**GitHub Actions limitation:** hosted runners often cannot open
outbound TCP port 25, and large providers (Gmail, Outlook, Yahoo)
frequently refuse or greylist RCPT probes. Every such case is
`unverified`: the address stays sendable with lower confidence and is
never rejected on probe failure alone. The probe therefore catches
dead/full mailboxes where the network allows it, while syntax, MX and
the suppression list work everywhere. Set `EMAIL_SMTP_PROBE=0` to
disable probing; `EMAIL_PROBE_FROM` / `EMAIL_PROBE_HELO` override the
probe identity.

The send log reports contacts rejected before send by reason and the
verification outcome counts; the sync log and the daily report show
suppressed, pre-send-rejected (by reason), soft-bounce-paused and
bounced counts plus the bounce rate.

## Schedule

Daily discovery, sending and owner report are scheduled at 09:00 São Paulo; the legacy event sync runs at 09:30. A watchdog scheduled for 09:45 checks whether a full campaign has completed or is still running that day, and starts it if neither is true. Report-only runs do not count as a full campaign. Both schedules depend on GitHub Actions and may be delayed or missed; check Actions if a report does not arrive.

## Hosting-free email dashboard and complete owner report

The owner's daily HTML email is the dashboard. It runs in the existing GitHub Actions workflow and requires no Render service, web server, dashboard password or additional hosting subscription. Existing search, email and GitHub Actions usage may still be billable under their respective plans. No public page or repository artifact contains the contact list.

The report uses a campaign-filtered, paginated Dynamics query. Counts include only Lead records with subject `ServiceApp São Paulo prospect`. "New today" means discovered/saved today according to the CRM discovery date, not raw search hits or contacts added during the most recent workflow run. Totals include all pages, not only the first 100 contacts.

The report includes names, emails, phones, cities, categories, discovery dates, CRM send status/timestamps, last stored delivery status, public source links and links to inspect actual sent messages when a Resend ID is recorded. "Recorded sent" is based on a recorded Resend message ID or CRM status `sent`, not verified delivery; timestamps alone do not count as sent. Provider status shown in the contact list can be stale.

"View email in Resend" opens the recorded message in the Resend dashboard and requires your Resend login and access to the sending team. The message ID is also displayed for lookup. The report does not reconstruct, fetch or verify the stored message, and a message may no longer be available in Resend. Contacts without a message ID have no email-view link; an attempted-send timestamp alone is not proof of sending.

The full report is sent only to `ADMIN_EMAIL`, both in the email body and as a self-contained `.html` attachment that can be saved and opened locally if the mailbox clips long emails. It contains contact data, so use an authorized private mailbox. To send a report without repeating discovery or sending prospect emails, manually run `serviceapp-sp-collect.yml` with `report_only=true`, or run `python serviceapp-sao-paulo-outreach/agent_crm.py propose` with the report environment configured.

The report and campaign preview do not need a web server or `APPROVAL_BASE_URL`. Approval buttons and the hosted unsubscribe endpoint have been retired. Handle mailto unsubscribe requests manually and mark the corresponding CRM contacts suppressed. Stopping an existing Render service is a separate manual step; previously issued hosted links will stop working when that service is shut down.

## Migration status

The existing Dataverse integration previously confirmed authentication and Lead read access. Verify all required fields and controlled create/update permissions before deploying this draft. The last delivery sync tested on 2026-12-03 returned Resend HTTP 401; sending may work independently, but event access remains unverified.


### Resend engagement tracking

The CRM sync stores Resend's actual latest event as sent, delivered, opened, or clicked; engagement is monotonic, so a later lower-level event cannot downgrade an opened/clicked contact. Hard bounces, complaints, and suppression remain higher priority and retain the existing permanent/soft-bounce handling.

Open and click tracking are domain-level settings in Resend, not per-message fields in POST /emails. Confirm open_tracking and click_tracking are enabled for the exact sending domain in Resend → Domains → Configuration. Do not change these settings through the agent: the domain may also be used for other email types. Open tracking is approximate because privacy features and image blocking can prevent or proxy the tracking pixel; clicks require click tracking to be enabled. The current agent sync reads Resend's latest event only, not a complete historical event stream.

## Learning loop (added 24 Dec 2026)

The agent learns deterministically from its own CRM outcomes — no AI calls
and no new service. State stays in the existing Dataverse campaign contacts:
source URL, category, discovery date, send timestamp, Resend id and last
delivery status were already persisted per contact, and the collector now
also records the discovery query template in the contact description.

On every collect/send/report run, `learning_loop.py` derives rolling 7-day
and 28-day baselines (found, verified, sent, delivered, opened, clicked,
bounced, complained) overall and per source host, discovery query and
category. Replies are reported as explicitly unavailable: Resend's
`last_event` has no reply event and no inbound mailbox is connected.

Safe adaptation, all bounded and logged to the learning journal
(`LEARNING_JOURNAL {...}` lines in the run log, embedded in the daily
report, and emailed to the owner weekly on Mondays 09:00 São Paulo by
`serviceapp-sp-learning-weekly.yml`; `agent_crm.py learning-report` prints
it without sending anything):

- Source/query/category weights in [0.25, 2.0] from 28-day yield; zero
  verified yield downweights to the floor, converting segments upweight,
  insufficient evidence (<3 found and <3 sent) stays at 1.0. Downweighted
  queries/categories keep an exploration slot (1 in 5) so recovery is
  noticed. Every weight change is journalled with its reason and numbers.
- Verification tightens with the recent bounce rate: tier 1 at >=5%
  bounces (min 10 sends in 7d/28d) holds unverified role addresses;
  tier 2 at >=10% also holds unverified company addresses and role
  addresses. Holds are not suppressions — the contact stays `new` and is
  reconsidered when the rate recovers. Personal addresses (Gmail etc.)
  are never held or rejected for being personal.
- Guardrails unchanged or stricter: warmup cap 5/day, hard cap 20/day
  (learning can never raise it), pause on any complaint in 7 days or
  >20% bounces with >=20 sends in 7 days, suppressed/bounced/complained
  addresses never mailed, duplicate emails in a batch sent once,
  `List-Unsubscribe` header on every prospect email, and a minimum
  60-second spacing between sends (90s/120s at verification tier 1/2)
  that environment variables cannot lower. Sender (`EMAIL_FROM`) is
  unchanged.
