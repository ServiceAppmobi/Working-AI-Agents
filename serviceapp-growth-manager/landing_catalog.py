#!/usr/bin/env python3
"""Shared Americas landing catalog, UTM and deterministic learning weights.

No AI calls and no paid APIs. If an AI step is ever added around this module
it must use DeepSeek only (AI_PROVIDER=deepseek, no Qwen/Gemini fallback).

Catalogue sources, in order:
1. landing-manifest.json produced by Social-Groups-Bot/generate_landing.py
   (list, or {"pages": [...]}, entries with slug/url + country/service/city/
   product/lang in any of the usual key spellings);
2. VARIANTS + SERVICES literals parsed (ast, never executed) from
   generate_landing.py;
3. embedded BR/MX fallback matching the live 175 pages.

AI Receptionist / Presupuesto South-America pages are *expected* pages:
slugs matching Social-Groups-Bot/generate_landing.py product_slug():
{localised-product-slug}-{cc} per South American country (country-level
pages; capital kept as the city dimension for weights/traffic copy). They are audited always, but traffic generation must only
promote them when the manifest lists them or SERVICEAPP_PRODUCT_LANDINGS_LIVE=1,
so a not-yet-deployed slug is never advertised as live.
"""
from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

LANDING_BASE = "https://www.serviceapp.mobi/landing/"
PRODUCTS = ("marketplace", "ai-receptionist", "presupuesto")
MIN_WEIGHT, MAX_WEIGHT = 0.25, 2.0
MIN_SESSIONS = 30          # below this, evidence is insufficient: weight 1.0
EXPLORATION_EVERY = 5      # 1 in 5 slots explores a downweighted page

# South America: (cc, capital slug, capital name, lang) — SA_COUNTRIES in
# generate_landing.py. Product slugs are localised there: pt recepcionista-ia/
# orcamento, es recepcionista-ia/presupuesto, en ai-receptionist/quote,
# nl ai-receptionist/offerte, each suffixed -{cc}.
SOUTH_AMERICA = [
    ("ar", "buenos-aires", "Buenos Aires", "es"),
    ("bo", "la-paz", "La Paz", "es"),
    ("br", "sao-paulo", "Sao Paulo", "pt"),
    ("cl", "santiago", "Santiago", "es"),
    ("co", "bogota", "Bogota", "es"),
    ("ec", "quito", "Quito", "es"),
    ("gy", "georgetown", "Georgetown", "en"),
    ("py", "asuncion", "Asuncion", "es"),
    ("pe", "lima", "Lima", "es"),
    ("sr", "paramaribo", "Paramaribo", "nl"),
    ("uy", "montevideo", "Montevideo", "es"),
    ("ve", "caracas", "Caracas", "es"),
]
PRODUCT_SLUG = {
    "pt": {"ai-receptionist": "recepcionista-ia", "presupuesto": "orcamento"},
    "es": {"ai-receptionist": "recepcionista-ia", "presupuesto": "presupuesto"},
    "en": {"ai-receptionist": "ai-receptionist", "presupuesto": "quote"},
    "nl": {"ai-receptionist": "ai-receptionist", "presupuesto": "offerte"},
}
PRODUCT_LABEL = {"ai-receptionist": "AI Receptionist", "presupuesto": "Presupuesto"}

CHANNELS = {  # channel -> (utm_source, utm_medium)
    "instagram_bio": ("instagram", "organic_social"),
    "instagram_reels": ("instagram", "organic_social"),
    "facebook_groups": ("facebook", "community"),
    "whatsapp_referral": ("whatsapp", "referral"),
    "traffic_post": ("traffic_bot", "organic_social"),
    "traffic_reels": ("traffic_bot", "organic_social"),
    "qr": ("qr", "offline"),
}


def page(slug, country, service, city, product="marketplace", lang="es",
         city_name=None, service_name=None, source="fallback", base=LANDING_BASE):
    return {
        "slug": slug, "url": base.rstrip("/") + "/" + slug.strip("/") + "/",
        "country": (country or "").lower(), "service": service, "city": city,
        "city_name": city_name or city, "service_name": service_name or service,
        "product": product, "lang": (lang or "es").split("-")[0].lower(),
        "source": source,
    }


