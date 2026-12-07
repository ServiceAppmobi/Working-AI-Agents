# ServiceApp São Paulo Outreach Agent

Daily discovery for ServiceApp Email Campaign in the 39 municipalities of the Região Metropolitana de São Paulo. Dynamics 365 Dataverse is the system of record. The scheduled workflow collects leads, sends eligible campaign emails, and emails a private report to the owner.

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

## Campaign behavior and current limitations

- The initial daily targets are 20 sends and 22 new contacts with all three required fields: name, Brazilian phone number, and a valid email address. Search rotates through the 39 municipalities and records only candidates whose search result mentions the municipality. The target can be lower if public search results do not expose enough complete records.
- Collection rejects candidates missing any required field and reads Tavily's extracted page text as well as its search snippet, including directory results where the email domain differs from the source website. Long source-page URLs are retained: the CRM URL fields store the origin when a path exceeds their 100-character limit, while the exact source URL remains in the lead description and report. Both business-domain and personal email addresses are accepted. The report's city is the municipality found in the search result, not a verified street address or precise location.
- Invalid source URLs, URLs too long to preserve safely, and incomplete or duplicate results are skipped without stopping the remaining search. The collection log reports aggregate rejection and search-failure counts; if every search fails, the workflow fails visibly rather than reporting a successful collection.
- If the target is not met after searching each municipality once, a second pass uses different service queries, stopping as soon as the target is reached. This can use up to 78 Tavily searches per run and does not guarantee enough complete, new contacts.
- The daily workflow sends the prepared campaign to CRM contacts in `new` status with a complete name/email/phone and no suppression flag. It sends at most 20 during the initial phase, records the Resend message ID and status in Dynamics, and uses a stable idempotency key per contact. Service category recognition is not an additional send requirement.
- The email includes a `mailto:` unsubscribe link and header; incoming requests must currently be handled manually and the matching contact marked suppressed in Dynamics. The signed unsubscribe endpoint is not wired into this campaign.
- After each complete seven-day campaign week in which at least one sent email is confirmed delivered and every email in that week has complete delivery evidence, the next week's send cap grows by 10%, rounded up; the discovery target remains 10% above the send cap. Weekly counts are derived from Dynamics send timestamps and delivery statuses, so the increase stays at the current cap if delivery events are missing or a week is not healthy. Ramp tracking starts on 2026-12-03.
- Resend's latest-event sync alone does not provide complete historical event counts, bounce type, reliable event timestamps or evidence of complete delivery. A `sent` status means the provider accepted the send request; it does not prove delivery.
- The daily email report shows today's new CRM contacts, all-time campaign totals, the full campaign contact list, recorded sends and the last delivery status stored in Dynamics. Missing delivery information is marked unknown, not zero. This is not a complete bounce/complaint/opt-out event report.
- Search results and contact categories are not independently verified. Respect site restrictions and data minimization.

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
