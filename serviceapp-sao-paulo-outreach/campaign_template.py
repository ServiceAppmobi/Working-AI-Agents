import html
import re
from pathlib import Path
from string import Template
from urllib.parse import urlparse


ASSET_ROOT = (
    "https://raw.githubusercontent.com/ServiceAppmobi/Working-AI-Agents/main/"
    "serviceapp-sao-paulo-outreach/assets"
)


def _url(value, allow_mailto=False):
    parsed = urlparse(value)
    https_url = (
        parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password
    )
    mailto_url = (
        allow_mailto and parsed.scheme == "mailto" and not parsed.netloc
        and re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", parsed.path)
    )
    if not https_url and not mailto_url:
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
        unsubscribe_url=_url(unsubscribe_url, allow_mailto=True),
        logo_url=_url(f"{ASSET_ROOT}/logo-heksagon.png"),
        background_url=_url(f"{ASSET_ROOT}/sao-paulo-clean.jpg"),
    )