def product_pages(base=LANDING_BASE):
    """Expected AI Receptionist + Presupuesto pages for South America."""
    out = []
    for cc, city, city_name, lang in SOUTH_AMERICA:
        for product in ("ai-receptionist", "presupuesto"):
            out.append(page(f"{PRODUCT_SLUG[lang][product]}-{cc}", cc, product, city,
                            product=product, lang=lang, city_name=city_name,
                            service_name=PRODUCT_LABEL[product],
                            source="expected-product", base=base))
    return out


def _product_from_slug(slug):
    if slug.startswith(("recepcionista-ia-", "ai-receptionist")):
        return "ai-receptionist"
    if slug.startswith(("presupuesto", "orcamento-", "quote-", "offerte-")):
        return "presupuesto"
    return "marketplace"


def _first(entry, *keys):
    for k in keys:
        if entry.get(k):
            return entry[k]
    return None


def pages_from_manifest(data, base=LANDING_BASE):
    rows = data.get("pages") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return []
    out = []
    for e in rows:
        if not isinstance(e, dict):
            continue
        url = _first(e, "url", "canonical", "href")
        slug = _first(e, "slug", "path")
        if not slug and url:
            slug = urlsplit(url).path.strip("/").removeprefix("landing/")
        if not slug:
            continue
        slug = str(slug).strip("/").removeprefix("landing/")
        kind = str(_first(e, "kind") or "").lower()
        product = str(_first(e, "product") or "marketplace").lower()
        if kind == "receptionist":
            product = "ai-receptionist"
        elif kind in ("presupuesto", "ai-receptionist"):
            product = kind
        elif product == "marketplace":
            product = _product_from_slug(slug)
        country = _first(e, "country", "country_code", "cc") or slug.rsplit("-", 1)[-1]
        out.append(page(slug, str(country), str(_first(e, "service", "service_key") or product),
                        str(_first(e, "city", "city_slug") or slug.rsplit("-", 1)[-1]),
                        product=product,
                        lang=str(_first(e, "lang", "language", "locale") or "es"),
                        city_name=_first(e, "city_name"), service_name=_first(e, "service_name"),
                        source="manifest", base=base))
        if url:
            out[-1]["url"] = url
    return out


def _literal(path, name):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                return ast.literal_eval(node.value)
    return None


def pages_from_generator(path, base=LANDING_BASE):
    """Parse VARIANTS/SERVICES (new Americas) or CITIES_BR/... (live BR/MX)."""
    out = []
    try:
        variants, services = _literal(path, "VARIANTS"), _literal(path, "SERVICES")
    except (OSError, SyntaxError, ValueError):
        return out
    if variants and services:
        for prefix, cc, lang, _name, _ctx, cities in variants:
            short = lang.split("-")[0]
            for svc_key, per_lang in services.items():
                slug_svc, svc_name = per_lang[short][0], per_lang[short][1]
                for city_slug, city_name, *_ in cities:
                    out.append(page(f"{prefix}-{slug_svc}-{city_slug}", cc, svc_key,
                                    city_slug, lang=short, city_name=city_name,
                                    service_name=svc_name, source="generator", base=base))
        return out
    for cc, lang in (("br", "pt"), ("mx", "es")):
        cities = _literal(path, f"CITIES_{cc.upper()}") or []
        svcs = _literal(path, f"SERVICES_{cc.upper()}") or []
        for svc_slug, svc_name in svcs:
            for city_slug, city_name in cities:
                out.append(page(f"{cc}-{svc_slug}-{city_slug}", cc, svc_slug, city_slug,
                                lang=lang, city_name=city_name, service_name=svc_name,
                                source="generator", base=base))
    return out


def load_catalog(manifest_path=None, generator_path=None, base=LANDING_BASE,
                 include_expected_products=True):
    pages = []
    if manifest_path and Path(manifest_path).exists():
        pages = pages_from_manifest(json.loads(Path(manifest_path).read_text(encoding="utf-8")), base)
    if not pages and generator_path and Path(generator_path).exists():
        pages = pages_from_generator(generator_path, base)
    seen = {p["slug"] for p in pages}
    if include_expected_products:
        pages += [p for p in product_pages(base) if p["slug"] not in seen]
    return pages


