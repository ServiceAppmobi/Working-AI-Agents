#!/usr/bin/env python3
"""ServiceApp São Paulo outreach agent. Public code; all contact data lives in Postgres."""
from __future__ import annotations
import os, sys, re, json, html, hashlib, datetime, time
from urllib.parse import urlparse, quote
import requests
import psycopg
from psycopg.rows import dict_row

TZ = datetime.timezone(datetime.timedelta(hours=-3))
TODAY = datetime.datetime.now(TZ).date().isoformat()
MAX_DAILY_COLLECT = 20
MAX_DAILY_SEND = 10
SEARCH_QUERIES = [
    "prestadores de serviços São Paulo eletricista encanador limpeza empresa contato email",
    "empresa manutenção residencial São Paulo contato email prestador",
    "serviços reformas São Paulo MEI contato comercial email",
    "empresa limpeza São Paulo atendimento contato email",
    "eletricista hidráulica São Paulo empresa contato telefone WhatsApp",
]
GENERIC_LOCAL = {"contato","contact","comercial","atendimento","vendas","info","orcamento","orçamento","servicos","service","administrativo","office","hello","suporte"}
PERSONAL_DOMAINS = {"gmail.com","hotmail.com","outlook.com","yahoo.com","icloud.com","live.com","aol.com","proton.me","protonmail.com"}
EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
PHONE_RE = re.compile(r"(?:\+?55\s*)?(?:\(?\d{2}\)?\s*)?(?:9?\d{4})[- .]?\d{4}")
RESEND_API = "https://api.resend.com"

def db():
    url=os.getenv("DATABASE_URL","").strip()
    if not url: raise RuntimeError("DATABASE_URL missing (Render Postgres external connection string)")
    # normalize Render's postgres:// URL for psycopg v3; SSL required on hosted DB.
    return psycopg.connect(url, sslmode=os.getenv("PGSSLMODE","require"), row_factory=dict_row)

