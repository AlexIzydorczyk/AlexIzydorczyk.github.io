#!/usr/bin/env python3
"""Check the tracker CSVs against the rules in README.md.

    python scripts/verify_data.py            # every row
    python scripts/verify_data.py --changed origin/main   # only rows added or changed since a git ref

Exits 1 when any error is found; warnings are printed but don't fail.
Standard library only, so it runs in a bare GitHub Action.
"""
import csv, os, re, subprocess, sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, "_data")
PAGE = os.path.join(ROOT, "ai-for-hedge-funds.md")

NEWS_TYPES = {"Funding", "Customer", "Partnership", "Product", "M&A", "Rebrand", "People", "Milestone", "Profile", "Shutdown", "Pivot"}
CUST_TYPES = {"Bank", "Hedge fund", "Asset manager", "Private equity", "Private credit", "Venture capital",
              "Pension/Endowment", "Insurance", "Broker/Exchange", "Other financial"}
CUST_SRC = {"Customer announcement", "News", "Press release", "Case study", "Company post", "Testimonial", "Logo"}
PART_SRC = {"Partner announcement", "Press release", "Company post", "News", "Case study"}
PART_TYPES = {"Data & research", "AI lab", "Cloud & software", "Exchange & market infrastructure", "Consulting", "Other"}
MEDIA_TYPES = {"Podcast", "Talk", "Video"}
AGGREGATORS = re.compile(r"(finance\.yahoo\.com|investing\.com|markets\.businessinsider\.com|msn\.com|marketscreener\.com|newsbreak\.com)", re.I)
# mirrors _includes/tracker-usd.html: ~ + , ≈ are stripped, then an optional currency, a number and K/M/B
AMOUNT = re.compile(r"^(\$|USD ?|€|EUR ?|£|GBP ?|CHF ?|C\$|A\$|S\$|HK\$|RMB ?|CN¥|¥|₩|₹|₪|SEK ?)?\s?\d+(\.\d+)?\s?(K|k|M|B)?$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LINK_NAME = re.compile(r"\[([^\]]+)\]\([^)]*\)")


