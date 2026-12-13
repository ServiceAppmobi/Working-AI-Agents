import html
import re
from pathlib import Path
from string import Template
from urllib.parse import urlparse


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


def _display_category(category):
    clean = (category or "").strip()
    if not clean or clean.lower() == "não verificada":
        return "manutenção e serviços"
    return clean


def _display_city(city):
    return (city or "").strip() or "São Paulo"


def render_campaign_subject(name, category, city="São Paulo"):
    clean_city = _display_city(city)
    clean_category = (category or "").strip()
    clean_name = (name or "").strip()
    if clean_category and clean_category.lower() != "não verificada":
        if clean_name and len(clean_name) <= 30:
            return f"{clean_name}: pedidos de {clean_category} em {clean_city}"
        return f"Pedidos de {clean_category} em {clean_city}"
    if clean_name and len(clean_name) <= 35:
        return f"Pedidos de clientes em {clean_city} para {clean_name}"
    return f"Pedidos de serviços em {clean_city} — ServiceApp"


def render_campaign(name, category, landing_url, play_url, apple_url, unsubscribe_url, city="São Paulo"):
    template = Template(Path(__file__).with_name("campaign.html").read_text(encoding="utf-8"))
    return template.substitute(
        name=html.escape((name or "").strip() or "profissional"),
        category=html.escape(_display_category(category)),
        city=html.escape(_display_city(city)),
        landing_url=_url(landing_url),
        play_url=_url(play_url),
        apple_url=_url(apple_url),
        unsubscribe_url=_url(unsubscribe_url, allow_mailto=True),
    )


def render_campaign_text(name, category, landing_url, play_url, apple_url, unsubscribe_url, city="São Paulo"):
    _url(landing_url)
    _url(play_url)
    _url(apple_url)
    _url(unsubscribe_url, allow_mailto=True)
    clean_name = (name or "").strip() or "profissional"
    clean_category = _display_category(category)
    clean_city = _display_city(city)
    return (
        f"Olá, equipe {clean_name},\n\n"
        f"Sou da ServiceApp. Estamos reunindo prestadores de {clean_category} em {clean_city} "
        "para atender pedidos de clientes da região pelo aplicativo.\n\n"
        "Se fizer sentido para vocês, o perfil da empresa pode ser criado aqui:\n"
        f"{landing_url}\n\n"
        "Prefere que eu explique por aqui como os pedidos chegam? É só responder a este e-mail.\n\n"
        "Atenciosamente,\n"
        "Equipe ServiceApp\n"
        "ServiceApp • São Paulo, Brasil\n\n"
        "Você recebeu esta mensagem porque o contato comercial da empresa está publicado na internet.\n"
        f"Para não receber mais mensagens: {unsubscribe_url}\n"
    )
