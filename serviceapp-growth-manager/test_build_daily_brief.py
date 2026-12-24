import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_daily_brief import audit_html
from landing_catalog import page

GOOD = """<html lang="es-CL"><head><title>Presupuesto en Santiago | ServiceApp</title>
<meta name="description" content="x">
<link rel="canonical" href="https://www.serviceapp.mobi/landing/presupuesto-cl/">
<link rel="alternate" hreflang="es" href="https://www.serviceapp.mobi/landing/presupuesto-cl/">
</head><body>ServiceApp
<a href="https://play.google.com/store/apps/details?id=pl.serviceapp">Play</a>
<a href="https://apps.apple.com/app/id1253478797">iPhone</a>
<a href="https://mobile.serviceapp.mobi">App</a></body></html>"""


def test_audit_no_ga_is_reported_not_invented():
    p = page("presupuesto-cl", "cl", "presupuesto", "santiago",
             product="presupuesto", lang="es")
    r = audit_html(p, 200, "text/html", GOOD, [p["url"]])
    assert r["issues"] == [] and r["analytics"] is False and r["ga_ids"] == []
    assert r["in_sitemap"] is True and r["hreflang"] == 1


def test_audit_expected_ga_mismatch_and_noindex():
    p = page("recepcionista-ia-br", "br", "ai-receptionist", "sao-paulo",
             product="ai-receptionist", lang="pt")
    html = GOOD.replace("</head>", '<meta name="robots" content="noindex"></head>')
    r = audit_html(p, 200, "text/html", html, [], expected_ga="G-TESTONLY123")
    assert "robots noindex" in r["issues"]
    assert "configured GA measurement ID not present on page" in r["issues"]
    assert any("receptionist.serviceapp.mobi" in n for n in r["notes"])


def test_audit_404_product_page():
    p = page("presupuesto-uy", "uy", "presupuesto", "montevideo",
             product="presupuesto", lang="es")
    r = audit_html(p, 404, "text/html", "", [])
    assert r["issues"] == ["HTTP 404"] and r["analytics"] is False
