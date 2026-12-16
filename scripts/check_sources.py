#!/usr/bin/env python3
"""For every news, customer, partner or founder row added since a git ref, open its link and ask
Claude whether the page supports the row. Prints a Markdown table (for the job summary).

    ANTHROPIC_API_KEY=... python scripts/check_sources.py origin/main

Advisory: always exits 0. The same check, run over 762 existing rows, is what found the errors
fixed in this PR (see the PR description).
"""
import csv, io, json, os, re, subprocess, sys
import anthropic, requests
from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = "claude-opus-5-5"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"
FILES = {
    "ai_for_hedge_funds_news.csv": lambda r: (f"{r['company']} — {r['type']} event dated {r['date']}: \"{r['title']}\"."
                                              + (f" Round {r['round']}, amount {r['amount'] or '(blank)'}." if r["type"] == "Funding" else ""), r["url"]),
    "ai_for_hedge_funds_customers.csv": lambda r: (f"{r['customer']} ({r['customer_type']}) uses {r['company']}'s product (evidence: {r['source_type']}).", r["url"]),
    "ai_for_hedge_funds_partners.csv": lambda r: (f"{r['partner']} has a significant partnership with {r['company']}: {r['what']}.", r["url"]),
    "ai_for_hedge_funds_founders.csv": lambda r: (f"{r['founder']} (founder of {r['company']}) worked at {r['firm']} as {r['role']} {r['years']}.", r["source"]),
}
SYSTEM = """You check rows of a public tracker of AI startups for investment firms against the page each row cites.
Judge only from the page text. Verdicts: supported; partially_supported (real, but a field such as amount, round, date or name is wrong or not on the page); contradicted; not_in_source (page readable but doesn't say it); source_unusable (blocked, empty or unrelated).
Logo evidence: image alt text and file names are listed under IMAGES. Quote the shortest span that decides it."""
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "quote", "note"], "properties": {
    "verdict": {"type": "string", "enum": ["supported", "partially_supported", "contradicted", "not_in_source", "source_unusable"]},
    "quote": {"type": "string"}, "note": {"type": "string"}}}


def page_text(url):
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=25)
        if "pdf" in r.headers.get("content-type", ""):
            return "(PDF: not read by this check)"
        s = BeautifulSoup(r.text, "html.parser")
        imgs = " ".join(filter(None, (i.get("alt") or os.path.basename(i.get("src", "")) for i in s.find_all("img"))))
        for t in s(["script", "style", "noscript"]):
            t.decompose()
        return (f"HTTP {r.status_code}\n" + re.sub(r"\s+", " ", s.get_text(" "))[:30000] + "\nIMAGES: " + imgs[:3000])
    except requests.RequestException as e:
        return f"(fetch failed: {e})"


def added_rows(ref):
    out = []
    for f, make in FILES.items():
        path = f"_data/{f}"
        old = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=ROOT, capture_output=True, text=True).stdout
        seen = {json.dumps(r, sort_keys=True) for r in csv.DictReader(io.StringIO(old))} if old else set()
        for r in csv.DictReader(open(os.path.join(ROOT, path), encoding="utf-8")):
            if json.dumps(r, sort_keys=True) not in seen:
                claim, url = make(r)
                out.append((f, r["company"], claim, url))
    return out


def main():
    rows = added_rows(sys.argv[1] if len(sys.argv) > 1 else "origin/main")
    print(f"### Source check: {len(rows)} new or changed rows\n")
    if not rows:
        return
    client = anthropic.Anthropic()
    print("| verdict | company | claim | quote / note |\n|---|---|---|---|")
    for f, company, claim, url in rows:
        if not url.startswith("http"):
            v = {"verdict": "source_unusable", "quote": "", "note": "no link"}
        else:
            m = client.messages.create(
                model=MODEL, max_tokens=4000, output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
                system=SYSTEM, messages=[{"role": "user", "content": f"CLAIM: {claim}\nURL: {url}\n\nPAGE:\n{page_text(url)}"}])
            try:
                v = json.loads(next(b.text for b in m.content if b.type == "text"))
            except (StopIteration, json.JSONDecodeError):
                v = {"verdict": "error", "quote": "", "note": m.stop_reason}
        flag = "" if v["verdict"] == "supported" else "**"
        cell = (v["quote"] or v["note"]).replace("|", "/")[:200]
        print(f"| {flag}{v['verdict']}{flag} | {company} | [{claim[:120].replace('|', '/')}]({url}) | {cell} |")


if __name__ == "__main__":
    main()
