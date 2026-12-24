#!/usr/bin/env python3
"""Monday weekly Landing Pages report (Americas + AI Receptionist/Presupuesto).

New Relic EU PageView -> Resend email. Adds, on top of the original report:
breakdown by product/country/service/city parsed from the landing slug,
UTM source/medium/campaign when present in pageUrl, and learning weights
(product/country/service/city) from LANDING_METRICS_JSON when supplied.
PageViews alone never move a weight: without CTA/key-event measurement
(GA/gtag currently absent on landings) weights stay 1.0 and the report
says so instead of inventing conversion signal. No AI calls.
"""
from __future__ import annotations

import datetime
import html
import os
import sys
try:
    import requests
except ImportError:  # unit tests / dry parsing without the dep
    requests = None

import json as _json
import sys as _sys
_sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "serviceapp-growth-manager"))
try:
    from landing_catalog import compute_weights, parse_landing_url
except Exception:  # report must still send if the catalog is absent
    compute_weights = parse_landing_url = None

NR_GRAPHQL_URL = os.getenv("NEW_RELIC_GRAPHQL_URL", "https://api.eu.newrelic.com/graphql")
NR_ACCOUNT_ID = int(os.getenv("NEW_RELIC_ACCOUNT_ID", "2489208"))
RESEND_API = "https://api.resend.com/emails"
DASHBOARD_URL = os.getenv("NEW_RELIC_DASHBOARD_URL", "https://one.eu.newrelic.com/dashboards")

LANDING_WHERE = (
    "(pageUrl LIKE '%serviceapp.mobi/landing/%' "
    "OR pageUrl LIKE '%docs.serviceapp.mobi/docs/%' "
    "OR pageUrl LIKE '%serviceapp.mobi/docs/%')"
)


