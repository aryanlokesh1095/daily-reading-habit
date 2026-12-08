"""Search the legally free catalogues for books that match what the user feels like reading.

    python find_books.py --q "stoic philosophy" --q "self discipline" [--max 15]
    python find_books.py --subject "Philosophy" --max 10
    python find_books.py --refresh-catalog          # re-download the Gutenberg catalogue (monthly)

Sources (free, no keys): Standard Ebooks (live search, best-made editions) and the Project
Gutenberg catalogue (kept locally in data/pg_catalog.csv, ~75k books). Every result says
whether it is public domain where you live (all authors and translators died more than pd_years ago; see config.toml).
Writes data/candidates.json. Claude reads it, picks 3, and writes the why lines.
"""
import argparse
import csv
import html
import json
import re
import time
import urllib.parse

import shelf_net as net
from fetch_book import PD_CUTOFF, pd_check, parse_catalog_people, pick_match

CATALOG = net.DATA / "pg_catalog.csv"


def refresh_catalog():
    _, _, b = net.get("https://gutenberg.pglaf.org/cache/epub/feeds/pg_catalog.csv.gz", timeout=900)
    if b[:2] == b"\x1f\x8b":
        import gzip
        b = gzip.decompress(b)
    CATALOG.write_bytes(b)
    print(f"Catalogue saved: {len(b)/1e6:.1f} MB")


def load_catalog():
    if not CATALOG.exists():
        return []
    with open(CATALOG, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("Language") == "en" and r.get("Type") == "Text"]


def norm(s):
    return re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())


def search_pg(rows, queries, subject, limit):
    stop = {"the", "and", "for", "with", "from", "into", "book", "books"}
    terms = [[w for w in norm(q).split() if len(w) > 2 and w not in stop] for q in queries]
    out = []
    for r in rows:
        title, subj, shelf, auth = norm(r["Title"]), norm(r["Subjects"]), norm(r.get("Bookshelves", "")), norm(r["Authors"])
        if subject and subject.lower() not in (r["Subjects"] + " " + r.get("Bookshelves", "")).lower():
            continue
        score = 3 if subject else 0
        for ts in terms:
            hit, matched = 0, 0
            for w in ts:
                if f" {w} " in f" {title} ":
                    hit += 3; matched += 1
                elif f" {w} " in f" {subj} {shelf} ":
                    hit += 2; matched += 1
                elif f" {w} " in f" {auth} ":
                    hit += 1; matched += 1
            if ts and matched == len(ts):   # every word of the query matched somewhere
                score += hit
        if score <= 0:
            continue
        people = parse_catalog_people(r["Authors"])
        ok, why = pd_check(people)
        if not ok:
            continue
        out.append({
            "source": "Project Gutenberg", "pg": r["Text#"], "title": re.split(r"\r?\n", r["Title"])[0].strip(),
            "author": " & ".join(p["name"] for p in people if p["role"] == "author"),
            "translator": " & ".join(p["name"] for p in people if p["role"] == "translator") or None,
            "issued": r.get("Issued"), "subjects": r["Subjects"][:200], "shelves": r.get("Bookshelves", "")[:160],
            "pd": why, "score": score, "fetch": f"python fetch_book.py --pg {r['Text#']}",
        })
    out.sort(key=lambda x: (-x["score"], int(x["pg"])))
    return out[:limit]


def search_se(queries, rows_by_title, limit):
    """Standard Ebooks ranks by relevance, so keep only the top few results per query."""
    out, seen = [], set()
    per_query = max(3, limit // max(1, len(queries)))
    for q in queries:
        taken = 0
        try:
            page = net.get_text("https://standardebooks.org/ebooks?" + urllib.parse.urlencode({"query": q, "per-page": 48}), timeout=40)
        except Exception as e:
            print(f"Standard Ebooks search failed for {q!r}: {e}")
            continue
        for li in re.findall(r'<li typeof="schema:Book"(.*?)</li>', page, re.S):
            if "not-pd" in li:
                continue
            path = re.search(r'about="(/ebooks/[^"]+)"', li)
            names = [html.unescape(n).strip() for n in re.findall(r'property="schema:name">([^<]+)', li)]
            if not path or path.group(1) in seen or not names:
                continue
            seen.add(path.group(1))
            title, author = names[0], (names[1] if len(names) > 1 else "")
            # date the author from the Gutenberg catalogue (Standard Ebooks doesn't print death years)
            segs = path.group(1).strip("/").split("/")
            tr_slug = segs[3] if len(segs) > 3 else None
            match = pick_match(rows_by_title.get(norm(title).strip()[:40], []), author, tr_slug)
            people = parse_catalog_people(match["Authors"]) if match else []
            has_tr = bool(tr_slug)
            if has_tr and match and not any(p["role"] == "translator" for p in people):
                people = []
            ok, why = pd_check(people)
            out.append({
                "source": "Standard Ebooks", "se": path.group(1), "title": title, "author": author, "query": q,
                "pd": why if ok else f"CHECK: {why}", "pd_ok": ok,
                "fetch": f"python fetch_book.py --se {path.group(1)}" + ("" if ok else "  (add --death 'Name:role:YEAR' after checking)"),
            })
            taken += 1
            if len(out) >= limit or taken >= per_query:
                break
        if len(out) >= limit:
            return out
        time.sleep(1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--q", action="append", default=[], help="search words; repeat for several")
    ap.add_argument("--subject", help="Gutenberg subject or bookshelf text, e.g. 'Philosophy' or 'Science fiction'")
    ap.add_argument("--max", type=int, default=12)
    ap.add_argument("--refresh-catalog", action="store_true")
    a = ap.parse_args()
    if a.refresh_catalog:
        refresh_catalog()
        if not a.q and not a.subject:
            return
    rows = load_catalog()
    if not rows:
        print("No local Gutenberg catalogue yet; run --refresh-catalog (takes a few minutes). Searching Standard Ebooks only.")
    by_title = {}
    for r in rows:
        by_title.setdefault(norm(re.split(r"\r?\n", r["Title"])[0]).strip()[:40], []).append(r)
    se = search_se(a.q, by_title, a.max) if a.q else []
    pg = search_pg(rows, a.q, a.subject, a.max) if rows else []
    res = {"queries": a.q, "subject": a.subject, "pd_cutoff_death_year": PD_CUTOFF, "standard_ebooks": se, "gutenberg": pg}
    (net.DATA / "candidates.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Standard Ebooks ({len(se)}):")
    for x in se:
        print(f"  {x['title']} — {x['author']}  [{x['pd'][:70]}]  {x['se']}")
    print(f"Gutenberg ({len(pg)}):")
    for x in pg:
        print(f"  #{x['pg']} {x['title'][:70]} — {x['author'][:40]}  score {x['score']}")
    print(f"Saved data/candidates.json")


if __name__ == "__main__":
    main()
