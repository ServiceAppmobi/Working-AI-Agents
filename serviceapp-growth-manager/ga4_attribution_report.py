#!/usr/bin/env python3
"""Create a GA4 acquisition and key-event report for ServiceApp.

Requires GA4 Data API access. This reports measured website/app property events;
it does not infer Play Store installs or registrations that were never instrumented.
"""
from __future__ import annotations
import json, os, sys
from datetime import date, timedelta
from pathlib import Path

def main() -> int:
    output = Path(os.getenv("ATTRIBUTION_REPORT", "serviceapp-attribution.md"))
    property_id = os.getenv("GA4_PROPERTY_ID", "").strip()
    raw_credentials = os.getenv("GA4_SERVICE_ACCOUNT_JSON", "").strip()
    if not property_id or not raw_credentials:
        output.write_text(
            "# ServiceApp attribution report\n\n"
            "## Configuration required\n"
            "- Set GA4_PROPERTY_ID and GA4_SERVICE_ACCOUNT_JSON as GitHub Actions secrets.\n"
            "- Grant the service account Viewer access to the GA4 property and enable the Google Analytics Data API.\n"
            "- Ensure landing pages and the Android app send the events you want to measure.\n"
            "- No install, registration or referral conversion totals are asserted in this report.\n",
            encoding="utf-8")
        print("GA4 credentials missing; wrote configuration checklist.")
        return 0
    try:
        from google.analytics.data_v1beta import BetaAnalyticsDataClient
        from google.analytics.data_v1beta.types import DateRange, Dimension, Metric, RunReportRequest
        from google.oauth2 import service_account
        info = json.loads(raw_credentials)
        credentials = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/analytics.readonly"])
        client = BetaAnalyticsDataClient(credentials=credentials)
        start = (date.today() - timedelta(days=7)).isoformat()
        end = (date.today() - timedelta(days=1)).isoformat()
        source_request = RunReportRequest(
            property=f"properties/{property_id}",
            date_ranges=[DateRange(start_date=start, end_date=end)],
            dimensions=[Dimension(name="sessionSourceMedium"), Dimension(name="sessionCampaignName")],
            metrics=[Metric(name="sessions"), Metric(name="totalUsers"), Metric(name="keyEvents")],
            limit=100,
        )
        event_request = RunReportRequest(
            property=f"properties/{property_id}",
            date_ranges=[DateRange(start_date=start, end_date=end)],
            dimensions=[Dimension(name="eventName")],
            metrics=[Metric(name="eventCount"), Metric(name="totalUsers")],
            limit=100,
        )
        sources = client.run_report(source_request)
        events = client.run_report(event_request)
        lines = ["# ServiceApp GA4 acquisition report", "", f"Period: {start} to {end}", "",
                 "## Sessions by source / medium / campaign", "",
                 "| Source / medium | Campaign | Sessions | Users | Key events |",
                 "|---|---|---:|---:|---:|"]
        for row in sources.rows:
            d, m = row.dimension_values, row.metric_values
            lines.append(f"| {d[0].value} | {d[1].value} | {m[0].value} | {m[1].value} | {m[2].value} |")
        lines += ["", "## Events", "", "| Event | Count | Users |", "|---|---:|---:|"]
        for row in events.rows:
            lines.append(f"| {row.dimension_values[0].value} | {row.metric_values[0].value} | {row.metric_values[1].value} |")
        lines += ["", "## Interpretation limits",
                  "- GA4 sessions/users/key events are property measurements, not independently verified Google Play first-time installs.",
                  "- A key event is meaningful only if the corresponding event is correctly implemented and marked as a key event in GA4.",
                  "- User-level referrals require the app/backend to capture referrer codes and emit server-verified conversion events.",
                  "- No campaign spend or CAC is calculated unless spend data is separately integrated."]
        output.write_text("\n".join(lines)+"\n", encoding="utf-8")
        print(f"GA4 report generated: {output}")
        return 0
    except Exception as exc:
        output.write_text("# ServiceApp GA4 acquisition report\n\n"
                          "Report failed. Check GA4 property access, Data API enablement, credentials and metric availability.\n\n"
                          f"Error: {type(exc).__name__}: {exc}\n", encoding="utf-8")
        print(f"GA4 report failed: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
