# ServiceApp Acquisition Engines

These scripts extend the existing Growth Manager without replacing Social-Media-Bot, Social-Groups-Bot, Comment-to-DM-Bot or the São Paulo Outreach Agent.

## Influencer and Partner Finder
- Weekly public-web research through the existing Tavily provider.
- Separate candidate categories for local creators and strategic business partners.
- Deduplicated source URLs, CSV export and Markdown report.
- No scraping of private profiles, no personal contact harvesting, no outreach and no automatic CRM writes.
- Requires repository Actions secret TAVILY_API_KEY.

## ServiceApp Docs landing page
- Relevant provider, creator and partner campaigns may recommend https://docs.serviceapp.mobi/ when the audience needs to prepare quotes, warranties or service manuals for customers.
- Present Docs as a document-creation tool for service professionals, not as the consumer marketplace for finding a provider.
- Keep the main ServiceApp app CTA for consumers seeking a provider. Do not insert Docs into unrelated posts, use repetitive unsolicited replies, or imply legal compliance; users should review local requirements.

## UTM and conversion reporting
- Daily GA4 Data API report for sessions/users/key events by source, medium and campaign, plus event counts.
- Requires GA4_PROPERTY_ID and GA4_SERVICE_ACCOUNT_JSON repository secrets.
- Grant the service account Viewer access to the GA4 property and enable Google Analytics Data API.
- Configure key events such as sign_up, provider_registered and request_created only after verifying that the web/app actually emits them.

## Attribution limitations
UTM parameters label incoming web sessions; they do not prove Google Play installs or app registrations. To measure install-to-registration and person-level referrals, the Android app must capture the incoming campaign/referrer on first launch, send a privacy-safe event to the backend or Firebase Analytics, and the backend must reconcile the event with verified registration. This repository does not have confirmed access to that app/backend event pipeline, so it does not fabricate conversion numbers or CAC.

## Review and safety
Finder results are research candidates, not endorsements. Review source pages and eligibility before contacting anyone. Scripts do not send email, DMs, WhatsApp messages or ads.