def nrql(api_key: str, query: str) -> list[dict]:
    gql = """
    query($accountId: Int!, $nrql: Nrql!) {
      actor {
        account(id: $accountId) {
          nrql(query: $nrql) {
            results
          }
        }
      }
    }
    """
    resp = requests.post(
        NR_GRAPHQL_URL,
        headers={"API-Key": api_key, "Content-Type": "application/json"},
        json={"query": gql, "variables": {"accountId": NR_ACCOUNT_ID, "nrql": query}},
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("errors"):
        raise RuntimeError(f"New Relic GraphQL error: {payload['errors'][:2]}")
    return (
        payload.get("data", {})
        .get("actor", {})
        .get("account", {})
        .get("nrql", {})
        .get("results")
        or []
    )


def _table(headers: list[str], rows: list[list[str]], empty_msg: str) -> str:
    if not rows:
        return f'<p style="color:#64748b;font-size:14px">{html.escape(empty_msg)}</p>'
    th = "".join(
        f'<th style="text-align:left;padding:8px 10px;background:#eff6ff;color:#1e3a8a;border-bottom:1px solid #cbd5e1">{html.escape(h)}</th>'
        for h in headers
    )
    body_rows = []
    for row in rows:
        tds = "".join(
            f'<td style="padding:7px 10px;border-bottom:1px solid #e2e8f0;font-size:13px">{cell}</td>'
            for cell in row
        )
        body_rows.append(f"<tr>{tds}</tr>")
    return (
        '<table style="width:100%;border-collapse:collapse;margin:10px 0 22px 0">'
        f"<thead><tr>{th}</tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody>"
        "</table>"
    )


def build_report(api_key: str, days: int = 7) -> tuple[str, str, str]:
    since = f"SINCE {days} days ago"
    landing_summary = nrql(
        api_key,
        f"SELECT count(*) AS views, uniqueCount(session) AS sessions, "
        f"uniqueCount(countryCode) AS countries, uniqueCount(city) AS cities "
        f"FROM PageView WHERE {LANDING_WHERE} {since}",
    )
    all_summary = nrql(
        api_key,
        f"SELECT count(*) AS views, uniqueCount(session) AS sessions, "
        f"uniqueCount(countryCode) AS countries, uniqueCount(city) AS cities "
        f"FROM PageView {since}",
    )
    by_country = nrql(
        api_key,
        f"SELECT count(*) AS views, uniqueCount(session) AS sessions "
        f"FROM PageView WHERE {LANDING_WHERE} FACET countryCode {since} LIMIT 25",
    )
    by_location = nrql(
        api_key,
        f"SELECT count(*) AS views, uniqueCount(session) AS sessions "
        f"FROM PageView WHERE {LANDING_WHERE} FACET countryCode, regionCode, city {since} LIMIT 40",
    )
    top_app_pages = nrql(
        api_key,
        f"SELECT count(*) AS views, uniqueCount(countryCode) AS countries "
        f"FROM PageView WHERE pageUrl LIKE '%serviceapp.mobi/landing/%' FACET pageUrl {since} LIMIT 100",
    )
    top_docs_pages = nrql(
        api_key,
        f"SELECT count(*) AS views, uniqueCount(countryCode) AS countries "
        f"FROM PageView WHERE pageUrl LIKE '%docs.serviceapp.mobi/docs/%' FACET pageUrl {since} LIMIT 25",
    )
    all_locations = nrql(
        api_key,
        f"SELECT count(*) AS views, uniqueCount(session) AS sessions "
        f"FROM PageView FACET countryCode, city {since} LIMIT 20",
    )

    ls = landing_summary[0] if landing_summary else {}
    als = all_summary[0] if all_summary else {}
    lp_views = int(ls.get("views") or 0)
    lp_sessions = int(ls.get("sessions") or 0)
    lp_countries = int(ls.get("countries") or 0)
    lp_cities = int(ls.get("cities") or 0)

    all_views = int(als.get("views") or 0)
    all_countries = int(als.get("countries") or 0)
    all_cities = int(als.get("cities") or 0)

    today = datetime.date.today().isoformat()
    subject = f"ServiceApp SEO Weekly Report ({today}): {lp_views} wyświetleń Landing Pages / {all_views} łącznie"

    country_rows = [
        [html.escape(str(r.get("countryCode") or "Nieznany")), str(int(r.get("views") or 0)), str(int(r.get("sessions") or 0))]
        for r in by_country
    ]
    location_rows = []
    for r in by_location:
        facet = r.get("facet") or []
        cc = facet[0] if len(facet) > 0 and facet[0] else "—"
        reg = facet[1] if len(facet) > 1 and facet[1] else "—"
        city = facet[2] if len(facet) > 2 and facet[2] else "—"
        location_rows.append([
            html.escape(str(cc)),
            html.escape(str(reg)),
            html.escape(str(city)),
            str(int(r.get("views") or 0)),
            str(int(r.get("sessions") or 0)),
        ])

    app_page_rows = [
        [
            f'<a href="{html.escape(str(r.get("pageUrl") or ""), quote=True)}">{html.escape(str(r.get("pageUrl") or ""))}</a>',
            str(int(r.get("views") or 0)),
            str(int(r.get("countries") or 0)),
        ]
        for r in top_app_pages
    ]
    docs_page_rows = [
        [
            f'<a href="{html.escape(str(r.get("pageUrl") or ""), quote=True)}">{html.escape(str(r.get("pageUrl") or ""))}</a>',
            str(int(r.get("views") or 0)),
            str(int(r.get("countries") or 0)),
        ]
        for r in top_docs_pages
    ]
    all_loc_rows = []
    for r in all_locations:
        facet = r.get("facet") or []
        cc = facet[0] if len(facet) > 0 and facet[0] else "—"
        city = facet[1] if len(facet) > 1 and facet[1] else "—"
        all_loc_rows.append([html.escape(str(cc)), html.escape(str(city)), str(int(r.get("views") or 0)), str(int(r.get("sessions") or 0))])

    dimension_rows, utm_rows, weight_rows = [], [], []
    weights_note = ("Brak LANDING_METRICS_JSON: same PageViews nie przesuwają wag. "
                    "Wagi ruszą dopiero z mierzalnymi CTA/key events (GA4/New Relic), "
                    "bounded [0.25, 2.0], min. 30 sesji, exploration co 5.")
    if parse_landing_url:
        from collections import Counter
        dims, utms = Counter(), Counter()
        for r in top_app_pages:
            parsed = parse_landing_url(str(r.get("pageUrl") or ""))
            if not parsed:
                continue
            views = int(r.get("views") or 0)
            for dim in ("product", "country", "service", "city"):
                dims[(dim, parsed[dim])] += views
            if parsed["utm"]:
                utms[" / ".join(parsed["utm"].get(k, "-") for k in
                                 ("utm_source", "utm_medium", "utm_campaign"))] += views
        dimension_rows = [[html.escape(d), html.escape(v), str(n)]
                          for (d, v), n in sorted(dims.items())]
        utm_rows = [[html.escape(k), str(n)] for k, n in utms.most_common(25)]
    metrics_path = os.getenv("LANDING_METRICS_JSON", "")
    if compute_weights and metrics_path and os.path.exists(metrics_path):
        data = _json.loads(open(metrics_path, encoding="utf-8").read())
        rows_in = data.get("rows", data) if isinstance(data, dict) else data
        computed = compute_weights(rows_in)
        weights_note = "Wagi policzone z LANDING_METRICS_JSON (sesje + CTA + key events)."
        weight_rows = [[html.escape(d), html.escape(k), str(v)]
                       for d, table in computed["weights"].items()
                       for k, v in table.items() if v != 1.0]

    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:760px;margin:0 auto;color:#0f172a;line-height:1.5">
      <h1 style="color:#1e40af;margin-bottom:4px">ServiceApp — Tygodniowy raport wyświetleń Landing Pages</h1>
      <p style="color:#64748b;margin-top:0">Okres: ostatnie {days} dni (do {today}) · Źródło: New Relic Browser EU</p>

      <div style="display:flex;gap:12px;flex-wrap:wrap;margin:18px 0">
        <div style="flex:1;min-width:150px;background:#eff6ff;border:1px solid #bfdbfe;border-radius:10px;padding:12px 14px">
          <div style="font-size:12px;color:#1e40af">Landing Pages + Docs SEO</div>
          <div style="font-size:26px;font-weight:800">{lp_views}</div>
          <div style="font-size:12px;color:#475569">wyświetleń ({lp_sessions} sesji)</div>
        </div>
        <div style="flex:1;min-width:150px;background:#f0fdf4;border:1px solid #bbf7d0;border-radius:10px;padding:12px 14px">
          <div style="font-size:12px;color:#166534">Kraje / Miasta (Landing)</div>
          <div style="font-size:26px;font-weight:800">{lp_countries} / {lp_cities}</div>
          <div style="font-size:12px;color:#475569">unikalne lokalizacje</div>
        </div>
        <div style="flex:1;min-width:150px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:10px;padding:12px 14px">
          <div style="font-size:12px;color:#334155">Cały ruch ServiceApp (NR)</div>
          <div style="font-size:26px;font-weight:800">{all_views}</div>
          <div style="font-size:12px;color:#475569">{all_countries} krajów, {all_cities} miast</div>
        </div>
      </div>

      <h2 style="color:#1e3a8a;margin-top:24px">1. Wyświetlenia Landing Pages wg kraju</h2>
      {_table(["Kraj", "Wyświetlenia", "Sesje"], country_rows, "Brak jeszcze wyświetleń Landing Pages w tym okresie (śledzenie zostało właśnie uruchomione).")}

      <h2 style="color:#1e3a8a">2. Wyświetlenia Landing Pages wg lokalizacji (kraj / region / miasto)</h2>
      {_table(["Kraj", "Region", "Miasto", "Wyświetlenia", "Sesje"], location_rows, "Brak jeszcze danych lokalizacyjnych dla Landing Pages w tym okresie.")}

      <h2 style="color:#1e3a8a">3. Najpopularniejsze App Landing Pages (www.serviceapp.mobi/landing/)</h2>
      {_table(["Strona", "Wyświetlenia", "Kraje"], app_page_rows, "Brak jeszcze wyświetleń stron /landing/ w tym okresie.")}

      <h2 style="color:#1e3a8a">4. Najpopularniejsze Docs SEO Pages (docs.serviceapp.mobi/docs/)</h2>
      {_table(["Strona", "Wyświetlenia", "Kraje"], docs_page_rows, "Brak jeszcze wyświetleń stron /docs/ w tym okresie.")}

      <h2 style="color:#1e3a8a">5. Cały ruch ServiceApp w New Relic (ostatnie {days} dni — dla porównania)</h2>
      {_table(["Kraj", "Miasto", "Wyświetlenia", "Sesje"], all_loc_rows, "Brak danych PageView w New Relic.")}

      <h2 style="color:#1e3a8a">6. Landing Pages wg produktu / kraju / usługi / miasta</h2>
      {_table(["Wymiar", "Wartość", "Wyświetlenia"], dimension_rows, "Brak danych /landing/ w tym okresie.")}
      <h2 style="color:#1e3a8a">7. UTM (gdy obecne w pageUrl)</h2>
      {_table(["utm_source / medium / campaign", "Wyświetlenia"], utm_rows, "Brak parametrów UTM w zarejestrowanych pageUrl — ruch z traffic bota nie jest jeszcze rozróżnialny w New Relic.")}
      <h2 style="color:#1e3a8a">8. Wagi learning (product/country/service/city)</h2>
      <p style="color:#475569;font-size:14px">{html.escape(weights_note)}</p>
      {_table(["Wymiar", "Wartość", "Waga"], weight_rows, "Wszystkie wagi 1.0 (brak mierzalnych CTA/key events).")}

      <p style="margin-top:24px">
        <a href="{html.escape(DASHBOARD_URL, quote=True)}" style="display:inline-block;background:#2563eb;color:#fff;padding:12px 18px;border-radius:8px;text-decoration:none;font-weight:700">
          Otwórz żywy dashboard w New Relic
        </a>
      </p>
    </div>
    """
    text_body = (
        f"ServiceApp SEO Weekly Report ({today}, last {days} days)\n"
        f"Landing Pages + Docs SEO views: {lp_views} ({lp_sessions} sessions, {lp_countries} countries, {lp_cities} cities)\n"
        f"Total ServiceApp Browser views: {all_views} ({all_countries} countries, {all_cities} cities)\n"
        f"Weights: {weights_note}\n"
        f"New Relic Dashboard: {DASHBOARD_URL}\n"
    )
    return subject, html_body, text_body


def send_email(subject: str, html_body: str, text_body: str) -> dict:
    key = os.getenv("RESEND_API_KEY", "").strip()
    sender = os.getenv("EMAIL_FROM", "").strip()
    recipient = os.getenv("ADMIN_EMAIL", "").strip()
    if not all((key, sender, recipient)):
        raise RuntimeError("Missing RESEND_API_KEY, EMAIL_FROM, or ADMIN_EMAIL")
    resp = requests.post(
        RESEND_API,
        headers={"Authorization": f"Bearer {key}"},
        json={"from": sender, "to": [recipient], "subject": subject, "html": html_body, "text": text_body},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def main() -> int:
    nr_key = os.getenv("NEW_RELIC_EU_USER_KEY", "").strip()
    if not nr_key:
        raise RuntimeError("NEW_RELIC_EU_USER_KEY missing")
    days = int(os.getenv("REPORT_DAYS", "7"))
    subject, html_body, text_body = build_report(nr_key, days=days)
    if "--dry-run" in sys.argv[1:]:
        print(subject)
        print(text_body)
        return 0
    res = send_email(subject, html_body, text_body)
    print(f"Weekly SEO report sent: {subject} (resend_id={res.get('id')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
