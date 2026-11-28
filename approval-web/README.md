# ServiceApp campaign approval web service

Deploy this directory as a Python web service on Render from the repository root.

Build: `pip install -r approval-web/requirements.txt`
Start: `cd approval-web && gunicorn -w 2 -b 0.0.0.0:$PORT app:app`

Required environment variables: `GITHUB_REPOSITORY` (default set in app), `GITHUB_DISPATCH_TOKEN` (fine-grained token with Actions: write), `APPROVAL_SIGNING_SECRET` (same value as GitHub Actions secret used to sign email tokens).

The GET route only renders a confirmation page. Actions occur only on a user POST, so link-preview scanners cannot approve/reject campaigns. Tokens expire after 72 hours and contain campaign lead IDs and decision.
