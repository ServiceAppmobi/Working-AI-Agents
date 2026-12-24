#!/usr/bin/env python3
"""Growth Readiness audit — Americas landings + AI Receptionist/Presupuesto (SA).

Replaces the São-Paulo-only audit (100 BR pages, GA sampled 0/5). Now:
- catalogue from landing-manifest.json, else VARIANTS/SERVICES in
  Social-Groups-Bot/generate_landing.py, else live BR/MX definitions;
- every page audited (no 5-page GA sample): HTTP, Play/App Store/mobile CTA,
  canonical, noindex, lang/title/description, hreflang, sitemap inclusion,
  GA/gtag markers on ALL pages, per country and per product;
- indexation is reported only as measurable proxies (sitemap + canonical +
  noindex). Real indexation needs Search Console; HTTP 200 does not prove it;
- traffic/CTA conversion is measurable only when analytics markers exist or
  a metrics export is supplied (LANDING_METRICS_JSON). No GA ID is invented:
  SERVICEAPP_GA_MEASUREMENT_ID, when set, is checked verbatim on each page;
- learning weights by product/country/service/city (landing_catalog),
  bounded [0.25, 2.0], 1.0 on insufficient evidence, exploration slot kept;
- UTM links per product/country/channel. No AI calls (DeepSeek-only rule is
  therefore trivially satisfied), nothing published or messaged.
Writes growth-brief.md and growth-brief.json.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from landing_catalog import (LANDING_BASE, compute_weights, load_catalog,
                             order_pages, page_score, utm_url)

TZ = ZoneInfo("America/Sao_Paulo")
UA = "ServiceApp-Growth-Readiness-Audit/2.0 (+https://github.com/ServiceAppmobi/Working-AI-Agents)"
GA_ID_RE = re.compile(r"G-[A-Z0-9]{6,}")


def fetch(url, timeout=18):
    try:
        with urlopen(Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read(1_500_000).decode("utf-8", "replace")
    except HTTPError as e:
        return e.code, "", ""
    except (URLError, TimeoutError, OSError) as e:
        return 0, str(e)[:180], ""


def audit_html(p, status, content_type, html, sitemap_urls=(), expected_ga=""):
    """Pure, testable page audit. `issues` block promotion; `notes` inform."""
    issues, notes = [], []
    if status != 200:
        issues.append(f"HTTP {status or 'network error'}")
    if status == 200:
        if "text/html" not in content_type.lower():
            issues.append(f"unexpected content type: {content_type}")
        if "serviceapp" not in html.lower():
            issues.append("ServiceApp brand text missing")
        if "play.google.com/store/apps/details?id=pl.serviceapp" not in html:
            issues.append("Google Play CTA missing")
        if "apps.apple.com" not in html:
            notes.append("App Store CTA missing")
        if "mobile.serviceapp.mobi" not in html and p["product"] == "marketplace":
            notes.append("mobile.serviceapp.mobi CTA missing")
        if p["product"] == "ai-receptionist" and "receptionist.serviceapp.mobi" not in html:
            notes.append("receptionist.serviceapp.mobi link missing")
        if re.search(r'<meta[^>]+name=["\']robots["\'][^>]+noindex', html, re.I):
            issues.append("robots noindex")
        canonical = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)', html, re.I)
        if not canonical:
            notes.append("canonical missing")
        elif canonical.group(1).rstrip("/") != p["url"].rstrip("/"):
            notes.append(f"canonical differs: {canonical.group(1)}")
        if not re.search(r"<html[^>]+lang=", html, re.I):
            notes.append("html lang missing")
        if not re.search(r"<title>[^<]{5,}</title>", html, re.I):
            notes.append("title missing/short")
        if not re.search(r'<meta[^>]+name=["\']description["\']', html, re.I):
            notes.append("meta description missing")
    ga_ids = sorted(set(GA_ID_RE.findall(html))) if status == 200 else []
    analytics = bool(ga_ids) or any(m in html for m in (
        "googletagmanager.com/gtag/js", "google-analytics.com/g/collect",
        "gtag('config'", 'gtag("config"'))
    if expected_ga and status == 200 and expected_ga not in ga_ids:
        issues.append("configured GA measurement ID not present on page")
    return {**p, "status": status, "issues": issues, "notes": notes,
            "analytics": analytics, "ga_ids": ga_ids,
            "hreflang": len(re.findall(r'hreflang=', html, re.I)) if status == 200 else 0,
            "in_sitemap": p["url"] in set(sitemap_urls) if sitemap_urls else None}


def _find(env, *candidates):
    if os.getenv(env):
        return os.environ[env]
    return next((c for c in candidates if c and Path(c).exists()), None)


def main():
    social_groups = os.getenv("SOCIAL_GROUPS_DIR", "")
    manifest = _find("LANDING_MANIFEST",
                     f"{social_groups}/_site/landing-manifest.json" if social_groups else None,
                     f"{social_groups}/landing-manifest.json" if social_groups else None)
    generator = _find("LANDING_GENERATOR",
                      f"{social_groups}/generate_landing.py" if social_groups else None)
    base = os.getenv("LANDING_BASE", LANDING_BASE)
    pages = load_catalog(manifest, generator, base=base)
    if not pages:
        raise SystemExit("No landing catalogue found (manifest/generator missing)")

    origin = re.match(r"https?://[^/]+", base).group(0)
    _, _, sitemap_xml = fetch(origin + "/sitemap.xml")
    sitemap_urls = re.findall(r"<loc>([^<]+)</loc>", sitemap_xml)
    robots_status, _, robots = fetch(origin + "/robots.txt")
    expected_ga = (os.getenv("SERVICEAPP_GA_MEASUREMENT_ID") or "").strip()

    def run(p):
        return audit_html(p, *fetch(p["url"]), sitemap_urls, expected_ga)

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(run, pages))

    metrics = []
    if os.getenv("LANDING_METRICS_JSON") and Path(os.environ["LANDING_METRICS_JSON"]).exists():
        data = json.loads(Path(os.environ["LANDING_METRICS_JSON"]).read_text(encoding="utf-8"))
        metrics = data.get("rows", data) if isinstance(data, dict) else data
    weights = compute_weights(metrics)
    for r in results:
        r["weight_score"] = page_score(r, weights)

    healthy = [r for r in results if r["status"] == 200 and not r["issues"]]
    failed = [r for r in results if r["issues"]]
    analytics_n = sum(r["analytics"] for r in results)
    by_country, by_product = defaultdict(Counter), defaultdict(Counter)
    for r in results:
        for table, key in ((by_country, r["country"]), (by_product, r["product"])):
            table[key]["pages"] += 1
            table[key]["healthy"] += r in healthy
            table[key]["analytics"] += bool(r["analytics"])
            table[key]["in_sitemap"] += bool(r["in_sitemap"])

    now = datetime.now(TZ)
    lines = [f"# ServiceApp Growth Readiness — Americas — {now.date().isoformat()}", "",
             f"Audit time: {now.strftime('%Y-%m-%d %H:%M %Z')} · catalogue source: "
             f"{Counter(r['source'] for r in results)}", "",
             "## Landing-page health (all pages, no sampling)",
             f"- Expected pages: {len(results)} ({len(by_country)} countries, "
             f"products: {dict(Counter(r['product'] for r in results))})",
             f"- HTTP 200 with required CTA: {len(healthy)}",
             f"- Pages requiring attention: {len(failed)}",
             f"- Pages with GA/gtag marker: {analytics_n}/{len(results)}"
             + ("" if expected_ga else " (no SERVICEAPP_GA_MEASUREMENT_ID configured; none invented)"),
             f"- Sitemap: {len(sitemap_urls)} URLs, robots.txt HTTP {robots_status}"
             + (", sitemap referenced" if "sitemap" in robots.lower() else ", sitemap NOT referenced"),
             "- Indexation: only proxies measured here (sitemap/canonical/noindex). "
             "Real indexation/traffic/CTA conversion need Search Console + GA4/New Relic; "
             "HTTP 200 proves reachability only.", "",
             "## By country", "| Country | Pages | Healthy | GA/gtag | In sitemap |", "|---|---:|---:|---:|---:|"]
    lines += [f"| {k.upper()} | {v['pages']} | {v['healthy']} | {v['analytics']} | {v['in_sitemap']} |"
              for k, v in sorted(by_country.items())]
    lines += ["", "## By product", "| Product | Pages | Healthy | GA/gtag | In sitemap |", "|---|---:|---:|---:|---:|"]
    lines += [f"| {k} | {v['pages']} | {v['healthy']} | {v['analytics']} | {v['in_sitemap']} |"
              for k, v in sorted(by_product.items())]

    lines += ["", "## Learning weights (product/country/service/city)"]
    if weights["measurable"]:
        for dim, table in weights["weights"].items():
            lines.append(f"- {dim}: " + ", ".join(f"{k}={v}" for k, v in table.items()))
    else:
        lines.append("- Not measurable yet: no metrics export (LANDING_METRICS_JSON) and "
                     f"GA/gtag on {analytics_n}/{len(results)} pages. All weights stay 1.0; "
                     "traffic order keeps an exploration slot instead of inventing signal.")
    top = order_pages([r for r in healthy] or results, weights)[:10]
    lines += ["", "## Next traffic rotation (weighted, exploration every 5th)"]
    lines += [f"- {r['country'].upper()} {r['product']} {r['service']} {r['city']} "
              f"(score {r['weight_score']}): "
              f"{utm_url(r['url'], r['product'], r['country'], r['service'], r['city'], 'traffic_post')}"
              for r in top]

    lines += ["", "## UTM links per product/country (representative page)"]
    seen = set()
    for r in sorted(results, key=lambda x: (x["product"], x["country"], x["slug"])):
        key = (r["product"], r["country"])
        if key in seen or r["status"] != 200:
            continue
        seen.add(key)
        for channel in ("instagram_bio", "instagram_reels", "facebook_groups", "whatsapp_referral", "qr"):
            lines.append(f"- {r['product']} {r['country'].upper()} {channel}: "
                          f"{utm_url(r['url'], r['product'], r['country'], r['service'], r['city'], channel)}")
    if analytics_n == 0:
        lines += ["", "**Attribution warning:** no GA/gtag marker on any audited page. UTM links "
                  "are prepared but produce no GA4 source/CTA reports until a real measurement "
                  "ID (Pawel-supplied) is installed and events are verified."]

    lines += ["", "## Pages requiring attention"]
    lines += [f"- [{r['country'].upper()} {r['product']} {r['city']}]({r['url']}) — "
              f"{'; '.join(r['issues'] + r['notes'])}" for r in failed[:200]] or ["- None detected."]

    wa = ""
    comment_dm = os.getenv("COMMENT_DM_DIR", "")
    rules_path = Path(comment_dm) / "data" / "rules.json"
    if rules_path.exists():
        wa = str(json.loads(rules_path.read_text(encoding="utf-8")).get("whatsapp", {}).get("phone", ""))
    lines += ["", "## Follow-up required"]
    if analytics_n < len(results):
        lines.append("- ACTION (Pawel): supply the real GA4 measurement ID / confirm New Relic "
                     "browser agent on landings; do not invent an ID. Then set "
                     "SERVICEAPP_GA_MEASUREMENT_ID in the generator + this audit.")
    missing_products = [r for r in failed if r["source"] == "expected-product"]
    if missing_products:
        lines.append(f"- {len(missing_products)} expected AI Receptionist/Presupuesto SA pages "
                     "not healthy yet; traffic bot must not promote them until the manifest "
                     "lists them live.")
    if wa and not wa.startswith("55"):
        lines.append(f"- CHECK: WhatsApp uses +{wa[:2]}, not Brazil +55. Confirm intentional; "
                     "never derive a +55 number by swapping the country code.")
    lines += ["", "## Scope",
              "- No posts, comments, DMs, WhatsApp messages, emails, paid campaigns or AI calls.",
              "- Same free rules for the Americas expansion; any future AI step: DeepSeek only."]
    Path("growth-brief.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    Path("growth-brief.json").write_text(json.dumps(
        {"date": now.date().isoformat(), "pages": len(results), "healthy": len(healthy),
         "analytics_pages": analytics_n, "weights": weights, "results": results},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Audited {len(results)} landing pages: {len(healthy)} healthy, "
          f"{len(failed)} need attention, GA/gtag {analytics_n}/{len(results)}.")


if __name__ == "__main__":
    main()
