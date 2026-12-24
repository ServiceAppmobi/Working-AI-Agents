import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from landing_catalog import (compute_weights, order_pages, pages_from_generator,
                             pages_from_manifest, parse_landing_url, product_pages,
                             utm_url, weight_for)

ROOT = Path(__file__).resolve().parents[3]


def test_product_pages_south_america():
    pages = product_pages()
    assert len(pages) == 24  # 12 SA countries x 2 products
    slugs = {p["slug"] for p in pages}
    assert "recepcionista-ia-br" in slugs
    assert "presupuesto-cl" in slugs
    assert "ai-receptionist-sr" in slugs
    assert {p["product"] for p in pages} == {"ai-receptionist", "presupuesto"}


def test_manifest_flexible_schema():
    pages = pages_from_manifest({"pages": [
        {"slug": "ar-plomero-buenos-aires", "country_code": "AR", "service": "plumber",
         "city": "buenos-aires", "lang": "es-AR"},
        {"path": "landing/presupuesto-cl/", "kind": "presupuesto", "country": "CL", "lang": "es-CL"},
        {"path": "landing/recepcionista-ia-br/", "kind": "receptionist", "country": "BR", "lang": "pt-BR"},
    ]})
    assert pages[0]["country"] == "ar" and pages[0]["lang"] == "es"
    assert pages[1]["product"] == "presupuesto" and pages[1]["country"] == "cl"
    assert pages[2]["product"] == "ai-receptionist" and pages[2]["slug"] == "recepcionista-ia-br"


def test_generator_variants_if_present():
    gen = ROOT / "social-groups" / "generate_landing.py"
    if not gen.exists():
        return
    pages = pages_from_generator(gen)
    assert len(pages) > 175  # Americas expansion beyond live BR+MX
    assert {p["country"] for p in pages} >= {"br", "mx", "ar", "us", "ca", "sr"}
    assert any(p["slug"] == "br-encanador-sao-paulo" for p in pages)
    assert any(p["slug"] == "mx-plomero-ciudad-de-mexico" for p in pages)


def test_utm_per_product_country():
    url = utm_url("https://www.serviceapp.mobi/landing/presupuesto-cl/",
                  "presupuesto", "cl", "presupuesto", "santiago", "instagram_reels")
    assert "utm_source=instagram" in url
    assert "utm_campaign=serviceapp_presupuesto_cl_landing" in url
    assert "utm_content=presupuesto_santiago_reels" in url


def test_weights_insufficient_and_bounded():
    assert weight_for(10, 10, 10)[0] == 1.0          # too few sessions
    assert weight_for(100, 0, 0)[0] == 0.5           # no CTA
    assert weight_for(100, 10, 0)[0] == 1.0          # 10% CTA
    assert weight_for(100, 90, 90)[0] == 2.0         # capped
    w = compute_weights([
        {"product": "presupuesto", "country": "cl", "service": "presupuesto",
         "city": "santiago", "sessions": 200, "cta_clicks": 40, "key_events": 5},
        {"product": "marketplace", "country": "br", "service": "plumber",
         "city": "sao-paulo", "sessions": 5, "cta_clicks": 5, "key_events": 0},
    ])
    assert w["weights"]["country"]["cl"] > 1.0
    assert w["weights"]["country"]["br"] == 1.0      # insufficient evidence
    assert compute_weights([])["measurable"] is False


def test_order_exploration():
    pages = product_pages()
    weights = {"weights": {"country": {"br": 2.0, "ve": 0.25}}}
    ordered = order_pages(pages, weights)
    assert len(ordered) == len(pages)
    assert ordered[0]["country"] == "br"
    assert ordered[4]["country"] == "ve"             # exploration slot


def test_parse_landing_url():
    parsed = parse_landing_url(
        "https://www.serviceapp.mobi/landing/recepcionista-ia-br/"
        "?utm_source=traffic_bot&utm_medium=organic_social"
        "&utm_campaign=serviceapp_ai-receptionist_br_landing")
    assert parsed["product"] == "ai-receptionist" and parsed["country"] == "br"
    assert parsed["utm"]["utm_source"] == "traffic_bot"
    assert parse_landing_url("https://serviceapp.mobi/") is None
