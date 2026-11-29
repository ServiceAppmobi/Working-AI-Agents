#!/usr/bin/env python3
"""ServiceApp outreach CRM-first agent."""
import os,sys,re,html,datetime,time,json,base64,hmac,hashlib
from urllib.parse import urlparse,quote
import requests
TZ=datetime.timezone(datetime.timedelta(hours=-3));TODAY=datetime.datetime.now(TZ).date().isoformat()
MAX_DAILY=20;MAX_SEND=10;RESEND="https://api.resend.com"
QUERIES=["prestadores de serviços São Paulo eletricista encanador limpeza empresa contato email","empresa manutenção residencial São Paulo contato email prestador","serviços reformas São Paulo MEI contato comercial email","empresa limpeza São Paulo atendimento contato email","eletricista hidráulica São Paulo empresa contato telefone WhatsApp","pintor marceneiro gesseiro São Paulo empresa orçamento email","ar condicionado instalação manutenção São Paulo empresa contato email","jardinagem dedetização serviços São Paulo empresa contato comercial","montador móveis assistência técnica São Paulo empresa email","reformas construção pequenos reparos São Paulo prestador contato email"]
ROLE={"contato","contact","comercial","atendimento","vendas","info","orcamento","orçamento","servicos","service","administrativo","office","hello","suporte"}
PERSONAL={"gmail.com","hotmail.com","outlook.com","yahoo.com","icloud.com","live.com","aol.com","proton.me","protonmail.com"}
EMAIL=re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}",re.I);PHONE=re.compile(r"(?:\+?55\s*)?(?:\(?\d{2}\)?\s*)?(?:9?\d{4})[- .]?\d{4}")
def base():
 u=os.getenv("DATAVERSE_URL","").strip().rstrip("/")
 if not u:raise RuntimeError("DATAVERSE_URL missing")
 return u+"/api/data/v9.2"
def fld(name):
 prefix=os.getenv("CRM_FIELD_PREFIX","cr841_")
 publisher=os.getenv("CRM_PUBLISHER_PREFIX","new_")
 logical=os.getenv("CRM_FIELD_CITY",prefix+"displayname") if name=="city" else prefix+"serviceapp"+name
 return logical if logical.startswith(publisher) else publisher+logical
