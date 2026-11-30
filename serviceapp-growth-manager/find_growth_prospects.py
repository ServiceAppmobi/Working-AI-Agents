#!/usr/bin/env python3
"""Research public influencer and business-partner prospects for ServiceApp.

Uses Tavily search snippets only. It does not scrape private profiles, collect
personal contact details, send messages, or create CRM records.
"""
from __future__ import annotations
import csv, json, os, re, sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API = "https://api.tavily.com/search"
QUERIES = {
    "influencer": [
        "micro influencer São Paulo reforma casa decoração serviços locais Instagram",
        "criador de conteúdo São Paulo bairro casa manutenção dicas Instagram",
        "influenciador local São Paulo vida de bairro comunidade residencial",
        "TikTok criadores São Paulo reforma limpeza casa organização",
    ],
    "partner": [
        "administradora de condomínios São Paulo contato parceria",
        "imobiliária São Paulo administração locação parceria serviços manutenção",
        "empresa de mudança São Paulo parceria indicação serviços residenciais",
        "loja material construção São Paulo parceria profissionais autônomos",
        "síndico profissional São Paulo administradora condomínios",
    ],
}
UA = "ServiceApp-Growth-Prospect-Research/1.0"

def search(query: str, key: str) -> list[dict]:
    payload = json.dumps({"api_key": key, "query": query, "search_depth": "basic",
                          "max_results": 10, "include_answer": False}).encode()
    req = Request(API, data=payload, headers={"Content-Type":"application/json","User-Agent":UA}, method="POST")
    try:
        with urlopen(req, timeout=35) as response:
            data = json.loads(response.read().decode("utf-8"))
            return data.get("results", [])
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        print(f"Search warning for {query!r}: {exc}", file=sys.stderr)
        return []

def clean_url(url: str) -> str:
    return url.split("#",1)[0].rstrip("/")

def collect(key: str) -> list[dict]:
    rows, seen = [], set()
    for kind, queries in QUERIES.items():
        for query in queries:
            for item in search(query + " São Paulo Brasil", key):
                url = clean_url(str(item.get("url") or ""))
                if not url.startswith(("https://","http://")) or url in seen:
                    continue
                seen.add(url)
                title = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()
                snippet = re.sub(r"\s+", " ", str(item.get("content") or "")).strip()
                if not title or not snippet:
                    continue
                rows.append({"type":kind,"title":title[:180],"url":url,
                             "snippet":snippet[:700],"source_query":query})
    return rows

def main() -> int:
    key = os.getenv("TAVILY_API_KEY", "").strip()
    out = Path(os.getenv("PROSPECT_OUTPUT_DIR", "growth-prospects"))
    out.mkdir(parents=True, exist_ok=True)
    if not key:
        (out/"README.txt").write_text(
            "TAVILY_API_KEY is not configured. Add it as a repository Actions secret to enable public-web research.\n",
            encoding="utf-8")
        print("TAVILY_API_KEY missing; wrote setup notice.")
        return 0
    rows = collect(key)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    csv_path = out/f"prospects-{stamp}.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=["type","title","url","snippet","source_query"])
        writer.writeheader()
        writer.writerows(rows)
    lines = ["# ServiceApp São Paulo growth prospects", "",
             f"Research date (UTC): {stamp}", f"Public search results: {len(rows)}", "",
             "Review each result manually before contact. No messages were sent and no CRM records were created.", ""]
    for kind in ("influencer","partner"):
        subset = [r for r in rows if r["type"] == kind]
        lines += [f"## {kind.title()} candidates ({len(subset)})", ""]
        for r in subset:
            lines += [f"- **[{r['title']}]({r['url']})**", f"  - {r['snippet']}", f"  - Query: {r['source_query']}", ""]
    (out/"report.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    print(f"Research complete: {len(rows)} public candidates; CSV={csv_path}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
