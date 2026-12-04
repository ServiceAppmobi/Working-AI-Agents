#!/usr/bin/env python3
"""Public Promedion / Dr Kamil Pietrasik patient-experience monitor with Resend email alerts."""
import json, os, re, html, urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

TARGET_EMAIL = "karolak.pawel@gmail.com"
QUERIES = [
    '"Promedion" clinic patient review',
    '"Promedion" "Kamil Pietrasik" opinie',
    '"Kamil Pietrasik" plastic surgery review',
    '"Kamil Pietrasik" chirurgia plastyczna opinie',
    '"Kamil Pietrasik" chirurg skarga reklamacja',
    'Promedion klinika chirurgia plastyczna opinie forum',
    'Promedion powikłania nieudany zabieg',
    'Promedion dokumentacja medyczna odmowa',
    'Promedion reklamacja brak odpowiedzi pacjent',
    '"Kamil Pietrasik" complications complaint',
    '"Kamil Pietrasik" medical records complaint',
    '"Promedion" patient complaint postoperative care',
    '"Promedion" forum patient experience',
    '"Klinika Promedion" negatywne opinie',
    '"Promedion" cirugía opiniones reclamación',
    '"Promedion" patient experiences',
]
ROOT = Path("research/promedion")
ROOT.mkdir(parents=True, exist_ok=True)
STATE_FILE = ROOT / "seen.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PublicPatientExperienceMonitor/1.0)"}

def fetch_feed(source, query, url):
    try:
        req=urllib.request.Request(url,headers=HEADERS)
        root=ET.fromstring(urllib.request.urlopen(req,timeout=25).read())
        items=[]
        for item in root.findall(".//item"):
            title=(item.findtext("title") or "").strip()
            link=(item.findtext("link") or "").strip()
            description=html.unescape(re.sub(r"<[^>]+>"," ",item.findtext("description") or ""))
            description=re.sub(r"\\s+"," ",description).strip()[:1500]
            published=(item.findtext("pubDate") or "").strip()
            if title and link:
                items.append({"title":title,"url":link,"description":description,"published":published,"feed":source,"query":query})
        return items
    except Exception as e:
        print(f"Feed error ({source}, {query}): {e}")
        return []

def translate_url(url, language):
    return "https://translate.google.com/translate?sl=auto&tl="+language+"&u="+urllib.parse.quote(url,safe="")

