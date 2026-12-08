"""Micky: check every source in sources.csv is reachable and returns fresh items.

For each row: fetch the feed (YouTube handles resolve to their channel RSS, gnews rows
become Google News search feeds, html rows are fetched as pages). If an RSS URL fails,
try feed autodiscovery on the site's homepage. Writes source_check.csv next to this file.
"""
import csv, re, ssl, sys, urllib.parse, urllib.request, urllib.error
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MickyReader/0.1"
_CTX = None


def ctx():
    # Root-store-only context (Windows: an expired cross-cert in the CurrentUser store can break verification).
    global _CTX
    if _CTX is None:
        if hasattr(ssl, "enum_certificates"):
            _CTX = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            _CTX.check_hostname = True
            _CTX.verify_mode = ssl.CERT_REQUIRED
            for der, enc, _ in ssl.enum_certificates("ROOT"):
                if enc == "x509_asn":
                    try:
                        _CTX.load_verify_locations(cadata=der)
                    except ssl.SSLError:
                        pass
        else:
            _CTX = ssl.create_default_context()
    return _CTX


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/atom+xml, text/xml, text/html, */*"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx()) as r:
        return r.status, r.read().decode("utf-8", "replace")


def parse_feed(body):
    """Return (item_count, newest_datetime_or_None, sample_title)."""
    root = ET.fromstring(body.encode("utf-8"))
    items = [e for e in root.iter() if e.tag.split("}")[-1] in ("item", "entry")]
    newest, sample = None, ""
    for it in items:
        for ch in it:
            tag = ch.tag.split("}")[-1]
            if tag == "title" and not sample:
                sample = (ch.text or "").strip()[:80]
            if tag in ("pubDate", "published", "updated", "date") and ch.text:
                try:
                    d = parsedate_to_datetime(ch.text.strip())
                except (TypeError, ValueError):
                    try:
                        d = datetime.fromisoformat(ch.text.strip().replace("Z", "+00:00"))
                    except ValueError:
                        continue
                if d.tzinfo is None:
                    d = d.replace(tzinfo=timezone.utc)
                if newest is None or d > newest:
                    newest = d
    return len(items), newest, sample


def resolve_youtube(handle_url):
    _, page = get(handle_url)
    m = re.search(r'"(?:channelId|externalId)":"(UC[\w-]{22})"', page) or re.search(r'channel/(UC[\w-]{22})', page)
    if not m:
        raise ValueError("channel id not found")
    return f"https://www.youtube.com/feeds/videos.xml?channel_id={m.group(1)}"


def autodiscover(url):
    p = urllib.parse.urlparse(url)
    home = f"{p.scheme}://{p.netloc}/"
    _, page = get(home)
    for tag in re.findall(r"<link[^>]+>", page, re.I):
        if re.search(r'type="application/(rss|atom)\+xml"', tag, re.I):
            m = re.search(r'href="([^"]+)"', tag)
            if m:
                return urllib.parse.urljoin(home, m.group(1))
    return None


def check(row):
    kind, url = row["kind"], row["url"]
    out = dict(name=row["name"], topic=row["topic"], kind=kind, feed_url="", status="", items=0, newest="", age_days="", sample="")
    try:
        if kind == "youtube":
            feed = resolve_youtube(url)
        elif kind == "gnews":
            feed = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": url, "hl": "en-US", "gl": "US", "ceid": "US:en"})
        else:
            feed = url
        if kind == "html":
            status, body = get(feed)
            links = set(re.findall(r'href="(/news/[a-z0-9-]+)"', body))
            out.update(feed_url=feed, status="ok" if links else "no-links", items=len(links))
            return out
        try:
            _, body = get(feed)
            n, newest, sample = parse_feed(body)
        except (urllib.error.URLError, ET.ParseError, TimeoutError, ValueError) as e:
            alt = autodiscover(feed) if kind == "rss" else None
            if not alt or alt == feed:
                raise
            _, body = get(alt)
            n, newest, sample = parse_feed(body)
            feed = alt
            out["status"] = "ok (autodiscovered)"
        out.update(feed_url=feed, items=n, sample=sample)
        if newest:
            age = (datetime.now(timezone.utc) - newest).total_seconds() / 86400
            out.update(newest=newest.strftime("%Y-%m-%d"), age_days=round(age, 1))
        if not out["status"]:
            out["status"] = "ok" if n else "empty"
        if n and newest and age > 30:
            out["status"] = "stale"
    except urllib.error.HTTPError as e:
        out["status"] = f"http {e.code}"
    except Exception as e:  # noqa: BLE001 - report anything as a failure row
        out["status"] = f"error: {type(e).__name__}: {str(e)[:60]}"
    return out


def main():
    rows = list(csv.DictReader(open(HERE / "sources.csv", encoding="utf-8-sig")))
    with ThreadPoolExecutor(12) as ex:
        results = list(ex.map(check, rows))
    with open(HERE / "source_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)
    bad = [r for r in results if not r["status"].startswith("ok")]
    print(f"{len(results) - len(bad)}/{len(results)} ok")
    for r in results:
        if r["status"] != "ok":
            print(f"  [{r['status']}] {r['name']} -> {r['feed_url'] or ''}")


if __name__ == "__main__":
    sys.exit(main())