def token():
 tenant=os.getenv("DATAVERSE_TENANT_ID");client=os.getenv("DATAVERSE_CLIENT_ID");secret=os.getenv("DATAVERSE_CLIENT_SECRET");org=os.getenv("DATAVERSE_URL","").rstrip("/")
 if not all([tenant,client,secret,org]):raise RuntimeError("Missing DATAVERSE_URL/TENANT_ID/CLIENT_ID/CLIENT_SECRET")
 r=requests.post(f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",data={"client_id":client,"client_secret":secret,"grant_type":"client_credentials","scope":org+"/.default"},timeout=30);r.raise_for_status();return r.json()["access_token"]
def api(method,path,payload=None,params=None):
 h={"Authorization":"Bearer "+token(),"Accept":"application/json","OData-Version":"4.0","OData-MaxVersion":"4.0","Content-Type":"application/json"}
 r=requests.request(method,base()+path,headers=h,json=payload,params=params,timeout=45)
 if r.status_code not in (200,201,204):raise RuntimeError(f"Dataverse HTTP {r.status_code}: {r.text[:500]}")
 return r.json() if r.text else {}
def test_crm():
 access=token()
 h={"Authorization":"Bearer "+access,"Accept":"application/json","OData-Version":"4.0","OData-MaxVersion":"4.0"}
 r=requests.get(base()+"/leads",headers=h,params={"$select":"leadid","$top":"1"},timeout=30)
 if r.status_code!=200:raise RuntimeError(f"Dataverse HTTP {r.status_code}: {r.text[:500]}")
 print("Dataverse connection: OK")
 print("Lead table read permission: OK")
 meta_url=base()+"/EntityDefinitions(LogicalName='lead')/Attributes"
 actual=set();custom=[]
 while meta_url:
  meta=requests.get(meta_url,headers=h,params={"$select":"LogicalName","$top":"5000"} if "?" not in meta_url else None,timeout=30)
  if meta.status_code!=200:raise RuntimeError(f"Lead metadata HTTP {meta.status_code}: {meta.text[:500]}")
  page=meta.json()
  for a in page.get("value",[]):
   logical=next((v for k,v in a.items() if k.lower()=="logicalname"),None)
   if logical:
    actual.add(logical.lower())
    if str(logical).lower().startswith("new_cr841_"):custom.append(str(logical))
  meta_url=page.get("@odata.nextLink")
 expected={fld(x).lower() for x in ["city","category","sourceurl","whatsapppublic","status","discoveredat","confidence","suppressed","suppressionreason","deliverystatus","lastsentat","resendid"]}
 missing=sorted(expected-actual)
 print(f"Lead metadata attributes read: {len(actual)}")
 print("ServiceApp custom columns detected: "+(", ".join(sorted(x for x in actual if x.startswith("new_cr841_"))) or "none"))
 print("Sample logical names: "+", ".join(sorted(actual)[:35]))
 if missing:raise RuntimeError("Expected columns not matched: "+", ".join(missing))
 print("All 12 ServiceApp Lead columns: OK")
 print("No records created or emails sent.")
def get_email(e):
 e=e.replace("'","''");return api("GET","/leads",params={"$filter":f"emailaddress1 eq '{e}'","$select":"leadid,emailaddress1","$top":"1"}).get("value",[])
def leads_today(status=None):
 filt=f"{fld('discoveredat')} eq '{TODAY}'"
 if status:filt+=f" and {fld('status')} eq '{status}'"
 sel="leadid,companyname,emailaddress1,telephone1,websiteurl,"+",".join(fld(x) for x in ["city","category","sourceurl","whatsapppublic","status","suppressed","confidence","resendid","lastsentat","deliverystatus"])
 return api("GET","/leads",params={"$filter":filt,"$select":sel,"$top":"100"}).get("value",[])
def update(id,p):api("PATCH",f"/leads({id})",p)
def role_email(e):
 if not e or "@" not in e:return False
 local,domain=e.lower().split("@",1)
 return domain not in PERSONAL and any(x in re.sub("[^a-z]","",local) for x in ROLE)
def normphone(p):
 d=re.sub("\\D","",p or "")
 if d.startswith("55"):d=d[2:]
 return d if 10<=len(d)<=11 else None
def getpage(url):
 try:
  r=requests.get(url,timeout=12,headers={"User-Agent":"ServiceApp Outreach Research/1.0"});return r.text if r.status_code==200 and len(r.text)<1000000 else ""
 except:return ""
def parse(txt,url,title,snip):
 host=(urlparse(url).hostname or "").lower().removeprefix("www.");emails={e.lower().rstrip(".,;:") for e in EMAIL.findall(txt+" "+snip)}
 emails={e for e in emails if role_email(e) and e.split("@")[-1]==host};phones={normphone(p) for p in PHONE.findall(txt+" "+snip)};phones={p for p in phones if p}
 words=("empresa","serviços","servicos","prestador","profissional","eletric","hidrául","hidraul","limpeza","reforma","manutenção","manutencao","constru");joined=(title+" "+snip+" "+txt[:3500]).lower()
 if not any(w in joined for w in words):return []
 whats=("whatsapp" in joined or "wa.me" in joined or "whats" in joined)
 return [{"email":e,"phone":next(iter(phones),None),"whatsapp":whats,"company":title[:100] or host[:100],"category":"serviços gerais","source":url,"confidence":0.65} for e in emails]
def add(c):
 p={"companyname":c["company"],"emailaddress1":c["email"],"telephone1":c["phone"],"websiteurl":c["source"][:200],"subject":"ServiceApp São Paulo prospect","description":"Public business source; review before outreach."}
 p.update({fld("city"):"São Paulo",fld("category"):c["category"],fld("sourceurl"):c["source"],fld("whatsapppublic"):c["whatsapp"],fld("status"):"new",fld("discoveredat"):TODAY,fld("confidence"):c["confidence"],fld("suppressed"):False,fld("deliverystatus"):"discovered"})
 api("POST","/leads",p)
def collect():
 key=os.getenv("TAVILY_API_KEY")
 if not key:raise RuntimeError("TAVILY_API_KEY missing")
 limit=max(0,MAX_DAILY-len(leads_today()));n=0
 for q in QUERIES:
  if n>=limit:break
  try:r=requests.post("https://api.tavily.com/search",json={"api_key":key,"query":q+" São Paulo SP","search_depth":"basic","max_results":10},timeout=30);r.raise_for_status();items=r.json().get("results",[])
  except Exception as e:print("Search failure:",str(e)[:150]);continue
  for it in items:
   if n>=limit:break
   url=it.get("url","")
   if not url.startswith(("https://","http://")):continue
   title=it.get("title","") or urlparse(url).netloc;snip=it.get("content","")
   for c in parse(getpage(url),url,title,snip):
    try:
     if get_email(c["email"]):continue
     add(c);n+=1
    except Exception as e:print("Lead skip:",str(e)[:150])
    if n>=limit:break
 print(f"CRM leads collected: {n} (daily cap {MAX_DAILY})")
def resend(to,subj,body,text=None,idempotency_key=None):
 key=os.getenv("RESEND_API_KEY");sender=os.getenv("EMAIL_FROM")
 if not key or not sender:raise RuntimeError("RESEND_API_KEY/EMAIL_FROM missing")
 d={"from":sender,"to":[to],"subject":subj,"html":body}
 if text:d["text"]=text
 headers={"Authorization":"Bearer "+key}
 if idempotency_key:headers["Idempotency-Key"]=idempotency_key
 r=requests.post(RESEND+"/emails",headers=headers,json=d,timeout=30);r.raise_for_status();return r.json()
def approval_token(ids,action):
 secret=os.getenv("APPROVAL_SIGNING_SECRET")
 if not secret:raise RuntimeError("APPROVAL_SIGNING_SECRET missing")
 payload={"ids":sorted(ids),"action":action,"exp":int(time.time())+72*3600}
 raw=json.dumps(payload,separators=(",",":"),sort_keys=True).encode()
 encoded=base64.urlsafe_b64encode(raw).decode().rstrip("=")
 sig=hmac.new(secret.encode(),encoded.encode(),hashlib.sha256).hexdigest()
 return encoded+"."+sig
def report(rows,approve,disapprove):
 play=os.getenv("APP_PLAY_URL","https://play.google.com/store/apps/details?id=pl.serviceapp");apple=os.getenv("APP_APPLE_URL","https://apps.apple.com/ie/app/pl-serviceapp/id1253478797");tab=[]
 for i,r in enumerate(rows,1):
  wa=""
  if r.get("telephone1") and r.get(fld("whatsapppublic")):
   digits=re.sub("\\D","",r["telephone1"]);msg=f"Olá, o ServiceApp conecta prestadores a clientes, sem mensalidade/comissão. App: {play}";wa=f'<a href="https://wa.me/55{digits}?text={quote(msg)}">WhatsApp draft</a>'
  src=r.get(fld("sourceurl")) or r.get("websiteurl") or ""
  tab.append(f'<tr><td>{i}</td><td>{html.escape(r.get("companyname") or "")}</td><td>{html.escape(r.get("emailaddress1") or "")}</td><td><a href="{html.escape(src)}">Source</a> {wa}</td></tr>')
 admin_email=html.escape(os.getenv("ADMIN_EMAIL",""),quote=True)
 disapprove=disapprove
 approve_button=f'<a href="{html.escape(approve,quote=True)}" style="display:inline-block;background:#1677FF;color:#FFFFFF;text-decoration:none;font-family:Arial,sans-serif;font-size:16px;font-weight:bold;padding:14px 28px;border-radius:6px;margin:6px;">Approve</a>'
 disapprove_button=f'<a href="{disapprove}" style="display:inline-block;background:#FFFFFF;color:#1677FF;border:2px solid #1677FF;text-decoration:none;font-family:Arial,sans-serif;font-size:16px;font-weight:bold;padding:12px 26px;border-radius:6px;margin:6px;">Disapprove</a>'
 return f'<h1>ServiceApp São Paulo leads from CRM</h1><p>{TODAY}: {len(rows)} for review</p><table border="1" cellpadding="8"><tr><th>#</th><th>Company</th><th>Email</th><th>Source/WhatsApp</th></tr>{"".join(tab)}</table><p>App: <a href="{play}">Google Play</a> / <a href="{apple}">app link</a></p><p>No outbound sent. Review the contacts and choose:</p><div style="margin:24px 0;">{approve_button}{disapprove_button}</div><p style="font-size:12px;color:#666;">Buttons open a secure confirmation page. The decision is only applied after the owner confirms.</p>'
def propose():
 rows=[x for x in leads_today("new") if not x.get(fld("suppressed")) and role_email(x.get("emailaddress1"))][:MAX_SEND]
 if not rows:print("No eligible CRM contacts.");return
 # Stable key prevents duplicate approval emails if the request times out and is retried.
 import hashlib
 ids=",".join(sorted(r["leadid"] for r in rows))
 idem="serviceapp-proposal-"+TODAY+"-"+hashlib.sha256(ids.encode()).hexdigest()[:32]
 changed=[]
 try:
  for r in rows:
   update(r["leadid"],{fld("status"):"proposed"})
   changed.append(r)
 except Exception:
  for r in changed:
   try:update(r["leadid"],{fld("status"):"new"})
   except Exception as rollback_error:print("Proposal status rollback failed:",str(rollback_error)[:120])
  raise
 base=os.getenv("APPROVAL_BASE_URL","").rstrip("/")
 if not base:raise RuntimeError("APPROVAL_BASE_URL missing")
 ids=[r["leadid"] for r in rows]
 approve=base+"/decision?token="+quote(approval_token(ids,"approve"))
 disapprove=base+"/decision?token="+quote(approval_token(ids,"disapprove"))
 try:
  resend(os.getenv("ADMIN_EMAIL"),f"ServiceApp SP: {len(rows)} leads to review {TODAY}",report(rows,approve,disapprove),"No campaign email sent. Review then run manual workflow with SEND.",idempotency_key=idem)
 except Exception:
  # Return contacts to the review queue; a retry uses the same Resend idempotency key.
  for r in rows:
   try:update(r["leadid"],{fld("status"):"new"})
   except Exception as rollback_error:print("Proposal status rollback failed:",str(rollback_error)[:120])
  raise
 print("Approval report sent; no prospect campaign emails sent.")
def approve_campaign(ids):
 candidates=leads_today("proposed")
 approved=[]
 for r in candidates:
  if r["leadid"] in ids and not r.get(fld("suppressed")) and role_email(r.get("emailaddress1")):
   update(r["leadid"],{fld("status"):"approved"})
   approved.append(r["leadid"])
 print(f"Campaign approved in CRM: {len(approved)}")
 return approved
def reject_campaign(ids):
 candidates=leads_today("proposed")
 rejected=0
 for r in candidates:
  if r["leadid"] in ids:
   update(r["leadid"],{fld("status"):"rejected"})
   rejected+=1
 print(f"Campaign rejected in CRM: {rejected}")
def render_email(play,apple):
 return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ServiceApp</title>
<style>@media only screen and (max-width:600px){{.outer{{padding:10px!important}}.card{{border-radius:24px!important}}.content{{padding-left:24px!important;padding-right:24px!important}}.hero-title{{font-size:42px!important;line-height:1.04!important}}.store{{display:block!important;width:auto!important;margin:10px 0!important}}.cta{{font-size:22px!important}}}}</style></head>
<body style="margin:0;padding:0;background:#edf2f7;font-family:Arial,Helvetica,sans-serif;color:#0b1729;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#edf2f7;"><tr><td align="center" class="outer" style="padding:18px 12px;">
<table role="presentation" width="800" cellspacing="0" cellpadding="0" border="0" class="card" style="width:100%;max-width:800px;background:#ffffff;border-radius:32px;overflow:hidden;">
<tr><td class="content" style="padding:42px 44px 34px;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0"><tr><td style="font-size:42px;line-height:1;font-weight:800;letter-spacing:-1.5px;color:#0b1729;">Service<span style="color:#2468f2;">App</span></td><td align="right"><span style="display:inline-block;background:#eaf2ff;color:#1749a8;border-radius:24px;padding:10px 16px;font-size:14px;white-space:nowrap;">✓ Conta oficial ServiceApp</span></td></tr></table>
<h1 class="hero-title" style="font-size:68px;line-height:1.02;letter-spacing:-2px;margin:42px 0 28px;color:#0b1729;font-weight:800;">Prestador de<br>Serviços em<br>São Paulo</h1>
<p style="font-size:27px;line-height:1.4;color:#596b88;margin:0 0 38px;">Você oferece serviços? Receba clientes em 1 minuto, sem procura.</p>
<a class="cta" href="{play}" style="display:block;text-align:center;background:#1450e8;background-image:linear-gradient(100deg,#2b9cf5,#103cdb);color:#ffffff;text-decoration:none;border-radius:20px;padding:26px 16px;font-size:29px;line-height:1.3;font-weight:700;">↓ Baixar grátis</a>
<p style="font-size:18px;color:#596b88;text-align:center;margin:18px 0 42px;">Sem assinatura. Sem comissão sobre o pedido.</p>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0"><tr>
<td class="store" width="48%" align="center" style="background:#0b1729;border-radius:18px;padding:18px 8px;"><a href="{apple}" style="display:block;color:#ffffff;text-decoration:none;font-size:16px;line-height:1.35;">Baixar na<br><strong style="font-size:21px;">App Store</strong></a></td>
<td width="4%" style="font-size:1px;">&nbsp;</td>
<td class="store" width="48%" align="center" style="background:#0b1729;border-radius:18px;padding:18px 8px;"><a href="{play}" style="display:block;color:#ffffff;text-decoration:none;font-size:16px;line-height:1.35;">Baixar no<br><strong style="font-size:21px;">Google Play</strong></a></td>
</tr></table>
</td></tr>
<tr><td class="content" style="border-top:1px solid #e1e8f0;padding:34px 44px 28px;">
<h2 style="font-size:42px;line-height:1.1;letter-spacing:-1px;margin:0 0 18px;color:#0b1729;">Conheça ServiceApp</h2>
<p style="font-size:22px;line-height:1.6;color:#172b4d;margin:0 0 22px;">Olá! Encontramos sua empresa em fonte pública. O ServiceApp conecta prestadores e clientes, sem mensalidade nem comissão.</p>
<p style="text-align:center;font-size:20px;margin:22px 0 16px;"><a href="{play}" style="color:#1765f5;text-decoration:underline;">Google Play</a><span style="color:#0b1729;"> &nbsp;|&nbsp; </span><a href="{apple}" style="color:#1765f5;text-decoration:underline;">App Store</a></p>
<p style="font-size:16px;line-height:1.5;color:#596b88;text-align:center;margin:0;">Para não receber mensagens futuras, responda remover.</p>
</td></tr>
<tr><td align="center" style="border-top:1px solid #e1e8f0;padding:22px 18px 30px;">
<p style="font-size:21px;font-weight:700;color:#0b1729;margin:0 0 6px;">ServiceApp</p>
<p style="font-size:14px;color:#8294b2;margin:0;">office@serviceapp.mobi • serviceapp.mobi • São Paulo</p>
</td></tr></table></td></tr></table></body></html>"""
def send_test_email():
 play=os.getenv("APP_PLAY_URL","https://play.google.com/store/apps/details?id=pl.serviceapp")
 apple=os.getenv("APP_APPLE_URL","https://apps.apple.com/ie/app/pl-serviceapp/id1253478797")
 resend(os.getenv("ADMIN_EMAIL"),"ServiceApp — teste do novo email",render_email(play,apple),"Email de teste do template ServiceApp. Nenhuma mensagem foi enviada a prestadores.")
 print("Test email sent only to ADMIN_EMAIL; no prospect emails sent.")
def send_campaign(ids=None):
 rows=[r for r in leads_today("approved") if (not ids or r["leadid"] in ids) and not r.get(fld("suppressed")) and role_email(r.get("emailaddress1"))]
 senttoday=len(leads_today("sent"));rows=rows[:max(0,MAX_SEND-senttoday)]
 if not rows:raise RuntimeError("No approved leads or daily cap reached.")
 play=os.getenv("APP_PLAY_URL","https://play.google.com/store/apps/details?id=pl.serviceapp");apple=os.getenv("APP_APPLE_URL","https://apps.apple.com/ie/app/pl-serviceapp/id1253478797");count=0
 for r in rows:
  update(r["leadid"],{fld("status"):"sending"})
  body=render_email(play,apple)
  try:
   res=resend(r["emailaddress1"],"ServiceApp — serviços sem mensalidade",body)
   update(r["leadid"],{fld("status"):"sent",fld("lastsentat"):datetime.datetime.now(datetime.timezone.utc).isoformat(),fld("resendid"):res.get("id"),fld("deliverystatus"):"sent"});count+=1;time.sleep(2)
  except Exception as e:update(r["leadid"],{fld("status"):"failed",fld("deliverystatus"):"failed"});print("Send failed:",str(e)[:120])
 resend(os.getenv("ADMIN_EMAIL"),f"ServiceApp send report {count}/{len(rows)}",f"<p>Sent {count} / {len(rows)} CRM leads.</p>")
 print(f"Campaign completed: {count}/{len(rows)}")
def sync():
 # Resend's GET /emails endpoint exposes each sent email's latest delivery event.
 # /events is not the delivery-event feed; delivery webhooks require a public receiver.
 key=os.getenv("RESEND_API_KEY")
 if not key:raise RuntimeError("RESEND_API_KEY missing")
 headers={"Authorization":"Bearer "+key,"Accept":"application/json"}
 cursor=None;n=0;pages=0
 while True:
  params={"limit":100}
  if cursor:params["after"]=cursor
  r=requests.get(RESEND+"/emails",headers=headers,params=params,timeout=30);r.raise_for_status()
  data=r.json();items=data.get("data",[])
  if not items:break
  for item in items:
   resend_id=item.get("id");event=(item.get("last_event") or "").lower()
   if not resend_id or not event:continue
   try:
    safe_id=resend_id.replace("'","''")
    leads=api("GET","/leads",params={"$filter":f"{fld('resendid')} eq '{safe_id}'","$select":"leadid,"+fld("status")+","+fld("suppressed"),"$top":"1"}).get("value",[])
    if not leads:continue
    lid=leads[0]["leadid"]
    if event in ("bounced","complained","suppressed"):
     update(lid,{fld("suppressed"):True,fld("status"):"suppressed",fld("suppressionreason"):"email."+event,fld("deliverystatus"):event})
    elif event=="delivered":
     update(lid,{fld("deliverystatus"):"delivered"})
    elif event in ("failed","delivery_delayed","sent"):
     update(lid,{fld("deliverystatus"):event})
    else:
     continue
    n+=1
   except Exception as e:print("Email sync skip:",str(e)[:120])
  pages+=1
  if not data.get("has_more"):break
  next_cursor=items[-1].get("id")
  if not next_cursor or next_cursor==cursor:raise RuntimeError("Resend email pagination cursor did not advance")
  cursor=next_cursor
 print(f"Resend email statuses synced into CRM: {n} (pages: {pages})")
if __name__=="__main__":
 cmd=sys.argv[1] if len(sys.argv)>1 else ""
 if cmd=="send":send_campaign(sys.argv[2].split(",") if len(sys.argv)>2 and sys.argv[2] else None)
 elif cmd=="approve-send":
  ids=sys.argv[2].split(",") if len(sys.argv)>2 and sys.argv[2] else []
  send_campaign(approve_campaign(ids))
 elif cmd=="reject":reject_campaign(sys.argv[2].split(",") if len(sys.argv)>2 and sys.argv[2] else [])
 elif cmd=="test-email":send_test_email()
 else:{"test":test_crm,"collect":collect,"propose":propose,"sync":sync}.get(cmd,lambda:print("Usage test|collect|propose|send [ids]|approve-send ids|reject ids|sync"))()