def send_resend(items, timestamp):
    key=os.environ.get("RESEND_API_KEY","").strip()
    sender=os.environ.get("EMAIL_FROM","").strip()
    if not key or not sender:
        raise RuntimeError("Resend email is not configured: required Actions secrets RESEND_API_KEY and EMAIL_FROM")
    html_parts=[f"<h2>Promedion / Dr Kamil Pietrasik — public patient-experience monitor</h2><p>{timestamp} · {len(items)} new item(s)</p>"]
    text_parts=[f"PROMEDION / DR KAMIL PIETRASIK — {len(items)} new public results", timestamp, ""]
    for item in items:
        title=html.escape(item["title"])
        excerpt=html.escape(item["description"] or "(No indexed excerpt available)")
        link=html.escape(item["url"],quote=True)
        pl=html.escape(translate_url(item["url"],"pl"),quote=True)
        en=html.escape(translate_url(item["url"],"en"),quote=True)
        html_parts.append(f"<hr><h3>{title}</h3><p><b>Published:</b> {html.escape(item['published'] or 'date unknown')}<br><b>Search:</b> {html.escape(item['query'])}<br><b>Feed:</b> {html.escape(item['feed'])}</p><p><a href='{link}'>Original source</a> | <a href='{pl}'>Translate to Polish</a> | <a href='{en}'>Translate to English</a></p><blockquote>{excerpt}</blockquote><p><b>Verification:</b> Search-index result only. Patient accounts and allegations have not been independently verified and should not be treated as established facts.</p>")
        text_parts.extend([item["title"],f"Published: {item['published'] or 'unknown'}",f"Query: {item['query']}",f"Source feed: {item['feed']}",f"URL: {item['url']}",f"Polish translation link: {translate_url(item['url'],'pl')}",f"English translation link: {translate_url(item['url'],'en')}",f"Excerpt: {item['description'] or '(none)' }","Verification: Search result, not independently verified. Claims/allegations are not established facts.",""])
    html_parts.extend(["<hr><h3>Informacja dla osób rozważających zabieg (PL)</h3><p>Przed podjęciem decyzji warto niezależnie sprawdzić relacje pacjentów dotyczące rezultatów, opieki pooperacyjnej, komplikacji, dokumentacji medycznej i obsługi reklamacji. Linki prowadzą do oryginalnych źródeł. Są to wyniki wyszukiwania; niektóre mogą zawierać osobiste relacje lub niezweryfikowane zarzuty.</p>","<h3>Information for prospective patients (EN)</h3><p>Prospective patients should independently review patient accounts about outcomes, postoperative support, complications, medical records and complaint handling. Links lead to original sources. Search results may include personal accounts or unverified allegations.</p>"])
    payload={"from":sender,"to":[TARGET_EMAIL],"subject":f"PROMEDION ALERT — {len(items)} new public review/patient results — {timestamp}","html":"".join(html_parts),"text":"\\n".join(text_parts)}
    req=urllib.request.Request("https://api.resend.com/emails",data=json.dumps(payload).encode(),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json","User-Agent":"PromedionPatientMonitor/1.0"},method="POST")
    try:
        with urllib.request.urlopen(req,timeout=35) as response:
            result=json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        response_body=error.read().decode("utf-8",errors="replace")
        try:
            details=json.loads(response_body)
        except json.JSONDecodeError:
            details={"message":response_body.strip()}
        message=details.get("message") or details.get("error") or error.reason
        raise RuntimeError(f"Resend API rejected the email (HTTP {error.code}): {message}") from error
    print("Resend delivered accepted response:",result.get("id","(id unavailable)"))

def main():
    all_results=[]
    for q in QUERIES:
        feeds=[
            ("Google News RSS", "https://news.google.com/rss/search?q="+urllib.parse.quote(q)+"&hl=pl&gl=PL&ceid=PL:pl"),
            ("Bing News RSS", "https://www.bing.com/news/search?q="+urllib.parse.quote(q)+"&format=rss"),
            ("Google News RSS EN", "https://news.google.com/rss/search?q="+urllib.parse.quote(q)+"&hl=en&gl=US&ceid=US:en"),
        ]
        for source,url in feeds:
            all_results.extend(fetch_feed(source,q,url))
    unique={}
    for item in all_results:
        unique.setdefault(item["url"].split("&utm_")[0],item)
    found=list(unique.values())
    try: state=json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception: state={"seen_urls":[],"pending":[]}
    seen=set(state.get("seen_urls",[]))
    pending=list(state.get("pending",[]))
    pending_urls={x["url"] for x in pending}
    fresh=[x for x in found if x["url"] not in seen and x["url"] not in pending_urls]
    alert_items=pending+fresh
    timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    print(f"RSS unique items={len(found)} new={len(fresh)} queued={len(pending)}")
    if not alert_items:
        print("No new results.")
        return
    lines=["# Promedion / Dr Kamil Pietrasik — public patient-experience monitoring",f"Generated: {timestamp}",f"New/queued results: {len(alert_items)}",""]
    for x in alert_items:
        lines.extend([f"## {x['title']}",f"- Date: {x['published'] or 'unknown'}",f"- Query: {x['query']}",f"- Feed: {x['feed']}",f"- Original: {x['url']}",f"- Translate PL: {translate_url(x['url'],'pl')}",f"- Translate EN: {translate_url(x['url'],'en')}","",x["description"],"","Classification: unverified search result; personal accounts/allegations are not established facts.",""])
    lines.extend(["## Patient information template (PL)","Osoby rozważające zabieg powinny niezależnie sprawdzić relacje pacjentów dotyczące wyników, opieki pooperacyjnej, komplikacji, dokumentacji medycznej i reklamacji. Linki powyżej prowadzą do oryginalnych źródeł; relacje i zarzuty nie są automatycznie potwierdzonymi faktami.","","## Patient information template (EN)","Prospective patients should independently review patient accounts concerning outcomes, postoperative care, complications, medical records and complaints. Source links are provided above; accounts and allegations are not automatically verified facts."])
    report="\\n".join(lines)
    (ROOT/"latest.md").write_text(report,encoding="utf-8")
    (ROOT/f"report-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')}.md").write_text(report,encoding="utf-8")
    # Only mark alerts as delivered if the Resend request succeeds. Otherwise retain queue and fail the run.
    send_resend(alert_items,timestamp)
    seen.update(x["url"] for x in alert_items)
    STATE_FILE.write_text(json.dumps({"updated_utc":datetime.now(timezone.utc).isoformat(),"seen_urls":sorted(seen),"pending":[]},ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"Alert email sent to {TARGET_EMAIL}; marked {len(alert_items)} links as delivered.")

if __name__=="__main__":
    main()
