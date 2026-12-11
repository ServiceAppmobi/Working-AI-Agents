#!/usr/bin/env python3
"""ServiceApp LATAM property-management lead discovery. No prospect outreach is sent."""
import os,re,html,time,datetime,requests,sys
from urllib.parse import urlparse,urljoin
SITE="https://serviceapp.mobi/"
SUBJECT="ServiceApp Property Management LATAM"
TZ=datetime.timezone(datetime.timedelta(hours=-3)); TODAY=datetime.datetime.now(TZ).date().isoformat()
CAP=20; API="https://api.resend.com"
MARKETS=[
("Brazil","Brasil",["administradora de condomínios São Paulo contato empresa","administradora de condomínios Rio de Janeiro contato","gestão condominial Belo Horizonte empresa contato","administradora de condomínios Curitiba contato"]),
("Chile","Chile",["administración de edificios y condominios Santiago Chile contacto","administradora de condominios Viña del Mar Chile contacto","administración de comunidades Concepción Chile"]),
("Colombia","Colombia",["administración propiedad horizontal Bogotá empresa contacto","administración de conjuntos residenciales Medellín contacto","administración propiedad horizontal Cali contacto"]),
("Peru","Perú",["administración de edificios condominios Lima empresa contacto","administradora de condominios Arequipa Perú contacto"]),
("Argentina","Argentina",["administración de consorcios Buenos Aires empresa contacto","administración de edificios Córdoba Argentina contacto"]),
("Uruguay","Uruguay",["administración de edificios Montevideo empresa contacto","administración de propiedades y copropiedades Uruguay empresa"])]
EMAIL=re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}",re.I)
PERSONAL={"gmail.com","hotmail.com","outlook.com","yahoo.com","icloud.com","live.com","aol.com","proton.me","protonmail.com"}
BLOCKED=("facebook.com","instagram.com","linkedin.com","youtube.com","wikipedia.org","tiktok.com","google.com")
def fld(s):
 p=os.getenv("CRM_FIELD_PREFIX","cr841_"); pub=os.getenv("CRM_PUBLISHER_PREFIX","new_")
 x=os.getenv("CRM_FIELD_CITY",p+"displayname") if s=="city" else p+"serviceapp"+s
 return x if x.startswith(pub) else pub+x
def base():
 u=os.getenv("DATAVERSE_URL","").strip().rstrip("/")
 if not u: raise RuntimeError("DATAVERSE_URL missing")
 return u+"/api/data/v9.2"
def token():
 t=os.getenv("DATAVERSE_TENANT_ID");c=os.getenv("DATAVERSE_CLIENT_ID");s=os.getenv("DATAVERSE_CLIENT_SECRET");o=os.getenv("DATAVERSE_URL","").rstrip("/")
 if not all((t,c,s,o)): raise RuntimeError("Dataverse credentials missing")
 r=requests.post(f"https://login.microsoftonline.com/{t}/oauth2/v2.0/token",data={"client_id":c,"client_secret":s,"grant_type":"client_credentials","scope":o+"/.default"},timeout=30);r.raise_for_status();return r.json()["access_token"]
def api(method,path,payload=None,params=None):
 h={"Authorization":"Bearer "+token(),"Accept":"application/json","OData-Version":"4.0","OData-MaxVersion":"4.0","Content-Type":"application/json"}
 r=requests.request(method,base()+path,headers=h,json=payload,params=params,timeout=45)
 if r.status_code not in (200,201,204): raise RuntimeError(f"Dataverse HTTP {r.status_code}: {r.text[:350]}")
 return r.json() if r.text else {}
def rows():
 f=f"{fld('discoveredat')} eq '{TODAY}' and subject eq '{SUBJECT}'"
 return api("GET","/leads",params={"$filter":f,"$select":"leadid,companyname,emailaddress1,websiteurl,subject,"+fld("city")+","+fld("sourceurl"),"$top":"100"}).get("value",[])
def fetch(url):
 try:
  r=requests.get(url,timeout=12,headers={"User-Agent":"ServiceApp Business Research/1.0"})
  return r.text if r.status_code==200 and len(r.text)<1000000 else ""
 except requests.RequestException:return ""
def valid_email(e,host):
 e=e.lower().strip().rstrip(".,;:"); parts=e.split("@")
 if len(parts)!=2 or parts[1] in PERSONAL or parts[1]!=host:return False
 local=re.sub("[^a-z]","",parts[0])
 return any(x in local for x in ("info","contact","contato","contacto","comercial","admin","office","ventas","vendas","recepcion","atencion","hola"))
def contacts(url,snippet):
 host=(urlparse(url).hostname or "").lower().removeprefix("www.")
 if not host or any(x in host for x in BLOCKED):return []
 root=f"{urlparse(url).scheme}://{urlparse(url).netloc}"
 for page in [url]+[urljoin(root,p) for p in ("/contacto","/contact","/contato","/contactenos","/sobre-nosotros","/empresa")]:
  body=fetch(page)
  found=sorted({e.lower() for e in EMAIL.findall(body+" "+snippet) if valid_email(e,host)})
  if found:return found[:2]
 return []
