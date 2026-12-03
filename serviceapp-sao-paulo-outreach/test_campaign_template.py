import unittest
from html.parser import HTMLParser

from campaign_template import render_campaign


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if tag == "a" and key == "href":
                self.urls.append(value)


class TemplateTests(unittest.TestCase):
    def test_links_and_name_are_rendered_safely(self):
        body = render_campaign(
            '<name & "company">',
            "limpeza & reparos",
            "https://mobile.serviceapp.mobi",
            "https://play.google.com/store/apps/details?id=pl.serviceapp",
            "https://apps.apple.com/ie/app/pl-serviceapp/id1253478797",
            "https://campaign.example/unsubscribe?token=a&other=b",
        )
        parser = Links()
        parser.feed(body)
        self.assertIn("https://mobile.serviceapp.mobi", parser.urls)
        self.assertIn("https://play.google.com/store/apps/details?id=pl.serviceapp", parser.urls)
        self.assertIn("https://apps.apple.com/ie/app/pl-serviceapp/id1253478797", parser.urls)
        self.assertIn("https://campaign.example/unsubscribe?token=a&other=b", parser.urls)
        self.assertIn("&lt;name &amp; &quot;company&quot;&gt;", body)
        self.assertIn("limpeza &amp; reparos", body)
        self.assertIn("$45", body)
        self.assertNotIn("$name", body)
        self.assertIn("assets/logo-heksagon.png", body)
        self.assertIn("assets/sao-paulo-clean.jpg", body)

    def test_rejects_non_https_links(self):
        with self.assertRaises(ValueError):
            render_campaign("A", "limpeza", "javascript:alert(1)", "https://play.example", "https://apple.example", "https://example.com")

    def test_accepts_mailto_unsubscribe_address(self):
        body = render_campaign(
            "A", "limpeza", "https://mobile.serviceapp.mobi", "https://play.example",
            "https://apple.example", "mailto:sender@example.com?subject=Remover%20meu%20email",
        )
        self.assertIn("mailto:sender@example.com?subject=Remover%20meu%20email", body)

    def test_rejects_invalid_mailto_unsubscribe_address(self):
        with self.assertRaises(ValueError):
            render_campaign(
                "A", "limpeza", "https://mobile.serviceapp.mobi", "https://play.example",
                "https://apple.example", "mailto:javascript:alert(1)",
            )


if __name__ == "__main__":
    unittest.main()
