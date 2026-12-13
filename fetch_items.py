"""Micky stage 1-2: collect new items from every source, dedupe, apply keyword rules.

Writes data/candidates-YYYY-MM-DD.json (the items Claude will score) and updates data/seen.json.
Usage: python fetch_items.py [--hours 30] [--max-hours 72] [--date YYYY-MM-DD]
After a missed day it looks back to the last run (+6 h), up to --max-hours. data/last_fetch.json records each run.
"""
import argparse, csv, hashlib, html, json, re, sys, tomllib, urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from check_sources import get, resolve_youtube  # noqa: E402  (shared fetch + TLS fix)

DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
TRACKING = re.compile(r"^(utm_|fbclid|gclid|mc_|ref$|ref_src|cmpid|smid|partner|taid)", re.I)
STOP = set("a an the of to in on for and or with by at from is are was be as it its this that new how why what after over into says".split())


def canon(url):
    p = urllib.parse.urlparse(url.strip())
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query) if not TRACKING.match(k)]
    path = re.sub(r"/amp/?$", "/", p.path)
    return urllib.parse.urlunparse((p.scheme, p.netloc.lower().removeprefix("www."), path, "", urllib.parse.urlencode(q), ""))


def item_id(url):
    return hashlib.sha1(canon(url).encode()).hexdigest()[:12]


def clean(text, n=500):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()[:n]


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_items(body):
    root = ET.fromstring(body.encode("utf-8"))
    for it in root.iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        f = {"title": "", "link": "", "summary": "", "date": None, "author": "", "source_name": ""}
        for ch in it:
            tag = ch.tag.split("}")[-1]
            if tag == "title":
                f["title"] = clean(ch.text, 300)
            elif tag == "link":
                href = ch.get("href")
                if href and ch.get("rel", "alternate") == "alternate":
                    f["link"] = href
                elif ch.text and not f["link"]:
                    f["link"] = ch.text.strip()
            elif tag in ("description", "summary", "content", "encoded") and not f["summary"]:
                f["summary"] = clean(ch.text)
            elif tag == "group":  # YouTube media:group holds the description
                for g in ch:
                    if g.tag.split("}")[-1] == "description" and not f["summary"]:
                        f["summary"] = clean(g.text)
            elif tag in ("pubDate", "published", "date") or (tag == "updated" and not f["date"]):
                f["date"] = parse_date(ch.text) or f["date"]
            elif tag in ("creator", "author"):
                f["author"] = clean(ch.text or "".join(x.text or "" for x in ch), 80)
            elif tag == "source":
                f["source_name"] = clean(ch.text, 80)
        if f["title"] and f["link"]:
            yield f


def widen_when(query, days):
    """Catch-up (4 Dec 2026): after a missed day, widen a Google News query's when:Nd window. Never narrows it."""
    return re.sub(r"when:(\d+)d", lambda m: f"when:{max(int(m.group(1)), days)}d", query)


def last_run_time():
    """When the collector last finished: data/last_fetch.json, else the newest candidates file. None if neither."""
    try:
        return datetime.fromisoformat(json.loads((DATA / "last_fetch.json").read_text())["finished_at"])
    except Exception:  # noqa: BLE001
        pass
    files = sorted(DATA.glob("candidates-*.json"), key=lambda f: f.stat().st_mtime)
    return datetime.fromtimestamp(files[-1].stat().st_mtime, timezone.utc) if files else None


def fetch_source(row, yt_cache, days=1):
    kind, url = row["kind"], row["url"]
    if kind == "youtube":
        feed = yt_cache.get(url) or resolve_youtube(url)
        yt_cache[url] = feed
    elif kind == "gnews":
        url = widen_when(url, days)
        feed = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": url, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    elif kind == "html":
        _, page = get(url)
        base = f"{urllib.parse.urlparse(url).scheme}://{urllib.parse.urlparse(url).netloc}"
        seen, out = set(), []
        for href, inner in re.findall(r'<a[^>]+href="(/news/[a-z0-9-]+)"[^>]*>(.*?)</a>', page, re.S):
            if href in seen:
                continue
            seen.add(href)
            title = clean(re.sub(r"<(time|span)[^>]*>.*?</\1>", " ", inner, flags=re.S), 200)
            out.append({"title": title or href.split("/")[-1].replace("-", " "), "link": base + href, "summary": "", "date": None, "author": "", "source_name": ""})
        return out[:15]
    else:
        feed = url
    _, body = get(feed)
    return list(parse_items(body))