def init():
    with db() as c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS outreach_contacts(
          id BIGSERIAL PRIMARY KEY, company TEXT NOT NULL, category TEXT, city TEXT DEFAULT 'São Paulo',
          email TEXT, phone TEXT, whatsapp_public BOOLEAN DEFAULT FALSE, source_url TEXT NOT NULL,
          source_title TEXT, classification TEXT NOT NULL DEFAULT 'business_provider',
          confidence REAL DEFAULT 0, status TEXT NOT NULL DEFAULT 'new',
          discovered_at TIMESTAMPTZ DEFAULT now(), last_sent_at TIMESTAMPTZ,
          resend_id TEXT, delivery_status TEXT, bounce_reason TEXT,
          suppressed BOOLEAN DEFAULT FALSE, suppression_reason TEXT,
          UNIQUE(email), UNIQUE(source_url,email)
        );
        CREATE TABLE IF NOT EXISTS outreach_campaigns(
          id BIGSERIAL PRIMARY KEY, campaign_date DATE UNIQUE NOT NULL, status TEXT NOT NULL DEFAULT 'proposed',
          created_at TIMESTAMPTZ DEFAULT now(), approved_at TIMESTAMPTZ, sent_count INT DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS outreach_campaign_contacts(
          campaign_id BIGINT REFERENCES outreach_campaigns(id) ON DELETE CASCADE,
          contact_id BIGINT REFERENCES outreach_contacts(id),
          status TEXT NOT NULL DEFAULT 'proposed', PRIMARY KEY(campaign_id,contact_id)
        );
        CREATE TABLE IF NOT EXISTS outreach_events(
          id BIGSERIAL PRIMARY KEY, event_id TEXT UNIQUE, email TEXT, event_type TEXT,
          event_time TIMESTAMPTZ, raw_type TEXT
        );
        CREATE INDEX IF NOT EXISTS outreach_contacts_status_idx ON outreach_contacts(status,suppressed);
        """)

def normalize_email(e):
    return e.strip().lower().rstrip(".,;:") if e else None

def business_email(e):
    e=normalize_email(e)
    if not e or "@" not in e: return False
    local,domain=e.split("@",1)
    if domain in PERSONAL_DOMAINS: return False
    # Keep generic/role-based inboxes only; avoid guessed personal mailbox addresses.
    local_clean=re.sub(r"[^a-z]","",local.lower())
    return any(term in local_clean for term in GENERIC_LOCAL) or local_clean in GENERIC_LOCAL

def business_phone(p):
    digits=re.sub(r"\D","",p or "")
    if digits.startswith("55"): digits=digits[2:]
    return digits if 10<=len(digits)<=11 else None

def fetch_page(url):
    try:
        r=requests.get(url,timeout=12,headers={"User-Agent":"ServiceApp Outreach Research/1.0 (public business contact review)"})
        if r.status_code==200 and len(r.text)<1_000_000: return r.text
    except Exception: pass
    return ""

def extract_candidates(text, url, title, snippet):
    emails={normalize_email(e) for e in EMAIL_RE.findall(text+" "+snippet)}
    emails={e for e in emails if business_email(e)}
    # Require source website domain to match email domain; avoid directory/search-result email leakage.
    site_domain=(urlparse(url).hostname or "").lower().removeprefix("www.")
    emails={e for e in emails if e.split("@",1)[1].lower()==site_domain}
    phones={business_phone(p) for p in PHONE_RE.findall(text+" "+snippet)}
    phones={p for p in phones if p}
    # Conservative classification: source must identify a business/service provider, not a consumer asking for help.
    business_words=("empresa","serviços","servicos","prestador","profissional","eletric","hidrául","hidraul","limpeza","reforma","manutenção","manutencao","constru")
    joined=(title+" "+snippet+" "+text[:4000]).lower()
    is_provider=any(w in joined for w in business_words)
    if not is_provider: return []
    whatsapp_public=("whatsapp" in joined or "wa.me" in joined or "whats" in joined)
    results=[]
    for e in emails:
        results.append({"email":e,"phone":next(iter(phones),None),"whatsapp":whatsapp_public,
          "company":title[:200] or urlparse(url).netloc,"category":"serviços gerais",
          "source_url":url,"source_title":title[:250],"confidence":0.65})
    return results

def collect():
    init()
    api=os.getenv("TAVILY_API_KEY")
    if not api: raise RuntimeError("TAVILY_API_KEY missing")
    added=0
    with db() as cdb:
        already=cdb.execute("SELECT count(*) AS n FROM outreach_contacts WHERE date(discovered_at AT TIME ZONE 'America/Sao_Paulo')=%s",(TODAY,)).fetchone()["n"]
    remaining=max(0,MAX_DAILY_COLLECT-already)
    for q in SEARCH_QUERIES:
        if added>=remaining: break
        payload={"api_key":api,"query":q+" São Paulo SP","search_depth":"basic","max_results":10,"include_answer":False}
        try:
            resp=requests.post("https://api.tavily.com/search",json=payload,timeout=30)
            resp.raise_for_status(); results=resp.json().get("results",[])
        except Exception as e:
            print("Search query failed:",str(e)[:200]); continue
        for item in results:
            if added>=remaining: break
            url=item.get("url","")
            if not url.startswith("https://") and not url.startswith("http://"): continue
            title=item.get("title","") or urlparse(url).netloc
            snippet=item.get("content","") or ""
            page=fetch_page(url)
            for candidate in extract_candidates(page,url,title,snippet):
                try:
                    with db() as c:
                        inserted=c.execute("""INSERT INTO outreach_contacts(company,category,email,phone,whatsapp_public,source_url,source_title,classification,confidence,status)
                          VALUES(%s,%s,%s,%s,%s,%s,%s,'business_provider',%s,'new')
                          ON CONFLICT(email) DO NOTHING RETURNING id""",
                          (candidate["company"],candidate["category"],candidate["email"],candidate["phone"],candidate["whatsapp"],candidate["source_url"],candidate["source_title"],candidate["confidence"])).fetchone()
                    if inserted:
                        added+=1
                except Exception as e:
                    # Unique constraint prevents duplicates; ignore candidate-level failures.
                    print("Candidate skipped due to duplicate or database validation.")
                if added>=remaining: break
    print(f"Collected candidates: {added} (daily cap {MAX_DAILY_COLLECT})")

def email_html(rows, campaign_date, approve_url):
    play=os.getenv("APP_PLAY_URL") or "https://play.google.com/store/apps/details?id=pl.serviceapp"
    apple=os.getenv("APP_APPLE_URL") or "https://serviceapp.mobi"
    logo=os.getenv("APP_LOGO_URL","")
    table=[]
    for i,r in enumerate(rows,1):
        wa=""
        if r["phone"] and r["whatsapp_public"]:
            msg=f"Olá {r['company']}, conhecemos seu serviço em São Paulo. O ServiceApp ajuda prestadores a receber solicitações de clientes, sem mensalidade ou comissão. Se tiver interesse, veja o app: {play}"
            wa=f'<a href="https://wa.me/55{r["phone"]}?text={quote(msg)}">Abrir WhatsApp com mensagem pronta</a>'
        table.append(f"""<tr><td style="padding:12px;border-bottom:1px solid #e5e7eb">{i}</td>
        <td style="padding:12px;border-bottom:1px solid #e5e7eb"><b>{html.escape(r['company'])}</b><br><small>{html.escape(r['category'] or 'Serviços')}</small></td>
        <td style="padding:12px;border-bottom:1px solid #e5e7eb">{html.escape(r['email'])}</td>
        <td style="padding:12px;border-bottom:1px solid #e5e7eb"><a href="{html.escape(r['source_url'])}">Fonte</a><br>{wa}</td></tr>""")
    return f"""<!doctype html><html><body style="margin:0;background:#f3f6fb;font-family:Arial,sans-serif;color:#14243a">
    <div style="max-width:760px;margin:24px auto;background:#fff;border-radius:16px;overflow:hidden">
    <header style="background:#1559c9;color:white;padding:28px">{f'<img src="{logo}" alt="ServiceApp" style="height:42px;max-width:180px">' if logo else '<div style="font-size:26px;font-weight:bold;letter-spacing:1px">ServiceApp</div>'}
    <h1 style="font-size:24px">São Paulo — contatos para revisar</h1><p>{campaign_date} · {len(rows)} candidatos</p></header>
    <div style="padding:24px"><p>Revise os candidatos. Esta lista inclui contatos públicos de negócios e exige revisão legal/marketing antes de envio.</p>
    <table style="width:100%;border-collapse:collapse;font-size:14px"><thead><tr style="background:#eef4ff"><th style="padding:10px">#</th><th>Empresa</th><th>Email</th><th>Fonte / WhatsApp</th></tr></thead><tbody>{''.join(table)}</tbody></table>
    <div style="margin:28px 0;padding:20px;background:#eef4ff;border-radius:12px"><h2>Prévia da mensagem</h2>
    <p>Olá, tudo bem? Encontramos sua empresa em São Paulo e gostaríamos de apresentar o ServiceApp, uma plataforma que conecta prestadores de serviços a clientes. Prestadores recebem solicitações exclusivas, sem mensalidade e sem comissão. Se for do seu interesse, veja os links:</p>
    <p><a style="display:inline-block;background:#1559c9;color:#fff;padding:12px 18px;border-radius:8px;text-decoration:none" href="{play}">Google Play</a> &nbsp; <a style="display:inline-block;background:#1559c9;color:#fff;padding:12px 18px;border-radius:8px;text-decoration:none" href="{apple}">{'App Store' if os.getenv('APP_APPLE_URL') else 'App Store — link informativo provisório'}</a></p>
    <small>Include a clear opt-out in the actual email; use an unsubscribe mailbox and honor requests.</small></div>
    <a href="{approve_url}" style="display:inline-block;background:#1559c9;color:white;text-decoration:none;font-weight:bold;padding:16px 22px;border-radius:8px">APPROVE &amp; SEND — open GitHub Actions</a>
    <p style="font-size:12px;color:#667085">The link opens the workflow page. In GitHub, review the run and press Run workflow to confirm. The email link itself does not send anything.</p></div></div></body></html>"""

def resend_send(to, subject, html_body, text_body=None):
    key=os.getenv("RESEND_API_KEY"); sender=os.getenv("EMAIL_FROM")
    if not key or not sender: raise RuntimeError("RESEND_API_KEY and EMAIL_FROM required")
    payload={"from":sender,"to":[to],"subject":subject,"html":html_body}
    if text_body: payload["text"]=text_body
    r=requests.post(RESEND_API+"/emails",headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"},json=payload,timeout=30)
    r.raise_for_status(); return r.json()

def propose():
    init()
    with db() as c:
        existing=c.execute("SELECT id,status FROM outreach_campaigns WHERE campaign_date=%s",(TODAY,)).fetchone()
        if existing and existing["status"] in ("sent","sending"):
            print("Today's campaign is already sent or sending; proposal will not reset it."); return
        rows=c.execute("""SELECT id,company,category,email,phone,whatsapp_public,source_url FROM outreach_contacts
          WHERE status='new' AND suppressed=false AND email IS NOT NULL AND city='São Paulo'
          ORDER BY discovered_at LIMIT 10""").fetchall()
        if not rows:
            print("No eligible contacts for proposal."); return
        c.execute("INSERT INTO outreach_campaigns(campaign_date,status) VALUES(%s,'proposed') ON CONFLICT(campaign_date) DO UPDATE SET status='proposed' RETURNING id",(TODAY,))
        campaign_id=c.fetchone()["id"]
        c.execute("DELETE FROM outreach_campaign_contacts WHERE campaign_id=%s",(campaign_id,))
        for r in rows:
            c.execute("INSERT INTO outreach_campaign_contacts(campaign_id,contact_id,status) VALUES(%s,%s,'proposed')",(campaign_id,r["id"]))
    actions_url=f"https://github.com/{os.getenv('GITHUB_REPOSITORY','ServiceAppmobi/Working-AI-Agents')}/actions/workflows/serviceapp-sp-send.yml"
    htmlbody=email_html(rows,TODAY,actions_url)
    admin=os.getenv("ADMIN_EMAIL")
    if not admin: raise RuntimeError("ADMIN_EMAIL missing")
    resend_send(admin,f"ServiceApp São Paulo — {len(rows)} contatos para revisar ({TODAY})",htmlbody,
      "Review the proposed campaign in the HTML email, then open the GitHub Actions send workflow and run it manually.")
    print(f"Approval proposal emailed to administrator for {len(rows)} contacts. No outbound campaign email sent.")

def send_campaign():
    init()
    with db() as c:
        campaign=c.execute("SELECT id,status FROM outreach_campaigns WHERE campaign_date=%s",(TODAY,)).fetchone()
        if not campaign: raise RuntimeError("No proposal for today. Run collect/propose first.")
        campaign_id=campaign["id"]; status=campaign["status"]
        if status in ("sent","sending"): raise RuntimeError("Campaign already sent or currently sending; refusing repeat send.")
        c.execute("UPDATE outreach_campaigns SET status='sending' WHERE id=%s",(campaign_id,))
        rows=c.execute("""SELECT x.contact_id, a.company,a.category,a.email,a.source_url
          FROM outreach_campaign_contacts x JOIN outreach_contacts a ON a.id=x.contact_id
          WHERE x.campaign_id=%s AND x.status='proposed' AND a.suppressed=false AND a.status='new'
          ORDER BY x.contact_id LIMIT 10""",(campaign_id,)).fetchall()
        # Day cap is enforced using DB counts; campaign sends only once.
        count=c.execute("SELECT count(*) FROM outreach_contacts WHERE date(last_sent_at AT TIME ZONE 'America/Sao_Paulo')=%s",(TODAY,)).fetchone()["count"]
        if count>=MAX_DAILY_SEND: raise RuntimeError("Daily email cap reached.")
        rows=rows[:MAX_DAILY_SEND-count]
        if not rows: raise RuntimeError("No unsuppressed proposed contacts.")
    play=os.getenv("APP_PLAY_URL","https://play.google.com/store/apps/details?id=pl.serviceapp")
    apple=os.getenv("APP_APPLE_URL","https://serviceapp.mobi")
    sent=0
    for r in rows:
        # Basic role-mail check repeated at send time, fail closed.
        if not business_email(r["email"]): print("Skipped non-role/business email"); continue
        body=f"""<div style="font-family:Arial,sans-serif;color:#1b2b45;max-width:620px;margin:auto">
        <h2>Conheça o ServiceApp</h2><p>Olá, tudo bem?</p><p>Encontramos sua empresa em São Paulo por meio de uma fonte pública. O ServiceApp conecta prestadores de serviços a clientes e permite receber solicitações exclusivas, sem mensalidade e sem comissão.</p>
        <p>Se tiver interesse, conheça o aplicativo:</p><p><a href="{play}" style="background:#1559c9;color:#fff;padding:12px 18px;border-radius:8px;text-decoration:none">Google Play</a> &nbsp; <a href="{apple}" style="background:#1559c9;color:#fff;padding:12px 18px;border-radius:8px;text-decoration:none">App Store</a></p>
        <p>Se não quiser receber novas mensagens, responda “não tenho interesse” ou “remover”. Respeitaremos sua solicitação.</p><p>Equipe ServiceApp</p></div>"""
        try:
            result=resend_send(r["email"],"ServiceApp — solicitações de serviços sem mensalidade",body)
            with db() as c:
                c.execute("UPDATE outreach_contacts SET status='sent',last_sent_at=now(),resend_id=%s,delivery_status='sent' WHERE id=%s",(result.get("id"),r["contact_id"]))
                c.execute("UPDATE outreach_campaign_contacts SET status='sent' WHERE campaign_id=%s AND contact_id=%s",(campaign_id,r["contact_id"]))
            sent+=1; time.sleep(2)
        except Exception:
            print("Send error: provider rejected or failed; recipient details withheld.")
            with db() as c: c.execute("UPDATE outreach_campaign_contacts SET status='failed' WHERE campaign_id=%s AND contact_id=%s",(campaign_id,r["contact_id"]))
    with db() as c:
        c.execute("UPDATE outreach_campaigns SET status='sent',approved_at=now(),sent_count=%s WHERE id=%s",(sent,campaign_id))
    resend_send(os.getenv("ADMIN_EMAIL"),f"ServiceApp campaign send report — {sent}/{len(rows)} sent ({TODAY})",
       f"<p>Sent: <b>{sent}</b> of {len(rows)} approved contacts.</p><p>Failures were recorded and will not be automatically retried.</p>")
    print(f"Campaign sent: {sent}/{len(rows)}")

def sync_events():
    init()
    key=os.getenv("RESEND_API_KEY")
    if not key: raise RuntimeError("RESEND_API_KEY missing")
    # Fetch recent events through Resend; the API supports paginated event listings.
    url=RESEND_API+"/events"
    params={"limit":100}
    total=0
    while url:
        r=requests.get(url,headers={"Authorization":"Bearer "+key},params=params,timeout=30)
        r.raise_for_status(); data=r.json()
        events=data.get("data",[])
        for ev in events:
            et=ev.get("type","")
            recipient=ev.get("data",{}).get("to") or ev.get("to") or []
            email=(recipient[0] if isinstance(recipient,list) and recipient else recipient if isinstance(recipient,str) else None)
            eid=ev.get("id")
            created=ev.get("created_at")
            if not email: continue
            try:
                with db() as c:
                    c.execute("INSERT INTO outreach_events(event_id,email,event_type,event_time,raw_type) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(event_id) DO NOTHING",(eid,email,et,created,et))
                    if et in ("email.bounced","email.complained"):
                        reason=et
                        c.execute("UPDATE outreach_contacts SET suppressed=true,status='inactive',suppression_reason=%s,delivery_status=%s WHERE email=%s",(reason,et,email))
                    elif et=="email.delivered":
                        c.execute("UPDATE outreach_contacts SET delivery_status='delivered' WHERE email=%s",(email,))
                    total+=1
            except Exception: pass
        next_url=data.get("next")
        url=next_url if next_url else None
        params=None
    print(f"Resend events processed: {total}")

if __name__=="__main__":
    command=sys.argv[1] if len(sys.argv)>1 else "help"
    {"collect":collect,"propose":propose,"send":send_campaign,"sync":sync_events}.get(command,lambda: print("Usage: agent.py collect|propose|send|sync"))()