def utm_url(url, product, country, service, city, channel="traffic_post"):
    source, medium = CHANNELS.get(channel, (channel, "organic_social"))
    fmt = "reels" if channel.endswith("reels") else "post" if "post" in channel else channel
    params = {
        "utm_source": source, "utm_medium": medium,
        "utm_campaign": f"serviceapp_{product}_{country}_landing",
        "utm_content": f"{service}_{city}_{fmt}",
    }
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query)); query.update(params)
    return urlunsplit(parts._replace(query=urlencode(query)))


# ------------------------------------------------------------- learning loop
def _num(row, *keys):
    for k in keys:
        if row.get(k) is not None:
            try:
                return float(row[k])
            except (TypeError, ValueError):
                pass
    return 0.0


def weight_for(sessions, cta_clicks, key_events):
    """Bounded weight; 10% CTA rate -> 1.0, 0% -> 0.5, >=30% -> 2.0.

    Sessions alone never move a weight: without CTA/key-event measurement
    (e.g. GA/gtag absent) the honest answer is insufficient evidence.
    """
    if sessions < MIN_SESSIONS:
        return 1.0, f"insufficient evidence: sessions={int(sessions)} (<{MIN_SESSIONS})"
    rate = (cta_clicks + 2.0 * key_events) / sessions
    weight = round(max(MIN_WEIGHT, min(MAX_WEIGHT, 0.5 + 5.0 * rate)), 3)
    return weight, f"cta_rate={rate:.3f} sessions={int(sessions)}"


def compute_weights(metric_rows):
    """metric_rows: dicts with country/service/city/product + sessions,
    cta_clicks, key_events (GA4/NR/manual export). Returns nested weights."""
    dims = ("product", "country", "service", "city")
    agg = {d: {} for d in dims}
    for row in metric_rows or []:
        vals = (_num(row, "sessions"), _num(row, "cta_clicks", "cta", "clicks"),
                _num(row, "key_events", "conversions"))
        for d in dims:
            key = str(row.get(d) or "unknown").lower()
            bucket = agg[d].setdefault(key, [0.0, 0.0, 0.0])
            for i, v in enumerate(vals):
                bucket[i] += v
    weights, reasons = {}, {}
    for d in dims:
        weights[d], reasons[d] = {}, {}
        for key, (s, c, k) in sorted(agg[d].items()):
            weights[d][key], reasons[d][key] = weight_for(s, c, k)
    return {"weights": weights, "reasons": reasons,
            "measurable": bool(metric_rows)}


def page_score(p, weights):
    w = (weights or {}).get("weights", weights or {})
    vals = [float(w.get(d, {}).get(str(p.get(d) or "").lower(), 1.0))
            for d in ("product", "country", "service", "city")]
    return round(max(MIN_WEIGHT, min(MAX_WEIGHT, math.prod(vals) ** 0.25)), 4)


def order_pages(pages, weights):
    """Highest score first; every 5th slot explores the lowest remaining."""
    ranked = sorted(pages, key=lambda p: (-page_score(p, weights), p["slug"]))
    out = []
    while ranked:
        if len(out) % EXPLORATION_EVERY == EXPLORATION_EVERY - 1 and len(ranked) > 1 \
                and page_score(ranked[-1], weights) < page_score(ranked[0], weights):
            out.append(ranked.pop())
        else:
            out.append(ranked.pop(0))
    return out


def parse_landing_url(url):
    """Dimension extraction for weekly reports; None for non-landing URLs."""
    parts = urlsplit(url or "")
    m = re.search(r"/landing/([a-z0-9-]+)/?", parts.path)
    if not m:
        return None
    slug = m.group(1)
    bits = slug.split("-")
    product = _product_from_slug(slug)
    utm = {k: v for k, v in parse_qsl(parts.query) if k.startswith("utm_")}
    country = bits[-1] if product != "marketplace" else bits[0]
    return {"slug": slug, "country": country, "product": product,
            "service": product if product != "marketplace" else (bits[1] if len(bits) > 1 else "unknown"),
            "city": slug.rsplit("-", 1)[-1], "utm": utm}
