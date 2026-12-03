import html
from pathlib import Path
from string import Template
from urllib.parse import urlparse


ASSET_ROOT = (
    "https://raw.githubusercontent.com/ServiceAppmobi/Working-AI-Agents/main/"
    "serviceapp-sao-paulo-outreach/assets"
)


def _url(value):
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Campaign links must be HTTPS URLs")
    return html.escape(value, quote=True)


def render_campaign(name, category, landing_url, play_url, apple_url, unsubscribe_url):
    template = Template(Path(__file__).with_name("campaign.html").read_text(encoding="utf-8"))
    return template.substitute(
        name=html.escape(name.strip() or "profissional"),
        category=html.escape(category.strip() or "serviços"),
        landing_url=_url(landing_url),
        play_url=_url(play_url),
        apple_url=_url(apple_url),
        unsubscribe_url=_url(unsubscribe_url),
        logo_url=_url(f"{ASSET_ROOT}/logo-heksagon.png"),
        background_url=_url(f"{ASSET_ROOT}/sao-paulo-clean.jpg"),
    )
