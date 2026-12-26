#!/usr/bin/env python3
"""Audit ServiceApp's existing growth funnel without duplicating its agents.

Checks generated campaign landing pages, app-store CTAs, source definitions,
and creates source-specific UTM links. It does not publish or message anyone.
"""
from __future__ import annotations

import ast
import concurrent.futures
import json
import os
import re
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
NOW = datetime.now(TZ)
DATE = NOW.date().isoformat()
UA = "ServiceApp-Growth-Readiness-Audit/1.0 (+https://github.com/ServiceAppmobi/Working-AI-Agents)"


def _eval_constant(node):
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
        for value in node.values:
            try:
                result = _eval_constant(value)
            except ValueError:
                continue
            if result:
                return result
        raise ValueError("no truthy operand in constant expression")
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("getenv", "get")
            and node.args and isinstance(node.args[0], ast.Constant)):
        return os.environ.get(node.args[0].value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _eval_constant(node.left) + _eval_constant(node.right)
    return ast.literal_eval(node)


def read_constant(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                return _eval_constant(node.value)
    raise ValueError(f"Could not read literal constant {name} from {path}")


def fetch(url: str, timeout: int = 18):
    req = Request(url, headers={"User-Agent": UA})
    try:
        with urlopen(req, timeout=timeout) as response:
            raw = response.read(1_500_000)
            return response.status, response.headers.get("Content-Type", ""), raw.decode("utf-8", "replace")
    except HTTPError as exc:
        return exc.code, "", ""
    except (URLError, TimeoutError, OSError) as exc:
        return 0, str(exc)[:180], ""


def audit_page(item):
    city_slug, city_name, service_slug, service_name, lang = item
    slug = f"br-{service_slug}-{city_slug}"
    url = f"{LANDING_BASE}{slug}/"
    status, content_type, html = fetch(url)
    issues = []
    if status != 200:
        issues.append(f"HTTP {status or 'network error'}")
    if status == 200 and "play.google.com/store/apps/details?id=pl.serviceapp" not in html:
        issues.append("Google Play CTA missing")
    if status == 200 and "serviceapp" not in html.lower():
        issues.append("ServiceApp brand text missing")
    if status == 200 and "text/html" not in content_type.lower():
        issues.append(f"unexpected content type: {content_type}")
    has_analytics = any(marker in html for marker in (
        "googletagmanager.com/gtag/js",
        "google-analytics.com/g/collect",
        "gtag('config'",
        'gtag("config"',
    ))
    return {
        "city": city_name,
        "service": service_name,
        "slug": slug,
        "url": url,
        "status": status,
        "issues": issues,
        "analytics": has_analytics,
    }


def main():
    social_media = Path(os.environ["SOCIAL_MEDIA_DIR"])
    social_groups = Path(os.environ["SOCIAL_GROUPS_DIR"])
    comment_dm = Path(os.environ["COMMENT_DM_DIR"])

    traffic = social_media / "traffic_bot.py"
    generator = social_groups / "generate_landing.py"
    traffic_cities = read_constant(traffic, "BR_CITIES")
    traffic_services = read_constant(traffic, "BR_SERVICES")
    landing_base = read_constant(traffic, "LANDING_BASE")
    generated_cities = read_constant(generator, "CITIES_BR")
    generated_services = read_constant(generator, "SERVICES_BR")
    rules = json.loads((comment_dm / "data" / "rules.json").read_text(encoding="utf-8"))

    global LANDING_BASE
    LANDING_BASE = landing_base

    expected_cities = {x[0] for x in traffic_cities}
    expected_services = {x[0] for x in traffic_services}
    generator_cities = {x[0] for x in generated_cities}
    generator_services = {x[0] for x in generated_services}
    config_mismatches = []
    if expected_cities != generator_cities:
        config_mismatches.append("City slugs differ between Social-Media-Bot and Social-Groups-Bot landing generator.")
    if expected_services != generator_services:
        config_mismatches.append("Service slugs differ between Social-Media-Bot and Social-Groups-Bot landing generator.")

    pages = [
        (city_slug, city_name, service_slug, service_name, "pt")
        for city_slug, city_name in traffic_cities
        for service_slug, service_name in traffic_services
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(audit_page, pages))

    healthy = sum(1 for r in results if r["status"] == 200 and not r["issues"])
    failed = [r for r in results if r["issues"]]
    analytics_pages = [r for r in results if r["analytics"]]
    sample = results[:min(5, len(results))]
    analytics_present = sum(1 for r in sample if r["analytics"])

    # Use existing landing-page slugs; UTM parameters distinguish channels, not duplicate pages.
    default_service = "eletricista" if "eletricista" in expected_services else next(iter(sorted(expected_services)))
    target = f"{LANDING_BASE}br-{default_service}-sao-paulo/"
    channels = [
        ("Instagram bio", "instagram", "organic_social", "bio"),
        ("Instagram Reels", "instagram", "organic_social", "reels"),
        ("Facebook groups", "facebook", "community", "groups"),
        ("WhatsApp referrals", "whatsapp", "referral", "partner_share"),
        ("Offline QR", "qr", "offline", "flyer"),
    ]
    tracked = [
        (name, target + "?" + urlencode({
            "utm_source": source,
            "utm_medium": medium,
            "utm_campaign": "serviceapp_sao_paulo_growth",
            "utm_content": content,
        }))
        for name, source, medium, content in channels
    ]

    app_links = rules.get("appLinks", {})
    wa_number = str(rules.get("whatsapp", {}).get("phone", ""))
    wa_country = wa_number[:2] if wa_number else "unknown"

    main_checks = [
        ("ServiceApp website", "https://serviceapp.mobi"),
        ("Google Play listing", app_links.get("android", "https://play.google.com/store/apps/details?id=pl.serviceapp&pli=1")),
        ("App Store listing", app_links.get("ios", "https://apps.apple.com/ie/app/pl-serviceapp/id1253478797")),
    ]
    main_results = [(label, url, *fetch(url)[:2]) for label, url in main_checks]

    lines = [
        f"# ServiceApp Growth Readiness — São Paulo — {DATE}",
        "",
        f"Audit time: {NOW.strftime('%Y-%m-%d %H:%M %Z')}",
        "",
        "## Landing-page health",
        f"- Expected pages from existing campaign definitions: {len(pages)}",
        f"- Pages returning HTTP 200 with required CTA: {healthy}",
        f"- Pages requiring attention: {len(failed)}",
        f"- Sampled pages with detectable Google Analytics / gtag code: {analytics_present}/{len(sample)}",
        "",
        "## Main destination checks",
    ]
    for label, url, status, content_type in main_results:
        lines.append(f"- {label}: HTTP {status or 'network error'} — {url}")
    destination_issues = [
        (label, url, status)
        for label, url, status, content_type in main_results
        if status != 200
    ]

    lines += ["", "## Campaign configuration consistency"]
    if config_mismatches:
        lines.extend(f"- WARNING: {x}" for x in config_mismatches)
    else:
        lines.append("- City and service slug definitions match between the traffic generator and landing-page generator.")

    lines += ["", "## Source-specific campaign links", "Use a different link for each channel so visits can be distinguished if analytics is installed."]
    for name, url in tracked:
        lines.append(f"- {name}: {url}")
    if analytics_present == 0:
        lines += [
            "",
            "**Attribution warning:** no Google Analytics / gtag marker was detected on the sampled landing pages. UTM links are prepared, but they will not produce GA4 source reports until analytics is installed and verified.",
        ]
    else:
        lines += [
            "",
            f"Analytics marker detected on {analytics_present} of {len(sample)} sampled pages. Confirm the GA4 property receives events before treating UTM reports as complete.",
        ]

    lines += ["", "## Pages requiring attention"]
    if not failed:
        lines.append("- None detected.")
    else:
        for item in failed[:100]:
            detail = "; ".join(item["issues"])
            lines.append(f"- [{item['city']} / {item['service']}]({item['url']}) — {detail}")

    lines += ["", "## Follow-up required"]
    if destination_issues:
        for label, url, status in destination_issues:
            lines.append(f"- CHECK: {label} returned HTTP {status or 'network error'} — {url}")
    else:
        lines.append("- Main website and both app-store destinations returned HTTP 200.")
    if wa_country != "55":
        lines.append(f"- CHECK: WhatsApp contact uses country code +{wa_country}, not Brazil (+55). Confirm this is intentional before Brazilian promotion.")
    if analytics_present == 0:
        lines.append("- ACTION: install/verify analytics on landing pages before relying on UTM campaign attribution.")

    lines += [
        "",
        "## Existing WhatsApp configuration",
        f"- Current configured country calling code: +{wa_country}",
        "- Confirm the contact number is intended for Brazilian campaigns before using WhatsApp calls to action.",
        "",
        "## Existing agents — no duplicate work launched",
        "- Social-Media-Bot continues to own daily drafts, Reels scripts, traffic and referral assets.",
        "- Social-Groups-Bot continues its existing four-hour public-mention scan and landing-page hosting.",
        "- Comment-to-DM-Bot continues to own download, QR and Click-to-WhatsApp assets.",
        "- Working-AI-Agents/serviceapp-sao-paulo-outreach continues provider/business discovery and CRM workflows.",
        "- This monitor only audits the funnel, checks landing pages and prepares channel-specific UTM links.",
        "",
        "## Scope",
        "- No Meta Developer credentials, AWS access, social publishing, comments, DMs, WhatsApp messages, emails or paid campaigns are used.",
        "- HTTP 200 checks prove page reachability only; they do not prove Google indexing, app installs, registrations or conversion.",
    ]
    Path("growth-brief.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Audited {len(results)} landing pages: {healthy} healthy, {len(failed)} need attention.")


if __name__ == "__main__":
    main()
