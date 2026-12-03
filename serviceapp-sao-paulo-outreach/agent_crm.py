#!/usr/bin/env python3
"""ServiceApp outreach CRM-first agent."""
import os,sys,re,html,datetime,time,json,base64,hmac,hashlib,uuid
from email.utils import parseaddr
from urllib.parse import urlparse,urlsplit,urlunsplit,quote
import requests
from municipalities import cities_for_day, mentions_city
from campaign_template import render_campaign
from campaign_policy import completed_healthy_weeks, limits
from campaign_reporting import campaign_contacts, campaign_stats, render_campaign_report
TZ=datetime.timezone(datetime.timedelta(hours=-3));TODAY=datetime.datetime.now(TZ).date().isoformat()
RAMP_START=datetime.date(2026,12,3);MAX_SEND,MAX_DAILY=limits(0);RESEND="https://api.resend.com"
QUERIES=["prestadores de serviços São Paulo eletricista encanador limpeza empresa contato email","empresa manutenção residencial São Paulo contato email prestador","serviços reformas São Paulo MEI contato comercial email","empresa limpeza São Paulo atendimento contato email","eletricista hidráulica São Paulo empresa contato telefone WhatsApp","pintor marceneiro gesseiro São Paulo empresa orçamento email","ar condicionado instalação manutenção São Paulo empresa contato email","jardinagem dedetização serviços São Paulo empresa contato comercial","montador móveis assistência técnica São Paulo empresa email","reformas construção pequenos reparos São Paulo prestador contato email"]
ROLE={"contato","contact","comercial","atendimento","vendas","info","orcamento","orçamento","servicos","service","administrativo","office","hello","suporte"}
PERSONAL={"gmail.com","hotmail.com","outlook.com","yahoo.com","icloud.com","live.com","aol.com","proton.me","protonmail.com"}
KNOWN_CATEGORIES={"elétrica","hidráulica","limpeza","reformas","ar-condicionado","jardinagem","montagem"}
EMAIL=re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}",re.I);PHONE=re.compile(r"(?:\+?55\s*)?(?:\(?\d{2}\)?\s*)?(?:9?\d{4})[- .]?\d{4}")
def base():
 u=os.getenv("DATAVERSE_URL","").strip().rstrip("/")
 if not u:raise RuntimeError("DATAVERSE_URL missing")
 return u+"/api/data/v9.2"
def fld(name):
 prefix=os.getenv("CRM_FIELD_PREFIX","cr841_")
 publisher=os.getenv("CRM_PUBLISHER_PREFIX","new_")
 logical=(os.getenv("CRM_FIELD_CITY") or prefix+"displayname") if name=="city" else prefix+"serviceapp"+name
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
def get_source(url):
 compact=compact_source_url(url)
 if not compact:return []
 original=url.replace("'","''")
 source_filter=f"{fld('sourceurl')} eq '{original}'" if len(url)<=100 else ""
 evidence=("Original source URL: "+url).replace("'","''")
 description_filter=f"contains(description,'{evidence}')"
 filters=[value for value in (source_filter,description_filter) if value]
 rows=api("GET","/leads",params={
  "$filter":" or ".join(filters),
  "$select":"leadid,description,"+fld("sourceurl"),
  "$top":"100",
 }).get("value",[])
 marker="Original source URL: "
 for row in rows:
  description=row.get("description") or ""
  if marker in description:
   if description.split(marker,1)[1].splitlines()[0]==url:return [row]
  elif row.get(fld("sourceurl"))==url:
   return [row]
 return []
def leads_today(status=None):
 filt=f"{fld('discoveredat')} eq '{TODAY}'"
 if status:filt+=f" and {fld('status')} eq '{status}'"
 sel="leadid,companyname,emailaddress1,telephone1,websiteurl,"+",".join(fld(x) for x in ["city","category","sourceurl","whatsapppublic","status","suppressed","confidence","resendid","lastsentat","deliverystatus"])
 return api("GET","/leads",params={"$filter":filt,"$select":sel,"$top":"100"}).get("value",[])
def campaign_leads(status):
 return [r for r in campaign_contacts(api,fld,base()) if r.get(fld("status"))==status]
def campaign_limits(contacts=None):
 if contacts is None:
  contacts=campaign_contacts(api,fld,base())
 healthy=completed_healthy_weeks(contacts,fld,RAMP_START,datetime.date.fromisoformat(TODAY))
 return (*limits(healthy),healthy)
