import unittest
from html.parser import HTMLParser

from campaign_template import render_campaign, render_campaign_subject, render_campaign_text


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
            city="Guarulhos",
        )
        parser = Links()
        parser.feed(body)
        self.assertIn("https://mobile.serviceapp.mobi", parser.urls)
        self.assertNotIn("https://play.google.com/store/apps/details?id=pl.serviceapp", parser.urls)
        self.assertNotIn("https://apps.apple.com/ie/app/pl-serviceapp/id1253478797", parser.urls)
        self.assertIn("https://campaign.example/unsubscribe?token=a&other=b", parser.urls)
        self.assertIn("&lt;name &amp; &quot;company&quot;&gt;", body)
        self.assertIn("limpeza &amp; reparos", body)
        self.assertIn("Guarulhos", body)
        self.assertNotIn("$name", body)
        self.assertNotIn("$45", body)
        self.assertNotIn("raw.githubusercontent.com", body)
        self.assertNotIn("APP LAUNCH", body)
        self.assertIn("https://serviceapp.mobi/favicon.jpg", body)
        self.assertIn('alt="ServiceApp"', body)
        self.assertIn("Baixar o aplicativo grátis", body)
        self.assertNotIn(">mobile.serviceapp.mobi<", body)

    def test_plain_text_and_subject_match_campaign_details(self):
        text = render_campaign_text(
            "Elétrica Silva",
            "elétrica",
            "https://mobile.serviceapp.mobi",
            "https://play.google.com/store/apps/details?id=pl.serviceapp",
            "https://apps.apple.com/ie/app/pl-serviceapp/id1253478797",
            "mailto:office@serviceapp.mobi?subject=Remover%20meu%20email",
            city="Osasco",
        )
        self.assertIn("Olá, equipe Elétrica Silva,", text)
        self.assertIn("Osasco", text)
        self.assertIn("elétrica", text)
        self.assertIn("https://mobile.serviceapp.mobi", text)
        self.assertIn("mailto:office@serviceapp.mobi?subject=Remover%20meu%20email", text)
        self.assertEqual(
            render_campaign_subject("Elétrica Silva", "elétrica", "Osasco"),
            "Elétrica Silva: pedidos de elétrica em Osasco",
        )
        self.assertEqual(
            render_campaign_subject("Elétrica Silva", "não verificada", "Osasco"),
            "Pedidos de clientes em Osasco para Elétrica Silva",
        )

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

