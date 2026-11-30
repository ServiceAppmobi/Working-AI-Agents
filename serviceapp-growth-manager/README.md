# ServiceApp Growth Readiness Monitor — São Paulo

This workflow fills a gap in the existing marketing setup: it audits the acquisition funnel rather than duplicating content creation, social listening or provider prospecting.

## Daily tasks

- Runs daily at 10:15 São Paulo time.
- Reuses the existing 20-city / 5-service campaign definitions.
- Checks all 100 Brazil landing-page URLs for HTTP availability, ServiceApp branding and a working Google Play CTA.
- Checks that city/service slugs agree between the existing traffic generator and landing-page generator.
- Checks the main ServiceApp, Google Play and App Store destinations.
- Prepares distinct UTM links for Instagram bio, Reels, Facebook groups, WhatsApp referrals and offline QR campaigns.
- Detects whether Google Analytics / gtag appears on a sample of landing pages.
- Creates or updates one daily GitHub Issue with results and failed URLs.

## What it does not duplicate

- Social-Media-Bot owns content drafts, Reels scripts, traffic/campaign assets and referral prompts.
- Social-Groups-Bot owns the existing four-hour public-mention scan and landing-page generator/hosting.
- Comment-to-DM-Bot owns download, QR and Click-to-WhatsApp assets.
- Working-AI-Agents/serviceapp-sao-paulo-outreach owns business/provider discovery and CRM workflows.

## No developer account required

The monitor uses public GitHub source checkouts and ordinary HTTP requests. It does not require Meta Developers, Instagram/Facebook API credentials, AWS access, or access to the app backend.

## UTM attribution limitation

UTM links label traffic sources, but they only become measurable in analytics if the landing pages send events to a configured analytics property. The daily report checks for common Google Analytics / gtag markers; it does not claim that GA4 is configured or that conversions are being tracked.

## Safety and scope

No posts, comments, DMs, WhatsApp messages, emails or paid ads are sent. The report measures page availability and configuration only, not reach, installs, registrations or conversions.

## Run manually

GitHub → Working-AI-Agents → Actions → ServiceApp Growth Manager — São Paulo → Run workflow.
