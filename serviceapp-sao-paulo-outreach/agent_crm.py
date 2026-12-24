#!/usr/bin/env python3
"""ServiceApp outreach CRM-first agent."""
import os,sys,re,datetime,base64,hashlib,random,time
from email.utils import parseaddr
from urllib.parse import urlparse,urlsplit,urlunsplit,quote
import requests
from municipalities import cities_for_day, mentions_city
from campaign_template import render_campaign, render_campaign_subject, render_campaign_text
from campaign_policy import completed_healthy_weeks, limits, paused
from campaign_reporting import campaign_contacts, campaign_stats, render_campaign_report
from learning_loop import (QUERY_MARKER, journal_lines, min_send_delay_seconds,
                           order_candidates, order_queries, render_learning_html,
                           render_learning_text, verification_gate, verification_tier,
                           weights_and_journal)
import email_verification
from email_verification import classify_bounce, verify_email, SOFT_BOUNCE_MAX_ATTEMPTS, SOFT_BOUNCE_PAUSE_DAYS
TZ=datetime.timezone(datetime.timedelta(hours=-3));TODAY=datetime.datetime.now(TZ).date().isoformat()
RAMP_START=datetime.date(2026,12,3);MAX_SEND,MAX_DAILY=limits(0);RESEND="https://api.resend.com"
QUERIES=["prestadores de serviços São Paulo eletricista encanador limpeza empresa contato email","empresa manutenção residencial São Paulo contato email prestador","serviços reformas São Paulo MEI contato comercial email","empresa limpeza São Paulo atendimento contato email","eletricista hidráulica São Paulo empresa contato telefone WhatsApp","pintor marceneiro gesseiro São Paulo empresa orçamento email","ar condicionado instalação manutenção São Paulo empresa contato email","jardinagem dedetização serviços São Paulo empresa contato comercial","montador móveis assistência técnica São Paulo empresa email","reformas construção pequenos reparos São Paulo prestador contato email"]
ROLE={"contato","contact","comercial","atendimento","vendas","info","orcamento","orçamento","servicos","service","administrativo","office","hello","suporte"}
PERSONAL={"gmail.com","googlemail.com","hotmail.com","hotmail.com.br","outlook.com","outlook.com.br","yahoo.com","yahoo.com.br","icloud.com","me.com","live.com","live.com.br","msn.com","aol.com","proton.me","protonmail.com","bol.com.br","uol.com.br","terra.com.br","ig.com.br","globo.com","r7.com","zipmail.com.br"}
IGNORED_EMAIL_LOCALS={"noreply","no-reply","donotreply","do-not-reply","mailer-daemon","postmaster","abuse","hostmaster","webmaster","privacy","privacidade","lgpd","dpo","sac","ouvidoria","imprensa","press","rh","vagas","trabalheconosco","curriculo","financeiro","cobranca","faturamento","juridico","compliance","security","spam","bounce","unsubscribe"}
IGNORED_EMAIL_DOMAINS={"sentry.io","wixpress.com","wix.com","wordpress.com","wordpress.org","example.org","yourdomain.com","domain.com","email.com","teste.com","test.com","schema.org","w3.org","gravatar.com","cloudflare.com","google.com","facebook.com","instagram.com","whatsapp.com","youtube.com","linkedin.com","twitter.com","x.com","apple.com","microsoft.com","guiamais.com.br","solutudo.com.br","telelistas.net","getninjas.com.br","habitissimo.com.br","cronoshare.com.br","triider.com","apontador.com.br","paginasamarelas.com.br","reclameaqui.com.br","yelp.com","yelp.com.br","tripadvisor.com","tripadvisor.com.br","olx.com.br","mercadolivre.com.br","infoisinfo.com.br","econodata.com.br","cnpj.biz","casadosdados.com.br","empresasaqui.com.br"}
IGNORED_EMAIL_SUFFIXES=(".png",".jpg",".jpeg",".gif",".svg",".webp",".css",".js",".woff",".woff2",".ico",".pdf")
GENERIC_TITLE_SEGMENTS={"home","início","inicio","contato","fale conosco","orçamento","orcamento","orçamento grátis","orcamento gratis","são paulo","sao paulo","sp","brasil","guiamais","solutudo","telelistas","getninjas","habitissimo","facebook","instagram","linkedin"}
KNOWN_CATEGORIES={"elétrica","hidráulica","limpeza","reformas","ar-condicionado","jardinagem","montagem"}
EMAIL=re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}",re.I);PHONE=re.compile(r"(?:\+?55|0055)?\s*(?:\(?\d{2}\)?\s*)?(?:9?\d{4})[- .]?\d{4}")
def base():
 u=os.getenv("DATAVERSE_URL","").strip().rstrip("/")
 if not u:raise RuntimeError("DATAVERSE_URL missing")
 return u+"/api/data/v9.2"
def fld(name):
 prefix=os.getenv("CRM_FIELD_PREFIX","cr841_")
 publisher=os.getenv("CRM_PUBLISHER_PREFIX","new_")
 logical=(os.getenv("CRM_FIELD_CITY") or prefix+"displayname") if name=="city" else prefix+"serviceapp"+name
 return logical if logical.startswith(publisher) else publisher+logical