def load(name):
    with open(os.path.join(D, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def legend(section):
    """Names under legend.<section> in the page front matter (no YAML dependency)."""
    names, on = set(), False
    for line in open(PAGE, encoding="utf-8"):
        if line.startswith("---") and on:
            break
        if re.match(rf"^  {section}:\s*$", line):
            on = True
            continue
        if on:
            if re.match(r"^  \S", line):
                break
            m = re.match(r"^\s+- name:\s*(.+?)\s*$", line)
            if m:
                names.add(m.group(1).strip("\"'"))
    return names


def changed_keys(ref):
    """Rows (file, exact line) added or modified since ref."""
    out = defaultdict(set)
    diff = subprocess.run(["git", "diff", "-U0", ref, "--", "_data"], cwd=ROOT, capture_output=True, text=True).stdout
    f = None
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            f = os.path.basename(line[6:])
        elif line.startswith("+") and not line.startswith("+++") and f:
            out[f].add(line[1:])
    return out


def main():
    only = None
    if "--changed" in sys.argv:
        only = changed_keys(sys.argv[sys.argv.index("--changed") + 1])
    errors, warns = [], []

    def keep(fname, row, raw):
        return only is None or raw in only.get(fname, set())

    def rows(fname):
        path = os.path.join(D, fname)
        lines = open(path, encoding="utf-8").read().splitlines()
        rdr = load(fname)
        # pair parsed rows with their raw line when rows are single-line (true for these files)
        raws = lines[1:] if len(lines) - 1 == len(rdr) else [None] * len(rdr)
        return [(r, raw, i + 2) for i, (r, raw) in enumerate(zip(rdr, raws))]

    main_rows = load("ai_for_hedge_funds.csv")
    companies = {r["company"] for r in main_rows}
    cats, focus, status = legend("category"), legend("focus"), legend("status")

    # main file
    for r, raw, ln in rows("ai_for_hedge_funds.csv"):
        if not keep("ai_for_hedge_funds.csv", r, raw):
            continue
        at = f"ai_for_hedge_funds.csv:{ln} {r['company']}"
        for col, allowed in (("category", cats), ("focus", focus), ("status", status)):
            if allowed and r.get(col) and r[col] not in allowed:
                errors.append(f"{at}: {col} '{r[col]}' not in the page legend")
        if r.get("comment") and r.get("status") == "Active":
            warns.append(f"{at}: comment is for status commentary but status is Active: '{r['comment'][:60]}'")
        if r.get("valuation") and not (r.get("valuation_date") and r.get("valuation_url")):
            errors.append(f"{at}: valuation without valuation_date/valuation_url")
        if r.get("valuation_date") and not DATE.match(r["valuation_date"]):
            errors.append(f"{at}: valuation_date '{r['valuation_date']}' is not YYYY-MM-DD")
    dup = [c for c, n in Counter(r["company"] for r in main_rows).items() if n > 1]
    for c in dup:
        errors.append(f"ai_for_hedge_funds.csv: duplicate company '{c}'")

    founders_of = {r["company"]: {m.group(1).strip() for m in LINK_NAME.finditer(r.get("founders", ""))} |
                   {x.strip() for x in LINK_NAME.sub("", r.get("founders", "")).split(",") if x.strip()} for r in main_rows}

    # news
    news = rows("ai_for_hedge_funds_news.csv")
    url_seen = defaultdict(list)
    rounds = defaultdict(list)
    for r, raw, ln in news:
        url_seen[r["url"]].append(ln)
        if r["type"] == "Funding" and r["round"] and r["round"] != "Funding":
            rounds[(r["company"], r["round"])].append((ln, r["date"], r["amount"]))
        if not keep("ai_for_hedge_funds_news.csv", r, raw):
            continue
        at = f"news.csv:{ln} {r['company']}"
        if r["company"] not in companies:
            errors.append(f"{at}: company not in main file")
        if not DATE.match(r["date"]):
            errors.append(f"{at}: date '{r['date']}' is not YYYY-MM-DD")
        if r["type"] not in NEWS_TYPES:
            errors.append(f"{at}: type '{r['type']}' not allowed")
        if r["type"] == "Funding":
            if not r["round"]:
                errors.append(f"{at}: Funding row without round (use 'Funding' if unknown)")
            if r["amount"] and not AMOUNT.match(re.sub(r"[~+,≈]", "", r["amount"]).strip()):
                errors.append(f"{at}: amount '{r['amount']}' won't be read by the Total raised column")
        elif r["round"] or r["amount"]:
            warns.append(f"{at}: round/amount set on a {r['type']} row")
        if not r["url"].startswith("http"):
            errors.append(f"{at}: url missing")
        if AGGREGATORS.search(r["url"]):
            errors.append(f"{at}: aggregator copy ({r['url'][:60]}); link the original")
    for u, lns in url_seen.items():
        if len(lns) > 1 and only is None:
            warns.append(f"news.csv: same url on lines {lns}: {u[:80]}")
    for (c, rd), xs in rounds.items():
        if len(xs) > 1 and only is None:
            warns.append(f"news.csv: {c} has {len(xs)} '{rd}' Funding rows {xs}; one post per round unless they are separate rounds")

    # customers
    names = defaultdict(set)
    for r, raw, ln in rows("ai_for_hedge_funds_customers.csv"):
        names[re.sub(r"[^a-z0-9]", "", r["customer"].lower())].add(r["customer"])
        if not keep("ai_for_hedge_funds_customers.csv", r, raw):
            continue
        at = f"customers.csv:{ln} {r['company']} / {r['customer']}"
        if r["company"] not in companies:
            errors.append(f"{at}: company not in main file")
        if r["customer_type"] not in CUST_TYPES:
            errors.append(f"{at}: customer_type '{r['customer_type']}' not allowed")
        if r["source_type"] not in CUST_SRC:
            errors.append(f"{at}: source_type '{r['source_type']}' not allowed")
        if r.get("date") and not DATE.match(r["date"]):
            warns.append(f"{at}: date '{r['date']}' is not YYYY-MM-DD")
        if r.get("url") and AGGREGATORS.search(r["url"]):
            errors.append(f"{at}: aggregator copy; link the original")
    for k, v in names.items():
        if len(v) > 1:
            errors.append(f"customers.csv: same firm spelled {sorted(v)}; use one spelling")

    # partners
    per = Counter()
    for r, raw, ln in rows("ai_for_hedge_funds_partners.csv"):
        per[r["company"]] += 1
        if not keep("ai_for_hedge_funds_partners.csv", r, raw):
            continue
        at = f"partners.csv:{ln} {r['company']} / {r['partner']}"
        if r["company"] not in companies:
            errors.append(f"{at}: company not in main file")
        if r["source_type"] not in PART_SRC:
            errors.append(f"{at}: source_type '{r['source_type']}' not allowed")
        if r["partner_type"] not in PART_TYPES:
            warns.append(f"{at}: partner_type '{r['partner_type']}' will show under Other")
    for c, n in per.items():
        if n > 6:
            errors.append(f"partners.csv: {c} has {n} partners (README: at most six)")

    # founders
    for r, raw, ln in rows("ai_for_hedge_funds_founders.csv"):
        if not keep("ai_for_hedge_funds_founders.csv", r, raw):
            continue
        at = f"founders.csv:{ln} {r['company']} / {r['founder']}"
        if r["company"] not in companies:
            errors.append(f"{at}: company not in main file")
        elif r["founder"] not in founders_of.get(r["company"], set()):
            errors.append(f"{at}: founder not in the company's founders cell")
        role = r.get("role", "")
        if re.search(r"\b(intern|internship|summer analyst|summer associate)\b", role, re.I) and not re.search(r"\b(after|earlier|then|full-time)\b", role, re.I):
            errors.append(f"{at}: internships and summer stints don't count")

    # media
    for r, raw, ln in rows("ai_for_hedge_funds_media.csv"):
        if not keep("ai_for_hedge_funds_media.csv", r, raw):
            continue
        at = f"media.csv:{ln} {r['company']}"
        if r["company"] not in companies:
            errors.append(f"{at}: company not in main file")
        if r["type"] not in MEDIA_TYPES:
            errors.append(f"{at}: type '{r['type']}' not allowed")

    for w in warns:
        print("warning:", w)
    for e in errors:
        print("ERROR:", e)
    print(f"{len(errors)} errors, {len(warns)} warnings")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