def search(q,max_results=10):
 from ddgs import DDGS
 last_exc=None
 for backend in ("yandex","duckduckgo","bing","brave","yahoo"):
  try:
   raw=list(DDGS().text(q,max_results=max_results,backend=backend))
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
 parsed=urlparse(url or "")
 if parsed.scheme not in ("http","https") or not parsed.netloc:return ""
 clean=f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
 if len(clean.encode("utf-16-le"))//2<=100:return clean
 origin=f"{parsed.scheme}://{parsed.netloc}"
 return origin if len(origin.encode("utf-16-le"))//2<=100 else ""
def add(x):
 e=x["email"].replace("'","''")
 if api("GET","/leads",params={"$filter":f"emailaddress1 eq '{e}'","$select":"leadid","$top":"1"}).get("value"):return False
 source=compact_source_url(x["source"])
 p={"companyname":truncate_utf16(x["company"],100),"emailaddress1":truncate_utf16(x["email"],100),"websiteurl":truncate_utf16(x["url"],200),"subject":SUBJECT,
 "description":truncate_utf16("Potential B2B property-management prospect. Public source: "+x["source"]+" | Product: "+SITE+" | Verify fit and lawful contact basis before outreach.",1800)}
 p.update({fld("city"):truncate_utf16(x["country"],100),fld("category"):"property management / condominium administration",fld("sourceurl"):source,fld("status"):"new",fld("discoveredat"):TODAY,fld("confidence"):0.7,fld("suppressed"):False,fld("deliverystatus"):"discovered"})
 api("POST","/leads",p);return True
def collect():
 existing=len(rows());added=0
 if existing>=CAP:print(f"Daily cap reached: {existing}/{CAP}");return
 terms=("condominio","condomínio","condominios","condomínios","consorcio","consórcio","propiedad horizontal","administración de edificios","administradora","gestão condominial","comunidad")
 for market,country,queries in MARKETS:
  for q in queries:
   if existing+added>=CAP:break
   try: results=search(q)
   except Exception as e:print("Search skipped:",str(e)[:120]);continue
   for z in results:
    if existing+added>=CAP:break
    url=z.get("url","")
    if not url.startswith("https://"):continue
    host=(urlparse(url).hostname or "").lower().removeprefix("www.")
    if not host or any(x in host for x in BLOCKED):continue
    title=(z.get("title") or host).split(" | ")[0][:100];snippet=z.get("content","")
    if not any(t in (title+" "+snippet+" "+url).lower() for t in terms):continue
    for email in contacts(url,snippet):
     try:
      if add({"company":title,"email":email,"url":url,"source":url,"country":country,"market":market}):added+=1
     except Exception as e:print("Lead skipped:",str(e)[:120])
     if existing+added>=CAP:break
   time.sleep(.25)
 print(f"LATAM property-management leads collected: {added}; cap {CAP}; total today {existing+added}")
def report():
 rs=rows()
 if not rs:print("No new LATAM prospects today; no report.");return
 key=os.getenv("RESEND_API_KEY");sender=os.getenv("EMAIL_FROM");admin=os.getenv("ADMIN_EMAIL")
 if not all((key,sender,admin)):raise RuntimeError("RESEND_API_KEY/EMAIL_FROM/ADMIN_EMAIL missing")
 tr=[]
 for i,r in enumerate(rs,1):
  city=html.escape(str(r.get(fld("city")) or ""));name=html.escape(str(r.get("companyname") or ""));email=html.escape(str(r.get("emailaddress1") or ""))
  src=html.escape(str(r.get(fld("sourceurl")) or r.get("websiteurl") or ""),quote=True)
  tr.append(f'<tr><td>{i}</td><td>{name}</td><td>{city}</td><td>{email}</td><td><a href="{src}">Źródło</a></td></tr>')
 body=f'<div style="font-family:Arial;color:#14233b"><h1 style="color:#1557d5">ServiceApp — Property Management LATAM</h1><p>{len(rs)} nowych firm do sprawdzenia · {TODAY}</p><p>Strona produktu: <a href="{SITE}">{SITE}</a></p><p>ServiceApp wspiera administratorów w komunikacji z mieszkańcami, zgłoszeniach usterek, dokumentach cyfrowych, powiadomieniach i obsłudze wielojęzycznej.</p><table border="1" cellpadding="8" style="border-collapse:collapse"><tr><th>#</th><th>Firma</th><th>Kraj / rynek</th><th>Publiczny e-mail</th><th>Źródło</th></tr>{"".join(tr)}</table><p><a href="{SITE}" style="display:inline-block;background:#1557d5;color:white;padding:14px 22px;text-decoration:none;border-radius:6px">Poznaj ServiceApp</a></p><p style="font-size:12px;color:#667">To potencjalni klienci do weryfikacji, nie potwierdzone zapytania zakupowe. Agent nie wysyła wiadomości do firm. Kontakt wymaga ręcznej akceptacji i sprawdzenia lokalnych przepisów.</p></div>'
 r=requests.post(API+"/emails",headers={"Authorization":"Bearer "+key},json={"from":sender,"to":[admin],"subject":f"ServiceApp LATAM — {len(rs)} firm do sprawdzenia ({TODAY})","html":body},timeout=30);r.raise_for_status()
 print(f"Owner report sent to {admin}; no prospect emails sent.")
if __name__=="__main__":
 action=sys.argv[1] if len(sys.argv)>1 else "collect-report"
 if action in ("run","collect-report"):collect();report()
 elif action=="collect":collect()
 elif action=="report":report()
 else:raise SystemExit("Usage: agent.py [collect|report|collect-report]")