def attempts_today(limit=MAX_SEND):
 start=datetime.datetime.combine(datetime.date.fromisoformat(TODAY),datetime.time.min,tzinfo=TZ).astimezone(datetime.timezone.utc)
 end=start+datetime.timedelta(days=1)
 filt=f"{fld('lastsentat')} ge '{start.isoformat()}' and {fld('lastsentat')} lt '{end.isoformat()}'"
 return len(api("GET","/leads",params={"$filter":filt,"$select":"leadid","$top":str(limit)}).get("value",[]))
def update(id,p):api("PATCH",f"/leads({id})",p)
def compact_source_url(url):
 parts=urlsplit(url)
 if parts.scheme not in ("http","https") or not parts.hostname or parts.username or parts.password:return ""
 compact=urlunsplit((parts.scheme,parts.netloc,parts.path,"",""))
 return compact if len(compact)<=100 else ""
def role_email(e):
 if not e or not EMAIL.fullmatch(e):return False
 local,domain=e.lower().split("@",1)
 return domain not in PERSONAL and any(x in re.sub("[^a-z]","",local) for x in ROLE)
def valid_contact_email(e):
 return bool(e and EMAIL.fullmatch(e))
def complete_contact(company,email,phone):
 return bool((company or "").strip() and valid_contact_email(email) and normphone(phone))
def normphone(p):
 d=re.sub("\\D","",p or "")
 if d.startswith("55"):d=d[2:]
 return d if 10<=len(d)<=11 else None
def getpage(url):
 try:
  r=requests.get(url,timeout=12,headers={"User-Agent":"ServiceApp Outreach Research/1.0"});return r.text if r.status_code==200 and len(r.text)<1000000 else ""
 except:return ""
def parse(txt,url,title,snip):
 emails={e.lower().rstrip(".,;:") for e in EMAIL.findall(txt+" "+snip)}
 emails={e for e in emails if valid_contact_email(e)};phones={normphone(p) for p in PHONE.findall(txt+" "+snip)};phones={p for p in phones if p}
 words=("empresa","serviços","servicos","prestador","profissional","eletric","hidrául","hidraul","limpeza","reforma","manutenção","manutencao","constru");joined=(title+" "+snip+" "+txt[:3500]).lower()
 if not any(w in joined for w in words):return []
 categories={"elétrica":("eletricista","elétrica","eletrica"),"hidráulica":("encanador","hidráulica","hidraulica"),"limpeza":("limpeza","faxina"),"reformas":("reforma","pintor","pintura","construção"),"ar-condicionado":("ar-condicionado","ar condicionado","refrigeração"),"jardinagem":("jardinagem","jardineiro"),"montagem":("montador","montagem de móveis")}
 matched=[category for category,terms in categories.items() if any(term in joined for term in terms)]
 whats=("whatsapp" in joined or "wa.me" in joined or "whats" in joined)
 email=sorted(emails)[0] if emails else None;phone=sorted(phones)[0] if phones else None
 company=(title or "").strip()[:100]
 if not complete_contact(company,email,phone):return []
 return [{"email":email,"phone":phone,"whatsapp":whats,"company":company,"category":matched[0] if len(matched)==1 else "não verificada","source":url,"confidence":0.65}]
def add(c):
 if not complete_contact(c.get("company"),c.get("email"),c.get("phone")):
  raise ValueError("Campaign contacts require a name, email, and phone number")
 source=compact_source_url(c["source"])
 if not source or len(c["source"])>1800:raise ValueError("Source URL cannot be represented safely in CRM fields")
 p={"companyname":c["company"],"emailaddress1":c["email"],"telephone1":c["phone"],"websiteurl":source,"subject":"ServiceApp São Paulo prospect","description":"Public business source; review before outreach.\nOriginal source URL: "+c["source"]}
 p.update({fld("city"):c["city"],fld("category"):c["category"],fld("sourceurl"):source,fld("whatsapppublic"):c["whatsapp"],fld("status"):"new",fld("discoveredat"):TODAY,fld("confidence"):c["confidence"],fld("suppressed"):False,fld("deliverystatus"):"discovered"})
 api("POST","/leads",p)
