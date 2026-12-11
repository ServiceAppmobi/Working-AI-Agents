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
    if clean_category and clean_category.lower() != "não verificada":
        return f"Novos pedidos de {clean_category} em {clean_city}"
    clean_name = (name or "").strip()
    if clean_name and len(clean_name) <= 35:
        return f"Pedidos de clientes em {clean_city} para {clean_name}"
    return f"Novos pedidos de serviços em {clean_city} — ServiceApp"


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
        f"Olá {clean_name},\n\n"
        f"Estamos expandindo o ServiceApp em {clean_city} e conectando clientes que procuram "
        f"serviços de {clean_category} diretamente a prestadores locais.\n\n"
        "Como funciona para sua empresa:\n"
        "- Cadastro gratuito e sem comissão sobre os serviços fechados.\n"
        "- Pedidos exclusivos: ao aceitar um pedido, os dados do cliente ficam só com você, "
        "sem disputar orçamento com vários concorrentes.\n"
        "- Mais de 500 tipos de serviços residenciais e comerciais na Grande São Paulo.\n\n"
        "Você pode conhecer a plataforma e criar seu perfil profissional em poucos minutos:\n"
        f"Site: {landing_url}\n"
        f"Android (Google Play): {play_url}\n"
        f"iPhone (App Store): {apple_url}\n\n"
        f"Se quiser tirar alguma dúvida ou saber como receber os primeiros pedidos em {clean_city}, "
        "basta responder a este e-mail.\n\n"
        "Abraço,\n"
        "Equipe ServiceApp\n"
        "São Paulo • Brasil\n\n"
        f"Para não receber mais mensagens: {unsubscribe_url}\n"
    )
