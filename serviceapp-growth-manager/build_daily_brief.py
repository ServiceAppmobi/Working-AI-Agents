#!/usr/bin/env python3
"""Build a São Paulo-focused daily growth brief from existing ServiceApp assets.

This is an orchestration/reporting layer. It does not publish to social networks,
send DMs, contact prospects, or require Meta Developer credentials.
"""
from __future__ import annotations

import ast
import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
TODAY = datetime.now(TZ)
DATE = TODAY.date().isoformat()


def read_constant(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                return ast.literal_eval(node.value)
    raise ValueError(f"Constant {name} not found in {path}")


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    social_media = Path(os.environ["SOCIAL_MEDIA_DIR"])
    social_groups = Path(os.environ["SOCIAL_GROUPS_DIR"])
    comment_dm = Path(os.environ["COMMENT_DM_DIR"])

    reels = read_constant(social_media / "reels_scripts.py", "REELS_BR")
    groups = read_constant(social_media / "instagram_groups.py", "GROUPS")
    services = read_constant(social_media / "traffic_bot.py", "BR_SERVICES")
    landing_base = read_constant(social_media / "traffic_bot.py", "LANDING_BASE")
    rules = load_json(comment_dm / "data" / "rules.json")

    sp_group = next((g for g in groups if "sao paulo" in g.get("city", "").lower()), None)
    if not sp_group:
        raise RuntimeError("The existing Social-Media-Bot has no São Paulo group profile.")

    neighborhoods = ["Vila Mariana", "Moema", "Saúde", "Pinheiros", "Ipiranga", "Aclimação"]
    service_slug, service_label = services[TODAY.toordinal() % len(services)]
    neighborhood = neighborhoods[TODAY.toordinal() % len(neighborhoods)]
    landing_url = f"{landing_base}br-{service_slug}-sao-paulo/"
    play_url = rules.get("appLinks", {}).get("android", "https://play.google.com/store/apps/details?id=pl.serviceapp&pli=1")

    customer_post = (
        f"Precisa de {service_label.lower()} em {neighborhood}, São Paulo? 🔧\n\n"
        "Com o ServiceApp, você cria seu pedido pelo celular e prestadores compatíveis "
        "podem receber a solicitação. Quando um profissional aceita, vocês podem entrar "
        "em contato diretamente.\n\n"
        f"Conheça o aplicativo: {landing_url}\n"
        "Conta oficial ServiceApp"
    )
    provider_post = (
        f"Você trabalha como {service_label.lower()} em São Paulo? 👷\n\n"
        "Receba oportunidades de serviço pela ServiceApp e escolha se deseja aceitar cada pedido. "
        "Sem mensalidade e sem comissão sobre o valor do serviço.\n\n"
        f"Conheça o aplicativo: {landing_url}\n"
        "Conta oficial ServiceApp"
    )

    consumer_reel = (
        f"REELS — CLIENTES (15 segundos)\n"
        f"0–2s: Precisa de {service_label.lower()} em {neighborhood}?\n"
        "3–11s: Crie seu pedido pelo ServiceApp e deixe que profissionais compatíveis recebam a solicitação.\n"
        f"12–15s: Baixe grátis. Link: {landing_url}"
    )
    provider_reel = (
        "REELS — PRESTADORES (15 segundos)\n"
        "0–2s: Você é profissional autônomo em São Paulo?\n"
        "3–11s: Receba pedidos e decida quais oportunidades aceitar. Sem mensalidade e sem comissão sobre o serviço.\n"
        f"12–15s: Conheça o ServiceApp: {landing_url}"
    )

    existing_provider_reel = reels[1] if len(reels) > 1 else "No existing PT-BR provider Reel was found."
    pt_rule = next((r for r in rules.get("rules", []) if r.get("id") == "serviceapp-download-pt-br"), None)
    wa_phone = str(rules.get("whatsapp", {}).get("phone", ""))
    wa_country = wa_phone[:2] if wa_phone else "not configured"

    lines = [
        f"# ServiceApp Growth Brief — São Paulo — {DATE}",
        "",
        f"Generated: {TODAY.strftime('%Y-%m-%d %H:%M %Z')}",
        "",
        "## Today's focus",
        "- Audience: customers and independent service providers",
        f"- Service category: {service_label}",
        f"- Neighborhood angle: {neighborhood}",
        f"- Existing Social-Media-Bot profile: {sp_group.get('name')}",
        "- Existing Social-Groups-Bot scan: public indexed mentions; this brief does not launch a second scan",
        "",
        "## Ready-to-review content (Brazilian Portuguese)",
        "",
        "### Customer post",
        customer_post,
        "",
        "### Provider post",
        provider_post,
        "",
        "### Customer Reel",
        consumer_reel,
        "",
        "### Provider Reel",
        provider_reel,
        "",
        "### Existing Reel asset (reference from Social-Media-Bot)",
        existing_provider_reel.strip(),
        "",
        "## Campaign links",
        f"- São Paulo landing page: {landing_url}",
        f"- Google Play: {play_url}",
        "- Existing Comment-to-DM download page: https://serviceappmobi.github.io/Comment-to-DM-Bot/whatsapp.html?src=growth-manager",
        f"- Existing PT-BR keyword rule present: {'yes' if pt_rule else 'no'}",
        "",
        "## Suggested local tags",
        "#ServiceApp #SaoPaulo #VilaMariana #Moema #Pinheiros #Servicos #PrestadoresDeServico",
        "",
        "## Existing agents — division of work",
        "- Social-Media-Bot: daily content drafts, Reels scripts, traffic/campaign issue and referral prompts. It prepares materials; it does not publish them.",
        "- Social-Groups-Bot: scheduled scan of publicly indexed Facebook/TikTok/WhatsApp mentions and lead notifications. It is not a social-post scheduler.",
        "- Comment-to-DM-Bot: download/QR/Click-to-WhatsApp landing page and GitHub issue-comment rules. It does not send Instagram/Facebook DMs without Meta integration.",
        "- Working-AI-Agents / serviceapp-sao-paulo-outreach: business/provider prospect research, Dataverse CRM and owner-approved email campaigns.",
        "- This Growth Manager: combines existing assets into one São Paulo daily brief; it does not repeat the scans or CRM outreach.",
        "",
        "## Checks and cautions",
        f"- Comment-to-DM WhatsApp contact currently has country calling code +{wa_country}; confirm that this is the intended Brazilian campaign contact before using WhatsApp CTAs.",
        "- Existing Social-Media-Bot and Social-Groups-Bot drafts are not proof of publication. Publish only through approved account access and within each platform's rules.",
        "- Do not claim that a provider is available or that a request will definitely be accepted.",
        "- No Meta Developer account, Instagram/Facebook API token, paid ads, or external message sending is used by this workflow.",
        "",
        "## Manual action checklist",
        "- [ ] Review the customer post and Reel.",
        "- [ ] Review the provider post and Reel.",
        "- [ ] Confirm the WhatsApp contact number before using WhatsApp links.",
        "- [ ] Publish through the normal account interface, where permitted.",
        "- [ ] Record post reach, link clicks, installs and registrations in the campaign tracker.",
        "",
        "## Existing workflow links",
        "- [Social-Media-Bot Actions](https://github.com/ServiceAppmobi/Social-Media-Bot/actions)",
        "- [Social-Groups-Bot Actions](https://github.com/ServiceAppmobi/Social-Groups-Bot/actions)",
        "- [Comment-to-DM-Bot](https://github.com/ServiceAppmobi/Comment-to-DM-Bot)",
        "- [São Paulo Outreach Agent](https://github.com/ServiceAppmobi/Working-AI-Agents/tree/main/serviceapp-sao-paulo-outreach)",
        "",
        "---",
        "This brief is a reviewable campaign pack, not evidence that content was published or that installs occurred.",
    ]
    Path("growth-brief.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Created growth-brief.md for {DATE}; focus={service_label}/{neighborhood}")


if __name__ == "__main__":
    main()