def collect():
 key=os.getenv("TAVILY_API_KEY")
 if not key:raise RuntimeError("TAVILY_API_KEY missing")
 send_limit,daily_limit,healthy=campaign_limits()
 already_complete=sum(complete_contact(r.get("companyname"),r.get("emailaddress1"),r.get("telephone1")) for r in leads_today())
 limit=max(0,daily_limit-already_complete);n=0
 print(f"Campaign limits: {send_limit} sends / {daily_limit} complete contacts (healthy weeks: {healthy})")
 cities=cities_for_day(datetime.date.fromisoformat(TODAY))
 for index,city in enumerate(cities):
  if n>=limit:break
  q=QUERIES[(datetime.date.fromisoformat(TODAY).toordinal()+index)%len(QUERIES)].replace("São Paulo",city)
  try:
   r=requests.post("https://api.tavily.com/search",json={"api_key":key,"query":q+" "+city+" SP","search_depth":"basic","max_results":10,"include_raw_content":True},timeout=60);r.raise_for_status();items=r.json().get("results",[])
  except requests.RequestException as e:
   print("Search failure:",str(e)[:150]);continue
  for it in items:
   if n>=limit:break
   url=it.get("url","")
   if not compact_source_url(url) or len(url)>1800:continue
   title=it.get("title","") or "";snip=it.get("content","")
   raw=it.get("raw_content","") or ""
   if not mentions_city(title+" "+snip+" "+raw,city):continue
   for c in parse(raw,url,title,snip):
    if get_source(url) or (c["email"] and get_email(c["email"])):continue
    c["city"]=city
    add(c);n+=1
    if n>=limit:break
 print(f"CRM leads collected: {n} complete contacts (daily target {daily_limit})")
def resend(to,subj,body,text=None,idempotency_key=None,attachments=None,headers_extra=None):
 key=os.getenv("RESEND_API_KEY");sender=os.getenv("EMAIL_FROM")
 if not key or not sender:raise RuntimeError("RESEND_API_KEY/EMAIL_FROM missing")
 d={"from":sender,"to":[to],"subject":subj,"html":body}
 if text:d["text"]=text
 if attachments:d["attachments"]=attachments
 if headers_extra:d["headers"]=headers_extra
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
 rows=campaign_contacts(api,fld,base())
 send_limit,discovery_limit,healthy=campaign_limits(rows)
 stats=campaign_stats(rows,fld,TODAY)
 body=render_campaign_report(rows,fld,TODAY,send_limit,discovery_limit,healthy)
 recipient=os.getenv("ADMIN_EMAIL","").strip()
 if not EMAIL.fullmatch(recipient):raise RuntimeError("A valid ADMIN_EMAIL is required for the private campaign report")
 resend(recipient,f"ServiceApp: {stats['new_today']} new / {stats['total']} total contacts — {TODAY}",body,
        f"New contacts today: {stats['new_today']}. Total campaign contacts: {stats['total']}. "
        f"Recorded sent today: {stats['sent_today']}; recorded sent total: {stats['sent_total']}. "
        f"Campaign emails recorded as sent today: {stats['sent_today']}. "
        "See the HTML report for the full contact list.",
        idempotency_key="serviceapp-daily-report-"+TODAY+"-"+hashlib.sha256(body.encode("utf-8")).hexdigest()[:32],
        attachments=[{"filename":f"serviceapp-campaign-{TODAY}.html",
                      "content":base64.b64encode(body.encode("utf-8")).decode("ascii"),
                      "content_type":"text/html"}])
 print(f"Campaign report: new_today={stats['new_today']}, total={stats['total']}, "
       f"recorded_sent_today={stats['sent_today']}, recorded_sent_total={stats['sent_total']}")
 print("Daily CRM contact report sent.")
def approve_campaign(ids):
 candidates=campaign_leads("proposed")
 approved=[]
 for r in candidates:
  if r["leadid"] in ids and not r.get(fld("suppressed")) and role_email(r.get("emailaddress1")):
   update(r["leadid"],{fld("status"):"approved"})
   approved.append(r["leadid"])
 print(f"Campaign approved in CRM: {len(approved)}")
 return approved
def reject_campaign(ids):
 candidates=campaign_leads("proposed")
 rejected=0
 for r in candidates:
  if r["leadid"] in ids:
   update(r["leadid"],{fld("status"):"rejected"})
   rejected+=1
 print(f"Campaign rejected in CRM: {rejected}")
def unsubscribe_url(lead_id):
 secret=os.getenv("UNSUBSCRIBE_SIGNING_SECRET")
 base_url=os.getenv("APPROVAL_BASE_URL","").rstrip("/")
 if not secret or not base_url:raise RuntimeError("UNSUBSCRIBE_SIGNING_SECRET and APPROVAL_BASE_URL are required")
 lead_id=str(uuid.UUID(lead_id))
 signature=hmac.new(secret.encode(),lead_id.encode(),hashlib.sha256).hexdigest()
 return base_url+"/unsubscribe?token="+lead_id+"."+signature

