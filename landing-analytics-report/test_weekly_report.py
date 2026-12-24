import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "serviceapp-growth-manager"))
import weekly_report as wr


def test_catalog_helpers_available():
    assert wr.parse_landing_url is not None and wr.compute_weights is not None
    parsed = wr.parse_landing_url(
        "https://www.serviceapp.mobi/landing/recepcionista-ia-ar/"
        "?utm_source=traffic_bot&utm_medium=organic_social"
        "&utm_campaign=serviceapp_ai-receptionist_ar_landing")
    assert parsed["product"] == "ai-receptionist" and parsed["country"] == "ar"


def test_build_report_sections_with_fake_nrql(monkeypatch=None):
    calls = []

    def fake_nrql(api_key, query):
        calls.append(query)
        if "FACET pageUrl" in query and "landing" in query:
            return [{"pageUrl": "https://www.serviceapp.mobi/landing/presupuesto-cl/"
                                 "?utm_source=traffic_bot&utm_medium=organic_social"
                                 "&utm_campaign=serviceapp_presupuesto_cl_landing",
                     "views": 12, "countries": 1}]
        return [{"views": 12, "sessions": 10, "countries": 1, "cities": 1}]

    original = wr.nrql
    wr.nrql = fake_nrql
    try:
        subject, html_body, text_body = wr.build_report("test-key")
    finally:
        wr.nrql = original
    assert "wg produktu" in html_body and "presupuesto" in html_body
    assert "traffic_bot" in html_body
    assert "Wagi" in html_body and "nie przesuwają wag" in text_body  # no metrics -> no invented signal
    assert any("LIMIT 100" in q for q in calls)