# Hard-paywalled outlets, dropped at collection (free-only rule). Only you add or remove entries.
BLOCKED_OUTLETS = {"reuters", "reuters.com", "the new york times", "new york times", "nytimes", "nytimes.com", "nyt",
                   "the washington post", "washington post", "washingtonpost.com",
                   "the economist", "economist", "economist.com",
                   "the chronicle of philanthropy", "chronicle of philanthropy", "philanthropy.com",
                   "the atlantic", "theatlantic.com", "stat", "stat news", "statnews.com"}
BLOCKED_DOMAINS = ("reuters.com", "nytimes.com", "washingtonpost.com", "economist.com", "philanthropy.com", "theatlantic.com", "statnews.com")


def blocked_link(link):
    # Exact domain or a subdomain of it: philanthropy.com is blocked, insidephilanthropy.com is not.
    host = (urllib.parse.urlsplit(link).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in BLOCKED_DOMAINS)


def tokens(title):
    return {w for w in re.findall(r"[a-z0-9']+", title.lower()) if w not in STOP and len(w) > 2}


def load_rules():
    p = HERE / "rules.toml"
    r = tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    comp = lambda pats: [re.compile(x, re.I) for x in pats or []]  # noqa: E731
    g = comp(r.get("global", {}).get("exclude"))
    per = {name: (comp(v.get("include")), comp(v.get("exclude"))) for name, v in r.get("source", {}).items()}
    return g, per


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=30, help="minimum look-back")
    ap.add_argument("--max-hours", type=float, default=72, help="longest catch-up after missed days")
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    a = ap.parse_args()

    rows = list(csv.DictReader(open(HERE / "sources.csv", encoding="utf-8-sig")))
    # New topics to try (6 Dec 2026): searches for the topics the user picked, on free trusted publishers only.
    from explore import rows as explore_rows
    xrows = explore_rows()
    rows += xrows
    if xrows:
        print(f"explore: {len(xrows)} searches for topics you're trying")
    yt_path = DATA / "youtube_ids.json"
    yt_cache = json.loads(yt_path.read_text()) if yt_path.exists() else {}
    seen_path = DATA / "seen.json"
    seen = json.loads(seen_path.read_text()) if seen_path.exists() else {}
    # ALREADY READ: never suggest again a piece the reader finished, archived, read in part or marked Not for me,
    # even when it comes back under another address (read_before.py).
    import read_before
    known = read_before.load(canon)
    g_ex, per = load_rules()
    # CATCH-UP (the user's request, 4 Dec 2026): if the last run was more than a day ago (the app wasn't open,
    # or the PC slept), look back to it plus a 6-hour buffer, up to --max-hours (3 days). --hours is the floor,
    # so a normal daily run is unchanged. After a gap, each feed may give more items and Google News
    # searches are widened to match; the busiest sites still only list their newest stories.
    now_utc = datetime.now(timezone.utc)
    last = last_run_time()
    since = (now_utc - last).total_seconds() / 3600 if last else 0
    hours = max(a.hours, min(a.max_hours, since + 6))
    scale = hours / 30 if hours > 30 else 1
    days = max(1, -(-int(hours) // 24))
    cutoff = now_utc - timedelta(hours=hours)
    print(f"look-back: {hours:.0f} h (last run {f'{since:.0f} h ago' if last else 'unknown'}; floor {a.hours:.0f} h, max {a.max_hours:.0f} h)")

    def safe(row):
        try:
            return row, fetch_source(row, yt_cache, days), ""
        except Exception as e:  # noqa: BLE001
            return row, [], f"{type(e).__name__}: {str(e)[:80]}"

    with ThreadPoolExecutor(12) as ex:
        results = list(ex.map(safe, rows))
    yt_path.write_text(json.dumps(yt_cache, indent=1))

    stats = {"sources": len(rows), "lookback_hours": round(hours), "source_errors": [], "raw": 0, "old_or_seen": 0, "rule_dropped": 0, "dupes_merged": 0, "already_read": 0}
    items, by_id = [], {}
    for row, found, err in results:
        if err:
            stats["source_errors"].append(f"{row['name']}: {err}")
        # Cap each feed: newest first. Google News searches return up to 100 results, so they get a tighter cap.
        found.sort(key=lambda f: f["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        cap = min(40, round(15 * scale)) if row["kind"] == "gnews" else min(50, round(20 * scale))
        found = [f for f in found if f["date"] is None or f["date"] >= cutoff][:cap]
        for f in found:
            stats["raw"] += 1
            title = f["title"]
            if row["kind"] == "gnews":  # Google News titles end in " - Outlet"
                outlet = f["source_name"] or (title.rsplit(" - ", 1)[1] if " - " in title else "")
                title = title.rsplit(" - ", 1)[0] if " - " in title else title
            else:
                outlet = row["name"]
            # Outlets the user removed (paywalled), even when an open Google News sweep surfaces them.
            if outlet.strip().lower() in BLOCKED_OUTLETS or blocked_link(f["link"]):
                stats["rule_dropped"] += 1
                continue
            # Directory pages, author pages and nav links have 1-3 word titles: not articles.
            if len(title.split()) < 4 and row["format"] not in ("video", "podcast"):
                stats["rule_dropped"] += 1
                continue
            iid = item_id(f["link"])
            fresh = f["date"] is None or f["date"] >= cutoff
            if not fresh or iid in seen or iid in by_id:
                stats["old_or_seen"] += 1
                continue
            if read_before.seen_before(known, iid, f["link"], title, canon):
                stats["already_read"] += 1
                continue
            text = f"{title} {f['summary']}"
            inc, exc = per.get(row["name"], ([], []))
            if any(p.search(text) for p in g_ex + exc) or (inc and not any(p.search(text) for p in inc)):
                stats["rule_dropped"] += 1
                continue
            it = dict(id=iid, title=title, url=f["link"], source=outlet, feed=row["name"], topic=row["topic"],
                      format=row["format"], paywall=row["paywall"], author=f["author"],
                      published=f["date"].isoformat() if f["date"] else "", summary=f["summary"], also_in=[])
            by_id[iid] = it
            items.append(it)

    # Cluster near-duplicate stories (same event, different outlets): keep the first, list the rest in also_in.
    kept = []
    for it in sorted(items, key=lambda x: x["paywall"] != "no"):  # free versions first
        tk = tokens(it["title"])
        twin = next((k for k in kept if tk and len(tk & k["_tk"]) / len(tk | k["_tk"]) >= 0.5), None)
        if twin:
            twin["also_in"].append({"source": it["source"], "url": it["url"], "title": it["title"]})
            stats["dupes_merged"] += 1
        else:
            it["_tk"] = tk
            kept.append(it)
    for k in kept:
        k.pop("_tk", None)

    stats["candidates"] = len(kept)
    stats["by_topic"] = {}
    for k in kept:
        stats["by_topic"][k["topic"]] = stats["by_topic"].get(k["topic"], 0) + 1
    out = DATA / f"candidates-{a.date}.json"
    out.write_text(json.dumps({"date": a.date, "stats": stats, "items": kept}, indent=1, ensure_ascii=False), encoding="utf-8")

    # Mark everything we saw as seen (so tomorrow only brings new items); prune entries older than 30 days.
    now = datetime.now().strftime("%Y-%m-%d")
    for it in items:
        seen[it["id"]] = now
    old = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    seen = {k: v for k, v in seen.items() if v >= old}
    seen_path.write_text(json.dumps(seen))
    (DATA / "last_fetch.json").write_text(json.dumps({"finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                      "date": a.date, "lookback_hours": round(hours)}))

    print(json.dumps({k: v for k, v in stats.items() if k != "source_errors"}, indent=1))
    if stats["source_errors"]:
        print("source errors:", *stats["source_errors"], sep="\n  ")
    print("wrote", out)


if __name__ == "__main__":
    main()