_TOKEN_CACHE={"identity":None,"value":None,"expires_at":0.0}
def token():
 tenant=os.getenv("DATAVERSE_TENANT_ID");client=os.getenv("DATAVERSE_CLIENT_ID");secret=os.getenv("DATAVERSE_CLIENT_SECRET");org=os.getenv("DATAVERSE_URL","").rstrip("/")
 if not all([tenant,client,secret,org]):raise RuntimeError("Missing DATAVERSE_URL/TENANT_ID/CLIENT_ID/CLIENT_SECRET")
 identity=(tenant,client,hashlib.sha256(secret.encode()).hexdigest(),org)
 now=time.monotonic()
 if _TOKEN_CACHE["identity"]==identity and _TOKEN_CACHE["value"] and now<_TOKEN_CACHE["expires_at"]:
  return _TOKEN_CACHE["value"]
 r=requests.post(f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",data={"client_id":client,"client_secret":secret,"grant_type":"client_credentials","scope":org+"/.default"},timeout=30);r.raise_for_status()
 data=r.json();access_token=data["access_token"]
 # Reuse the app-only token across Dataverse calls; refresh one minute early
 # (or at 10% of shorter-lived tokens) to avoid expiry during a sync.
 lifetime=max(0,int(data.get("expires_in",3600)))
 refresh_margin=min(60,lifetime*0.1)
 _TOKEN_CACHE.update({"identity":identity,"value":access_token,"expires_at":now+lifetime-refresh_margin})
 return access_token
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
 expected.update({"telephone1","mobilephone"})
 missing=sorted(expected-actual)
 print(f"Lead metadata attributes read: {len(actual)}")
 print("ServiceApp custom columns detected: "+(", ".join(sorted(x for x in actual if x.startswith("new_cr841_"))) or "none"))
 print("Sample logical names: "+", ".join(sorted(actual)[:35]))
 if missing:raise RuntimeError("Expected columns not matched: "+", ".join(missing))
 print("All required ServiceApp Lead columns, including telephone1 and mobilephone: OK")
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
def truncate_utf16(value,max_units):
 text=(value or "").strip()
 if len(text.encode("utf-16-le"))//2<=max_units:return text
 out=[];used=0
 for ch in text:
  units=len(ch.encode("utf-16-le"))//2
  if used+units>max_units:break
  out.append(ch);used+=units
 return "".join(out).rstrip()
def compact_source_url(url):
 try:
  parts=urlsplit(url)
  if parts.scheme not in ("http","https") or not parts.hostname or parts.username or parts.password:return ""
 except (TypeError,ValueError):return ""
 compact=urlunsplit((parts.scheme,parts.netloc,parts.path,"",""))
 if len(compact.encode("utf-16-le"))//2<=100:return compact
 origin=urlunsplit((parts.scheme,parts.netloc,"","",""))
 return origin if len(origin.encode("utf-16-le"))//2<=100 else ""
def role_email(e):
 if not e or not EMAIL.fullmatch(e):return False
 local,domain=e.lower().split("@",1)
 return domain not in PERSONAL and any(x in re.sub("[^a-z]","",local) for x in ROLE)
def valid_contact_email(e):
 if not e or not EMAIL.fullmatch(e):return False
 low=e.strip().lower()
 if low.endswith(IGNORED_EMAIL_SUFFIXES):return False
 local,domain=low.split("@",1)
 if local in IGNORED_EMAIL_LOCALS or any(local.startswith(p) for p in ("noreply","no-reply","donotreply","do-not-reply")):return False
 if any(domain==d or domain.endswith("."+d) for d in IGNORED_EMAIL_DOMAINS):return False
 return True
def email_domain(e):
 return e.strip().lower().split("@",1)[1] if e and "@" in e else ""
def is_personal_email(e):
 return email_domain(e) in PERSONAL
def domain_matches_source(e,url):
 host=(urlparse(url or "").hostname or "").lower().removeprefix("www.")
 domain=email_domain(e)
 return bool(host and domain and (domain==host or domain.endswith("."+host) or host.endswith("."+domain)))
def has_mx(domain):
 """True/False when DNS answers, None when the lookup itself fails."""
 return email_verification.has_mx(domain)
def verify_contact_email(e,source_url=""):
 """Pre-send verification: syntax + MX (DNS-over-HTTPS) + SMTP RCPT probe.

 Returns the email_verification result dict. Personal addresses (Gmail
 etc.) are welcome: ServiceApp targets small entrepreneurs and private
 individuals, who often have no company domain, and there is no
 domain-must-match-website requirement: directory listings and small entrepreneurs often publish
 an address on another domain, so source_url is kept only for logging
 compatibility and never rejects an address. An unverified SMTP probe (e.g.
 port 25 blocked in GitHub Actions) never rejects an address; only
 definitive evidence (bad syntax, no MX, user unknown, mailbox full)
 does. Role and catch-all addresses score lower confidence.
 """
 if not valid_contact_email(e):
  return {"sendable":False,"reason":"invalid","status":"invalid","confidence":0.0,
          "role":role_email(e),"personal":is_personal_email(e),"catch_all":None,
          "smtp_code":None,"detail":""}
 return verify_email(e)
def sendable_email(e,source_url=""):
 result=verify_contact_email(e,source_url)
 return result["sendable"],result["reason"]
# Reasons that permanently suppress an address (never mail it again).
PERMANENT_REJECTION_REASONS={"invalid","invalid_syntax","no_mx","user_unknown","mailbox_full"}
def soft_bounce_state(row):
 """Parse soft-bounce bookkeeping stored in suppressionreason.

 No extra CRM columns exist, so state is encoded as
 "soft_bounce:count=N;next_retry=YYYY-MM-DD;resendid=ID;reason=...".
 Returns (count, next_retry_date_or_None, last_bounce_resend_id).
 """
 reason=str(row.get(fld("suppressionreason")) or "")
 if not reason.startswith("soft_bounce:"):return 0,None,""
 count=0;next_retry=None;last_id=""
 for part in reason.split(";"):
  if part.startswith("soft_bounce:count="):
   try:count=int(part.split("=",1)[1])
   except ValueError:count=0
  elif part.startswith("next_retry="):
   try:next_retry=datetime.date.fromisoformat(part.split("=",1)[1][:10])
   except ValueError:next_retry=None
  elif part.startswith("resendid="):
   last_id=part.split("=",1)[1]
 return count,next_retry,last_id
def suppression_set(rows):
 """Normalized emails that must never receive mail again, from all CRM
 campaign contacts (not just the candidate row itself)."""
 suppressed=set()
 for row in rows:
  email=(row.get("emailaddress1") or "").strip().lower()
  if not email:continue
  if row.get(fld("suppressed")) or row.get(fld("status"))=="suppressed" or row.get(fld("deliverystatus")) in ("bounced","complained","suppressed"):
   suppressed.add(email)
 return suppressed
def pick_best_email(emails,url):
 if not emails:return None
 host=(urlparse(url).hostname or "").lower().removeprefix("www.")
 def score(e):
  local,domain=e.split("@",1)
  same_domain=1 if host and (domain==host or domain.endswith("."+host) or host.endswith("."+domain)) else 0
  is_role=any(x in re.sub("[^a-z]","",local) for x in ROLE)
  # Prefer owner/personal mailbox, then named company mailbox, role last.
  rank=2 if is_role and domain not in PERSONAL else 0 if domain in PERSONAL else 1
  return (rank,-same_domain,e)
 return sorted(emails,key=score)[0]
def clean_company_name(title):
 text=re.sub(r"\s+"," ",(title or "")).strip()
 if not text:return ""
 parts=[p.strip(" -–—|:") for p in re.split(r"\s*(?:\||::|\s-\s|\s–\s|\s—\s)\s*",text) if p.strip(" -–—|:")]
 if len(parts)>1:
  for part in parts:
   if part.lower() not in GENERIC_TITLE_SEGMENTS and len(part)>=3:
    return truncate_utf16(part,100)
 return truncate_utf16(text,100)
def complete_contact(company,email,phone):
 return bool((company or "").strip() and valid_contact_email(email) and normphone(phone))
def normphone(p):
 """Normalize a Brazilian outreach phone to E.164; reject ambiguous lengths."""
 raw=(p or "").strip()
 if not raw:return None
 d="".join(ch for ch in raw if ch.isdigit())
 if d.startswith("00"):d=d[2:]
 national=d[2:] if d.startswith("55") else d
 # This agent only sources São Paulo, Brazil prospects.
 if len(national) not in (10,11):return None
 return "+55"+national

def is_mobile_phone(p):
 """Brazilian mobile numbers have 11 national digits (2-digit area + 9-digit subscriber)."""
 d="".join(ch for ch in str(p or "") if ch.isdigit())
 if d.startswith("00"):d=d[2:]
 national=d[2:] if d.startswith("55") else d
 return len(national)==11 and national[2]=="9"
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
 email=pick_best_email(emails,url);phone=sorted(phones)[0] if phones else None
 company=clean_company_name(title)
 if not complete_contact(company,email,phone):return []
 return [{"email":email,"phone":phone,"whatsapp":whats,"company":company,"category":matched[0] if len(matched)==1 else "não verificada","source":url,"confidence":0.9 if is_personal_email(email) else 0.6 if role_email(email) else 0.8}]
def add(c):
 company=truncate_utf16(c.get("company"),100)
 email=truncate_utf16(c.get("email"),100)
 phone=truncate_utf16(c.get("phone"),50)
 if not complete_contact(company,email,phone):
  raise ValueError("Campaign contacts require a name, email, and phone number")
 source=compact_source_url(c["source"])
 if not source or len(c["source"])>1800:raise ValueError("Source URL cannot be represented safely in CRM fields")
 p={"companyname":company,"emailaddress1":email,"telephone1":phone,"websiteurl":source,"subject":"ServiceApp São Paulo prospect","description":truncate_utf16("Public business source; review before outreach.\n"+(QUERY_MARKER+truncate_utf16(c.get("query"),300)+"\n" if c.get("query") else "")+"Original source URL: "+c["source"],2000)}
 if is_mobile_phone(phone):p["mobilephone"]=phone
 p.update({fld("city"):truncate_utf16(c["city"],100),fld("category"):truncate_utf16(c["category"],100),fld("sourceurl"):source,fld("whatsapppublic"):c["whatsapp"],fld("status"):"new",fld("discoveredat"):TODAY,fld("confidence"):c["confidence"],fld("suppressed"):False,fld("deliverystatus"):"discovered"})
 api("POST","/leads",p)
def web_search(query,max_results=10):
 from ddgs import DDGS
 last_exc=None
 for backend in ("yandex","duckduckgo","bing","brave","yahoo"):
  try:
   raw=list(DDGS().text(query,max_results=max_results,backend=backend))
  except Exception as exc:
   last_exc=exc;continue
  results=[];seen=set()
  for item in raw:
   url=(item.get("href") or item.get("url") or "").strip()
   if not url.startswith(("http://","https://")) or url in seen:continue
   seen.add(url)
   results.append({"url":url,"title":(item.get("title") or "").strip(),"content":(item.get("body") or item.get("content") or "").strip()})
  if results:return results
 if last_exc:raise RuntimeError(f"Free web search failed: {last_exc}")
 return []
def collect():
 send_limit,daily_limit,healthy=campaign_limits()
 # Learning loop: order discovery queries by their 28-day CRM yield.
 # Learning must never block collection, so any failure falls back to
 # the plain rotation and is logged, not raised.
 try:
  learned_weights,learned_journal,_=weights_and_journal(campaign_contacts(api,fld,base()),fld,datetime.date.fromisoformat(TODAY))
  for line in journal_lines(learned_journal):print(line)
 except Exception as exc:
  learned_weights={};print(f"Learning loop unavailable for collect (plain query rotation): {str(exc)[:150]}")
 ordered_queries=order_queries(QUERIES,learned_weights.get("query",{}))
 query_yield={}
 already_complete=sum(complete_contact(r.get("companyname"),r.get("emailaddress1"),r.get("telephone1")) for r in leads_today())
 limit=max(0,daily_limit-already_complete);n=0
 searched=failed=results=invalid_source=wrong_city=incomplete=duplicates=crm_skipped=0
 print(f"Campaign limits: {send_limit} sends / {daily_limit} complete contacts (healthy weeks: {healthy})")
 cities=cities_for_day(datetime.date.fromisoformat(TODAY))
 for query_offset in (0,5):
  for index,city in enumerate(cities):
   if n>=limit:break
   query_template=ordered_queries[(datetime.date.fromisoformat(TODAY).toordinal()+index+query_offset)%len(ordered_queries)]
   q=query_template.replace("São Paulo",city)
   try:
    items=web_search(q+" "+city+" SP",max_results=10);searched+=1
   except Exception as e:
    failed+=1;print("Search failure:",str(e)[:150]);continue
   for it in items:
    if n>=limit:break
    results+=1
    url=it.get("url","")
    if not compact_source_url(url) or len(url)>1800:
     invalid_source+=1;continue
    title=it.get("title","") or "";snip=it.get("content","")
    raw=it.get("raw_content","") or ""
    if not raw:
     raw=re.sub(r"<[^>]+>"," ",getpage(url))
    if not mentions_city(title+" "+snip+" "+raw,city):
     wrong_city+=1;continue
    candidates=parse(raw,url,title,snip)
    if not candidates:incomplete+=1
    for c in candidates:
     if get_source(url) or (c["email"] and get_email(c["email"])):
      duplicates+=1;continue
     c["city"]=city;c["query"]=query_template
     try:
      add(c);n+=1;query_yield[query_template]=query_yield.get(query_template,0)+1
     except RuntimeError as exc:
      if "Dataverse HTTP 400" in str(exc):
       crm_skipped+=1;print("CRM validation skip:",str(exc)[:180]);continue
      raise
     if n>=limit:break
 print(f"Collection diagnostics: searches={searched}, search_failures={failed}, results={results}, invalid_source={invalid_source}, city_not_mentioned={wrong_city}, incomplete_or_unrelated={incomplete}, duplicates={duplicates}, crm_skipped={crm_skipped}")
 print(f"CRM leads collected: {n} complete contacts (already collected today: {already_complete}; daily target {daily_limit})")
 print("LEARNING_RUN collect query_yield="+str(query_yield))
 if failed and not searched:raise RuntimeError("All web searches failed; no results could be evaluated")
class ResendError(RuntimeError):
 """Resend rejected the request; carries the HTTP status and error name."""
 def __init__(self,status,name,message):
  super().__init__(message);self.status=status;self.name=name
# Provider-level rejections (bad/restricted key, unverified sender domain,
# quota) fail identically for every recipient: abort the run instead of
# burning the whole daily batch (and its 60s delays) on them.
RESEND_PROVIDER_ERROR_STATUSES={401,403,429}
def clean_sender(value):
 value=(value or "").strip()
 if len(value)>=2 and value[0]==value[-1] and value[0] in "\"'":value=value[1:-1].strip()
 return value
def sender_domain():
 email=parseaddr(clean_sender(os.getenv("EMAIL_FROM")))[1]
 return email.rsplit("@",1)[-1].lower() if "@" in email else "unknown"
def personal_sender():
 # Personal PT sender name; mailbox unchanged (verified domain).
 raw=clean_sender(os.getenv("EMAIL_FROM"));name,mailbox=parseaddr(raw)
 if not EMAIL.fullmatch(mailbox or ""):return raw
 display=(os.getenv("EMAIL_FROM_NAME") or "Pawel da ServiceApp").strip()
 return f"{display} <{mailbox}>"
def resend(to,subj,body,text=None,idempotency_key=None,attachments=None,headers_extra=None,reply_to=None):
 key=(os.getenv("RESEND_API_KEY") or "").strip();sender=personal_sender()
 reply_to=reply_to or (os.getenv("EMAIL_REPLY_TO") or "").strip() or parseaddr(sender)[1] or None
 if not key or not sender:raise RuntimeError("RESEND_API_KEY/EMAIL_FROM missing")
 d={"from":sender,"to":[to],"subject":subj,"html":body}
 if text:d["text"]=text
 if reply_to:d["reply_to"]=reply_to
 if attachments:d["attachments"]=attachments
 if headers_extra:d["headers"]=headers_extra
 headers={"Authorization":"Bearer "+key,"User-Agent":"ServiceApp-Outreach/1.0"}
 if idempotency_key:headers["Idempotency-Key"]=idempotency_key
 r=requests.post(RESEND+"/emails",headers=headers,json=d,timeout=30)
 if not r.ok:
  # Log Resend's own error name/message (never the API key): a bare
  # "HTTP 403" does not say whether the sender domain is unverified,
  # the key is restricted/suspended, or the quota is exhausted.
  try:error=r.json()
  except ValueError:error={}
  if not isinstance(error,dict):error={}
  name=str(error.get("name") or "unknown_error")[:80]
  detail=str(error.get("message") or r.text or "Resend rejected the request").replace(key,"[redacted]")[:300]
  raise ResendError(r.status_code,name,f"Resend POST /emails failed (HTTP {r.status_code} {name}): {detail} [sender domain: {sender_domain()}]")
 return r.json()
def propose():
 rows=campaign_contacts(api,fld,base())
 send_limit,discovery_limit,healthy=campaign_limits(rows)
 stats=campaign_stats(rows,fld,TODAY)
 body=render_campaign_report(rows,fld,TODAY,send_limit,discovery_limit,healthy,
        learning_html=render_learning_html(rows,fld,datetime.date.fromisoformat(TODAY)))
 recipient=os.getenv("ADMIN_EMAIL","").strip()
 if not EMAIL.fullmatch(recipient):raise RuntimeError("A valid ADMIN_EMAIL is required for the private campaign report")
 resend(recipient,f"ServiceApp: {stats['new_today']} new / {stats['total']} total contacts — {TODAY}",body,
        f"New contacts today: {stats['new_today']}. Total campaign contacts: {stats['total']}. "
        f"Recorded sent today: {stats['sent_today']}; recorded sent total: {stats['sent_total']}. "
        f"Campaign emails recorded as sent today: {stats['sent_today']}. "
        f"Suppressed (never mail again): {stats['suppressed']}; "
        f"pre-send rejected: {stats['pre_send_rejected']}; "
        f"bounced: {stats['bounced']} (bounce rate {stats['bounce_rate']:.1%} of recorded sends). "
        "See the HTML report for the full contact list, including the "
        "learning-loop 7/28-day baselines and adaptation journal.",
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
def unsubscribe_url():
 sender_email=parseaddr(clean_sender(os.getenv("EMAIL_FROM")))[1]
 if not EMAIL.fullmatch(sender_email):raise RuntimeError("EMAIL_FROM must contain a valid mailbox")
 return "mailto:"+sender_email+"?subject="+quote("Remover meu email")

def render_email(name,category,unsubscribe,city="São Paulo"):
 return render_campaign(
  name,category,os.getenv("LANDING_PAGE_URL") or "https://mobile.serviceapp.mobi",
  os.getenv("APP_PLAY_URL") or "https://play.google.com/store/apps/details?id=pl.serviceapp",
  os.getenv("APP_APPLE_URL") or "https://apps.apple.com/ie/app/pl-serviceapp/id1253478797",
  unsubscribe,city=city)

def render_email_text(name,category,unsubscribe,city="São Paulo"):
 return render_campaign_text(
  name,category,os.getenv("LANDING_PAGE_URL") or "https://mobile.serviceapp.mobi",
  os.getenv("APP_PLAY_URL") or "https://play.google.com/store/apps/details?id=pl.serviceapp",
  os.getenv("APP_APPLE_URL") or "https://apps.apple.com/ie/app/pl-serviceapp/id1253478797",
  unsubscribe,city=city)

def send_test_email():
 preview_url=unsubscribe_url()
 sender_email=parseaddr(clean_sender(os.getenv("EMAIL_FROM")))[1] or None
 resend(
  os.getenv("ADMIN_EMAIL"),
  "[Teste] " + render_campaign_subject("Empresa Exemplo","limpeza","São Paulo"),
  render_email("Empresa Exemplo","limpeza",preview_url,city="São Paulo"),
  render_email_text("Empresa Exemplo","limpeza",preview_url,city="São Paulo"),
  reply_to=sender_email,
 )
 print("Test email sent only to ADMIN_EMAIL; no prospect emails sent.")
def send_campaign(ids=None):
 started=time.monotonic()
 # Soft budget for verification + sends. 20 sends at the fixed 60s delay
 # need ~19 minutes of delays alone, which exceeds the current workflow
 # timeouts (send 15 min, collect+send+report 20 min); defer the rest to
 # the next run instead of being cancelled mid-send. Raise
 # SEND_TIME_BUDGET_SECONDS together with the workflow timeout-minutes
 # to use the full 20/day cap in one run.
 budget=float(os.getenv("SEND_TIME_BUDGET_SECONDS","720"))
 if not os.getenv("RESEND_API_KEY"):raise RuntimeError("RESEND_API_KEY missing")
 unsubscribe=unsubscribe_url()
 sender_email=parseaddr(clean_sender(os.getenv("EMAIL_FROM")))[1] or None
 daily_send_limit,_,healthy=campaign_limits()
 daily_send_limit=min(daily_send_limit,20)  # hard cap: learning never raises it
 remaining=max(0,daily_send_limit-attempts_today(daily_send_limit))
 if not remaining:
  print(f"Campaign emails sent: 0 (daily cap {daily_send_limit} already reached)")
  return 0
 print(f"Campaign sender domain: {sender_domain()} (daily cap {daily_send_limit}, remaining today {remaining}, send time budget {budget:.0f}s)")
 all_rows=campaign_contacts(api,fld,base())
 delivery_complete={"delivered","opened","clicked","bounced","soft_bounced","complained","failed","suppressed"}
 sent_rows=[r for r in all_rows if r.get(fld("resendid")) or r.get(fld("status")) in ("sent","sending")]
 evidence_complete=all(
  str(r.get(fld("deliverystatus")) or "").lower() in delivery_complete
  for r in sent_rows
 )
 stats=campaign_stats(all_rows,fld,TODAY)
 opt_outs=sum(
  str(r.get(fld("deliverystatus")) or "").lower() in ("unsubscribed","opted_out","opt-out")
  or any(marker in str(r.get(fld("suppressionreason")) or "").lower()
         for marker in ("unsubscribe","opt_out","opt-out","user_requested"))
  for r in all_rows
 )
 if paused(stats["bounced_last_7_days"],stats["sent_last_7_days"],stats["complained_last_7_days"]):
  print(
   "Campaign paused by delivery safety policy: "
   f"bounces_last_7_days={stats['bounced_last_7_days']}/{stats['sent_last_7_days']}, "
   f"complaints_last_7_days={stats['complained_last_7_days']}, opt_outs={opt_outs}, "
   f"delivery_evidence_complete={evidence_complete}. "
   "No prospect emails were sent; review Resend events and CRM suppression records."
  )
  return 0
 learned_weights,learned_journal,learned_base=weights_and_journal(all_rows,fld,datetime.date.fromisoformat(TODAY))
 for line in journal_lines(learned_journal):print(line)
 learn_tier,learn_tier_reason=verification_tier(learned_base)
 print(f"Learning loop: verification tier {learn_tier} ({learn_tier_reason}); minimum send spacing {min_send_delay_seconds(learn_tier)}s")
 suppressed_emails=suppression_set(all_rows)
 # "failed" contacts go first: they were selected by an earlier run and
 # failed at the provider (e.g. HTTP 403 for the whole batch), so they
 # must be retried once the configuration is fixed instead of being
 # stranded forever. Unknown-delivery rows are excluded (duplicate risk).
 candidates=([r for r in all_rows if r.get(fld("status"))=="failed" and r.get(fld("deliverystatus"))!="unknown"]
             +[r for r in all_rows if r.get(fld("status"))=="new"])
 if ids is not None:
  selected=set(ids)
  candidates=[r for r in candidates if r["leadid"] in selected]
 eligible=[];skipped={};verification={};seen_emails=set()
 today=datetime.date.fromisoformat(TODAY)
 for r in candidates:
  # Verify only as many contacts as can be sent today (plus replacements
  # for rejected ones); the rest stay untouched for the next run instead
  # of spending SMTP-probe time on the whole backlog up front.
  if len(eligible)>=remaining:break
  if eligible and time.monotonic()-started>budget/2:
   print("Campaign verification time budget reached; remaining contacts deferred to the next run.")
   break
  email=(r.get("emailaddress1") or "").strip().lower()
  def skip(reason):
   skipped[reason]=skipped.get(reason,0)+1
   print(f"Campaign contact skipped before send: reason={reason}")
  if not complete_contact(r.get("companyname"),r.get("emailaddress1"),r.get("telephone1")):
   skip("incomplete_contact");continue
  if r.get(fld("suppressed")) or email in suppressed_emails:
   skip("suppressed");continue
  if email in seen_emails:
   skip("duplicate_email");continue
  seen_emails.add(email)
  soft_count,next_retry,_=soft_bounce_state(r)
  if soft_count>=SOFT_BOUNCE_MAX_ATTEMPTS:
   update(r["leadid"],{fld("suppressed"):True,fld("status"):"suppressed",
    fld("suppressionreason"):truncate_utf16(f"email.soft_bounce_exhausted: {soft_count} attempts",200),
    fld("deliverystatus"):"suppressed"})
   skip("soft_bounce_exhausted");continue
  if next_retry and today<next_retry:
   skip("soft_bounce_pause");continue
  result=verify_contact_email(r.get("emailaddress1"),r.get("websiteurl") or r.get(fld("sourceurl")) or "")
  verification[result["status"]]=verification.get(result["status"],0)+1
  gate_allowed,gate_reason=verification_gate(result,learn_tier)
  if result["sendable"] and not gate_allowed:
   # Learning hold, not a suppression: stays "new" and is reconsidered
   # when the recent bounce rate (and tier) comes back down.
   skip(gate_reason);continue
  if not result["sendable"]:
   skip(result["reason"])
   if result["reason"] in PERMANENT_REJECTION_REASONS:
    # Definitive evidence: suppress permanently so the address is never
    # verified or mailed again.
    update(r["leadid"],{fld("suppressed"):True,fld("status"):"suppressed",
     fld("suppressionreason"):truncate_utf16("email.verification:"+result["reason"]+(f" (SMTP {result['smtp_code']})" if result.get("smtp_code") else ""),200),
     fld("deliverystatus"):"suppressed",fld("confidence"):0.0})
   # mx_unverified and other transient outcomes stay "new" for a later run.
   continue
  r["_verification"]=result
  r["_soft_bounce_count"]=soft_count
  eligible.append(r)
 if skipped:print("Campaign contacts rejected before send by reason: "+", ".join(f"{k}={v}" for k,v in sorted(skipped.items())))
 if verification:print("Pre-send verification outcomes: "+", ".join(f"{k}={v}" for k,v in sorted(verification.items())))
 candidates=order_candidates(eligible,fld,learned_weights,is_personal_email,role_email)
 sent=0;attempted=0
 for index,row in enumerate(candidates[:remaining]):
  if attempted:
   delay=max(min_send_delay_seconds(learn_tier),random.uniform(float(os.getenv("SEND_DELAY_MIN_SECONDS","60")),float(os.getenv("SEND_DELAY_MAX_SECONDS","60"))))
   if time.monotonic()-started+delay+30>budget:
    print(f"Campaign send time budget ({budget:.0f}s) reached; deferring {len(candidates[:remaining])-index} eligible contact(s) to the next run (left untouched in CRM).")
    break
   time.sleep(max(0,delay))
  attempted+=1
  lead_id=row["leadid"]
  timestamp=datetime.datetime.now(TZ).isoformat()
  update(lead_id,{fld("status"):"sending",fld("lastsentat"):timestamp,fld("deliverystatus"):"sending",
                  fld("confidence"):row["_verification"]["confidence"]})
  company_name=clean_company_name(row.get("companyname")) or "profissional"
  category=row.get(fld("category")) or "não verificada"
  city=row.get(fld("city")) or "São Paulo"
  subject=render_campaign_subject(company_name,category,city)
  body=render_email(company_name,category,unsubscribe,city=city)
  text_body=render_email_text(company_name,category,unsubscribe,city=city)
  # A soft-bounce retry is a new attempt, so it needs a new idempotency
  # key; reusing the first key would make Resend deduplicate the retry.
  attempt=row.get("_soft_bounce_count",0)
  idempotency_key="serviceapp-prospect-"+lead_id+(f"-retry{attempt}" if attempt else "")
  try:
   response=resend(
    row["emailaddress1"],
    subject,
    body,
    text_body,
    idempotency_key=idempotency_key,
    headers_extra={"List-Unsubscribe":"<"+unsubscribe+">"},
    reply_to=sender_email,
   )
  except ResendError as exc:
   if exc.status in RESEND_PROVIDER_ERROR_STATUSES:
    # Not this contact's fault: leave it retryable (and do not consume
    # today's cap) and stop; every further send would fail the same way.
    update(lead_id,{fld("status"):"new",fld("deliverystatus"):"new",fld("lastsentat"):None})
    print(f"Campaign send aborted: provider-level Resend rejection affects every recipient ({exc}); contact left as new for retry after the sender/API-key configuration is fixed, remaining contacts not attempted.")
    break
   update(lead_id,{fld("status"):"failed",fld("deliverystatus"):"failed"})
   print(f"Campaign send failed for one CRM contact ({exc}); status marked failed.")
   continue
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
 print(f"Campaign emails sent: {sent} (daily cap {daily_send_limit}; eligible contacts attempted: {attempted}; healthy weeks: {healthy})")
 return sent
def sync():
 # Resend's GET /emails endpoint exposes each sent email's latest delivery event.
 # /events is not the delivery-event feed; delivery webhooks require a public receiver.
 key=os.getenv("RESEND_API_KEY")
 if not key:raise RuntimeError("RESEND_API_KEY missing")
 headers={"Authorization":"Bearer "+key,"Accept":"application/json"}
 cursor=None;n=0;pages=0;events={}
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
   hint=""
   if r.status_code in (401,403):
    hint=" The API key is probably restricted to sending only; status sync needs a full-access Resend API key (sending still works with the restricted key)."
   raise RuntimeError(f"Resend GET /emails failed (HTTP {r.status_code}): {str(detail)[:240]}{hint}")
  data=r.json();items=data.get("data",[])
  if not items:break
  for item in items:
   resend_id=item.get("id");event=(item.get("last_event") or "").lower()
   if not resend_id or not event:continue
   try:
    safe_id=resend_id.replace("'","''")
    leads=api("GET","/leads",params={"$filter":f"{fld('resendid')} eq '{safe_id}'","$select":"leadid,"+fld("status")+","+fld("suppressed")+","+fld("suppressionreason")+","+fld("deliverystatus"),"$top":"1"}).get("value",[])
    if not leads:continue
    lead=leads[0];lid=lead["leadid"]
    events[event]=events.get(event,0)+1
    bounce=item.get("bounce") or item.get("reason") or item.get("error") or ""
    classification=classify_bounce(event,bounce)
    reason=bounce.get("message") or bounce.get("subType") or bounce.get("type") or "" if isinstance(bounce,dict) else bounce
    if classification=="permanent":
     # Hard bounce / mailbox full / user unknown / complaint / Resend
     # suppression: never mail this address again.
     update(lid,{fld("suppressed"):True,fld("status"):"suppressed",fld("suppressionreason"):truncate_utf16("email."+event+(": "+str(reason)[:160] if reason else ""),200),fld("deliverystatus"):event})
    elif classification=="soft":
     count,_,last_id=soft_bounce_state(lead)
     if last_id==resend_id:
      continue  # this bounce was already recorded; sync is idempotent
     count+=1
     if count>=SOFT_BOUNCE_MAX_ATTEMPTS:
      update(lid,{fld("suppressed"):True,fld("status"):"suppressed",
       fld("suppressionreason"):truncate_utf16(f"email.soft_bounce_exhausted: {count} attempts"+(f"; {str(reason)[:100]}" if reason else ""),200),
       fld("deliverystatus"):"suppressed"})
     else:
      pause=SOFT_BOUNCE_PAUSE_DAYS[min(count-1,len(SOFT_BOUNCE_PAUSE_DAYS)-1)]
      next_retry=(datetime.date.fromisoformat(TODAY)+datetime.timedelta(days=pause)).isoformat()
      encoded=f"soft_bounce:count={count};next_retry={next_retry};resendid={resend_id};reason={str(reason)[:80]}"
      # Back to "new" so send_campaign retries it after the pause
      # (pre-send gate enforces next_retry and the attempt cap).
      update(lid,{fld("suppressed"):False,fld("status"):"new",
       fld("suppressionreason"):truncate_utf16(encoded,200),fld("deliverystatus"):"soft_bounced"})
    elif event in ("delivered","opened","clicked","failed","delivery_delayed","sent"):
     # Engagement is a progression: later syncs must never downgrade an
     # opened/clicked message to delivered/sent. Bounce/complaint handling
     # above remains authoritative and can still suppress the contact.
     incoming={"sent":1,"delivery_delayed":1,"failed":1,
               "delivered":2,"opened":3,"clicked":4}[event]
     current=str(lead.get(fld("deliverystatus")) or "").lower()
     rank={"sent":1,"delivery_delayed":1,"failed":1,
           "delivered":2,"opened":3,"clicked":4}
     if rank.get(current,0)>incoming:
      continue
     payload={fld("deliverystatus"):event}
     if event in ("delivered","opened","clicked") and str(lead.get(fld("suppressionreason")) or "").startswith("soft_bounce:"):
      payload[fld("suppressionreason")]=""
     update(lid,payload)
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
 if events:print("Resend last_event counts (matched CRM contacts): "+", ".join(f"{k}={v}" for k,v in sorted(events.items())))
 bounced=events.get("bounced",0);matched=sum(events.values())
 if matched:print(f"Bounce rate in this sync: {bounced}/{matched} matched emails ({bounced/matched:.1%})")
def learning_weekly():
 # Weekly learning report to the owner only; never sends to prospects.
 rows=campaign_contacts(api,fld,base())
 text=render_learning_text(rows,fld,datetime.date.fromisoformat(TODAY))
 recipient=os.getenv("ADMIN_EMAIL","").strip()
 if not EMAIL.fullmatch(recipient):raise RuntimeError("A valid ADMIN_EMAIL is required for the weekly learning report")
 resend(recipient,f"ServiceApp: weekly learning report — {TODAY}",
        "<pre style=\"white-space:pre-wrap\">"+text.replace("&","&amp;").replace("<","&lt;")+"</pre>",
        text,
        idempotency_key="serviceapp-learning-weekly-"+TODAY)
 print("Weekly learning report sent to ADMIN_EMAIL only; no prospect emails sent.")
def learning_report():
 # Dry-run: print the learning journal/baselines, send nothing.
 rows=campaign_contacts(api,fld,base())
 print(render_learning_text(rows,fld,datetime.date.fromisoformat(TODAY)))
if __name__=="__main__":
 cmd=sys.argv[1] if len(sys.argv)>1 else ""
 if cmd=="send":send_campaign(sys.argv[2].split(",") if len(sys.argv)>2 and sys.argv[2] else None)
 elif cmd=="approve-send":send_campaign(sys.argv[2].split(",") if len(sys.argv)>2 and sys.argv[2] else [])
 elif cmd=="reject":reject_campaign(sys.argv[2].split(",") if len(sys.argv)>2 and sys.argv[2] else [])
 elif cmd=="test-email":send_test_email()
 else:{"test":test_crm,"collect":collect,"propose":propose,"sync":sync,"learning-weekly":learning_weekly,"learning-report":learning_report}.get(cmd,lambda:print("Usage test|collect|propose|send [ids]|approve-send ids|reject ids|sync|learning-weekly|learning-report"))()
