# ServiceApp Growth Manager — São Paulo

A lightweight orchestration layer that reuses the existing ServiceApp marketing agents instead of duplicating them.

## What it does

- Runs daily at 10:15 São Paulo time through GitHub Actions.
- Checks out the existing Social-Media-Bot, Social-Groups-Bot and Comment-to-DM-Bot repositories.
- Reuses their PT-BR scripts, service categories, local campaign links and download configuration.
- Produces one consolidated daily campaign brief as a GitHub Issue.
- Rotates the service category and São Paulo neighborhood angle.
- Includes customer and provider post drafts, two short Reel scripts, campaign links, and a manual checklist.
- Updates the same day's issue on a rerun instead of creating duplicates.

## What it deliberately does not do

- Does not require Meta Developers, Instagram/Facebook API credentials, or AWS access.
- Does not automatically publish, comment, send Instagram/Facebook DMs, WhatsApp messages or marketing emails.
- Does not start a second Social-Groups-Bot scan or duplicate the Dataverse outreach agent.
- Does not spend money or launch paid campaigns.

Publishing remains a manual action through the ordinary account interface. The report is designed to give the owner a daily, ready-to-review package and point to the existing agent outputs.

## Existing components reused

- ServiceAppmobi/Social-Media-Bot: Reels scripts, PT-BR community profile, service/city campaign definitions.
- ServiceAppmobi/Social-Groups-Bot: public social listening and lead notifications (its own schedule remains unchanged).
- ServiceAppmobi/Comment-to-DM-Bot: download page, QR generator, PT-BR keyword rules and Click-to-WhatsApp page.
- Working-AI-Agents/serviceapp-sao-paulo-outreach: separate business/provider prospecting with Dataverse CRM and explicit owner approval.

## Schedule and access

The workflow uses public repository checkouts and the built-in GitHub Actions token to create/update an issue in this repository. No third-party developer account or API key is required.

The generated brief flags that the WhatsApp number in Comment-to-DM-Bot is configured with country calling code +34. Verify whether this is intentional before using it in Brazilian campaigns.

## Run manually

GitHub → Working-AI-Agents → Actions → ServiceApp Growth Manager — São Paulo → Run workflow.

## Important

A generated draft is not a published post. The workflow reports preparation, not reach, installs or registrations. Real performance measurement still requires reliable campaign analytics and install/registration events.
