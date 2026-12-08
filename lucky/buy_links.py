"""Find genuine places to buy a book in your country, for Lucky's paid picks. Standard library only, no API keys.

    python buy_links.py --title "Bad Blood" --author "John Carreyrou"

Lookups use only the stores' own official catalogue APIs (Apple's iTunes Search API and the
Google Books API). Every link printed is checked against STORE_LINK_HOSTS: your Amazon store,
Apple Books and Google Play Books. No affiliate tags, no shorteners, no third-party sellers'
sites. Amazon has no free public API, so its links are search pages on your Amazon domain itself.
Store country, Amazon domain and currency come from [bookshelf] in config.toml.

Prints JSON: {"links": [{"store", "format", "url", "price"?, "drm_free"?}], "notes": [...]}
"""
import argparse
import json
import re
import sys
import unicodedata
import urllib.parse

from shelf_net import get_json
from lucky_config import STORE_COUNTRY, AMAZON_DOMAIN, CURRENCY

LOOKUP_HOSTS = {"itunes.apple.com", "www.googleapis.com"}
# The only shops Lucky ever links to. Adding one is the user's call. Keep STORE_HOSTS in the board in step.
STORE_LINK_HOSTS = {AMAZON_DOMAIN, "books.apple.com", "play.google.com"}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).split()


def title_hit(want, got):
    w, g = set(norm(want)) - {"the", "a", "an", "of"}, set(norm(got))
    return bool(w) and len(w & g) / len(w) >= 0.75


def author_hit(want, got):
    w = [x for x in norm(want) if len(x) > 2]
    g = set(norm(got))
    return not w or w[-1] in g or any(x in g for x in w)


def safe(url):
    p = urllib.parse.urlparse(url or "")
    if p.scheme != "https" or p.hostname not in STORE_LINK_HOSTS or p.username or p.port not in (None, 443):
        return None
    return url


def apple(title, author):
    q = urllib.parse.urlencode({"term": f"{title} {author}", "media": "ebook", "country": STORE_COUNTRY.lower(), "limit": 15})
    try:
        res = get_json("https://itunes.apple.com/search?" + q, hosts=LOOKUP_HOSTS, timeout=30).get("results", [])
    except Exception as e:
        return None, f"Apple Books lookup failed: {e}"
    for r in res:
        if title_hit(title, r.get("trackName", "")) and author_hit(author, r.get("artistName", "")):
            p = urllib.parse.urlparse(r.get("trackViewUrl", ""))
            url = safe(urllib.parse.urlunparse(("https", "books.apple.com", p.path, "", "", "")))
            if not url:
                continue
            price = r.get("formattedPrice") or (f"{CURRENCY}{r['price']:.2f}" if r.get("price") else None)
            return {"store": "Apple Books", "format": "ebook (iPhone Books app)", "url": url, "price": price,
                    "drm_free": False, "match": f"{r.get('trackName')} by {r.get('artistName')}"}, None
    return None, None  # no match in your country's Apple Books store


def google(title, author):
    q = urllib.parse.urlencode({"q": f'intitle:"{title}" inauthor:"{author.split()[-1] if author else ""}"',
                                "country": STORE_COUNTRY, "maxResults": 15, "printType": "books"})
    fallback = {"store": "Google Play Books", "format": "ebook (Play Books app)",
                "url": "https://play.google.com/store/search?" + urllib.parse.urlencode({"q": f"{title} {author}".strip(), "c": "books"})}
    try:
        items = get_json("https://www.googleapis.com/books/v1/volumes?" + q, hosts=LOOKUP_HOSTS, timeout=30, retries=0).get("items", [])
    except Exception:
        # The keyless API is often rate-limited (HTTP 429); a search page on play.google.com still works.
        return fallback, "Google Play Books: catalogue lookup unavailable, linked a Play Store search instead (no price or DRM check)."
    for it in items:
        v, s, a = it.get("volumeInfo", {}), it.get("saleInfo", {}), it.get("accessInfo", {})
        if s.get("saleability") != "FOR_SALE":
            continue
        if not (title_hit(title, v.get("title", "")) and author_hit(author, " ".join(v.get("authors", [])))):
            continue
        url = safe(s.get("buyLink", ""))
        if not url:
            continue
        p = urllib.parse.urlparse(url)
        vid = urllib.parse.parse_qs(p.query).get("id", [it.get("id")])[0]
        url = f"https://play.google.com/store/books/details?id={urllib.parse.quote(vid)}"
        rp = s.get("retailPrice") or s.get("listPrice") or {}
        price = f"{CURRENCY}{rp['amount']:.2f}" if rp.get("amount") is not None else None
        drm_free = any(a.get(k, {}).get("isAvailable") and not a.get(k, {}).get("acsTokenLink") for k in ("epub", "pdf"))
        return {"store": "Google Play Books", "format": "ebook (Play Books app)", "url": url, "price": price,
                "drm_free": bool(drm_free), "match": f"{v.get('title')} by {', '.join(v.get('authors', []))}"}, None
    return fallback, "Google Play Books: no exact match for sale in your country; linked a Play Store search instead."


def amazon(title, author):
    q = f"{title} {author}".strip()
    return [
        {"store": "Amazon", "format": "Kindle ebook", "url": f"https://{AMAZON_DOMAIN}/s?" + urllib.parse.urlencode({"k": q, "i": "digital-text"})},
        {"store": "Amazon", "format": "paperback", "url": f"https://{AMAZON_DOMAIN}/s?" + urllib.parse.urlencode({"k": q, "i": "stripbooks"})},
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--author", default="")
    a = ap.parse_args()
    links, notes = [], []
    for fn in (apple, google):
        hit, note = fn(a.title, a.author)
        if hit:
            links.append(hit)
        if note:
            notes.append(note)
    links += amazon(a.title, a.author)
    links = [l for l in links if safe(l["url"])]
    if any(l.get("drm_free") for l in links):
        notes.append("Google Play sells this without DRM: after buying you can download the EPUB or PDF and add it to Lucky.")
    print(json.dumps({"title": a.title, "author": a.author, "links": links, "notes": notes}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.exit(main())