def render_email(name,category,unsubscribe):
 return render_campaign(
  name,category,os.getenv("LANDING_PAGE_URL") or "https://mobile.serviceapp.mobi",
  os.getenv("APP_PLAY_URL") or "https://play.google.com/store/apps/details?id=pl.serviceapp",
  os.getenv("APP_APPLE_URL") or "https://apps.apple.com/ie/app/pl-serviceapp/id1253478797",
  unsubscribe)

def send_test_email():
 preview_url=os.getenv("APPROVAL_BASE_URL","").rstrip("/")+"/unsubscribe?token=preview"
 resend(os.getenv("ADMIN_EMAIL"),"ServiceApp — teste do novo email",render_email("Teste","limpeza",preview_url),"Email de teste do template ServiceApp. Nenhuma mensagem foi enviada a prestadores.")
 print("Test email sent only to ADMIN_EMAIL; no prospect emails sent.")
def send_campaign(ids=None):
 if not os.getenv("RESEND_API_KEY"):raise RuntimeError("RESEND_API_KEY missing")
 sender_email=parseaddr(os.getenv("EMAIL_FROM",""))[1]
 if not EMAIL.fullmatch(sender_email):raise RuntimeError("EMAIL_FROM must contain a valid mailbox")
 daily_send_limit,_,healthy=campaign_limits()
 remaining=max(0,daily_send_limit-attempts_today(daily_send_limit))
 if not remaining:
  print(f"Campaign emails sent: 0 (daily cap {daily_send_limit} already reached)")
  return 0
 candidates=campaign_leads("new")
 if ids is not None:
  selected=set(ids)
  candidates=[r for r in candidates if r["leadid"] in selected]
 candidates=[r for r in candidates
             if not r.get(fld("suppressed"))
             and complete_contact(r.get("companyname"),r.get("emailaddress1"),r.get("telephone1"))]
 sent=0
 for row in candidates[:remaining]:
  lead_id=row["leadid"]
  timestamp=datetime.datetime.now(TZ).isoformat()
  update(lead_id,{fld("status"):"sending",fld("lastsentat"):timestamp,fld("deliverystatus"):"sending"})
  unsubscribe="mailto:"+sender_email+"?subject="+quote("Remover meu email")
  body=render_email(row.get("companyname") or "profissional",row[fld("category")],unsubscribe)
  try:
   response=resend(
    row["emailaddress1"],
    "ServiceApp — mais clientes para seus serviços",
    body,
    "Conheça o ServiceApp: https://mobile.serviceapp.mobi",
    idempotency_key="serviceapp-prospect-"+lead_id,
    headers_extra={"List-Unsubscribe":"<"+unsubscribe+">"},
   )
  except requests.RequestException as exc:
   update(lead_id,{fld("status"):"failed",fld("deliverystatus"):"failed"})
   status=getattr(getattr(exc,"response",None),"status_code",None)
   detail=type(exc).__name__+(f" (HTTP {status})" if status else "")
   print(f"Campaign send failed for one CRM contact ({detail}); status marked failed.")
   continue
  message_id=response.get("id") if isinstance(response,dict) else None
  if not message_id:
   update(lead_id,{fld("status"):"failed",fld("deliverystatus"):"unknown"})
   print("Resend returned no message ID for one CRM contact; status marked failed and delivery is unknown.")
   continue
  update(lead_id,{fld("status"):"sent",fld("resendid"):message_id,fld("deliverystatus"):"sent"})
  sent+=1
 print(f"Campaign emails sent: {sent} (daily cap {daily_send_limit}; eligible contacts attempted: {min(len(candidates),remaining)}; healthy weeks: {healthy})")
 return sent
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
  r=requests.get(RESEND+"/emails",headers=headers,params=params,timeout=30)
  if not r.ok:
   try:
    error=r.json()
   except ValueError:
    error={}
   detail=error.get("message") or error.get("name") or "Resend rejected the request"
   raise RuntimeError(f"Resend GET /emails failed (HTTP {r.status_code}): {str(detail)[:240]}")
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
 elif cmd=="approve-send":send_campaign(sys.argv[2].split(",") if len(sys.argv)>2 and sys.argv[2] else [])
 elif cmd=="reject":reject_campaign(sys.argv[2].split(",") if len(sys.argv)>2 and sys.argv[2] else [])
 elif cmd=="test-email":send_test_email()
 else:{"test":test_crm,"collect":collect,"propose":propose,"sync":sync}.get(cmd,lambda:print("Usage test|collect|propose|send [ids]|approve-send ids|reject ids|sync"))()
