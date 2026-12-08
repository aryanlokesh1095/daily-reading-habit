"""Paywall audit: test every source's paywall label against its real, recent articles.

For each source (YouTube skipped) it opens up to 3 recent articles the way a reader would, with no login,
and looks for:
  - the publisher's own paywall flag (schema.org "isAccessibleForFree": false),
  - paywall/subscriber markers in the page ("subscribe to continue", "for paid subscribers", piano/tp-modal...),
  - how much article text is actually served (a cut-off article = hard paywall).
Each article gets: free / soft (flagged, but full text is served; usually metered) / hard (text cut off) /
blocked (site refused the check; unknown). The source's verdict is the most common result, compared with
its label in sources.csv. Read-only: it changes nothing. Output: data/paywall-audit.csv.

Run:  py audit_paywalls.py            (all sources)
      py audit_paywalls.py "Axios"    (names containing a word)
"""
import csv, html, json, re, sys, time, urllib.error, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import fetch_items as F  # noqa: E402
import verify_links as V  # noqa: E402
from check_sources import ctx  # noqa: E402

MARKERS = re.compile(r"(subscribe to (continue|keep|read)|subscribers? only|for paid subscribers|this (post|article|story) is for (paid )?subscribers|"
                     r"already a subscriber|become a (paid )?subscriber to (read|continue)|you('ve| have) reached your (free )?(article )?limit|"
                     r"free articles? (left|remaining)|unlock this (article|story)|start your (free )?trial to (read|continue)|"
                     r"class=[\"'][^\"']*(paywall|piano|tp-modal|regwall|meter-)|keep reading for (just|only)|paid subscribers only)", re.I)
FREE_FLAG = re.compile(r'"isAccessibleForFree"\s*:\s*"?(false|true)"?', re.I)


def article_words(body):
    m = re.search(r"(?is)<article\b.*?</article>", body)
    zone = m.group(0) if m else body
    zone = re.sub(r"(?is)<(script|style|nav|footer|aside|figure)\b.*?</\1>", " ", zone)
    paras = [html.unescape(re.sub(r"<[^>]+>", " ", p)) for p in re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", zone)]
    return sum(len(p.split()) for p in paras if len(p.split()) >= 8)


def classify(url):
    """Open one article like a logged-out reader. Returns (result, detail)."""
    try:
        if "news.google.com" in url:
            url = V.resolve_gnews(url)
        for ua in (V.DESKTOP_UA, V.UA):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "text/html", "Accept-Language": "en-US,en;q=0.9"})
                with urllib.request.urlopen(req, timeout=25, context=ctx()) as r:
                    body = r.read(1_500_000).decode("utf-8", "replace")
                break
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 405, 429) and ua == V.DESKTOP_UA:
                    continue
                return "blocked", f"site answered {e.code}"
        words = article_words(body)
        flags = [f.lower() for f in FREE_FLAG.findall(body)]
        flagged = "false" in flags
        marker = MARKERS.search(body)
        detail = f"{words} words" + (" · flag:not free" if flagged else "") + (f" · marker:{marker.group(0)[:40]}" if marker else "")
        if words < 200 and (flagged or marker):
            return "hard", detail
        if flagged or (marker and words < 450):
            return "soft", detail
        if words < 120:
            return "blocked", detail + " · too little text to judge"
        return "free", detail
    except Exception as e:  # noqa: BLE001
        return "blocked", f"{type(e).__name__}: {str(e)[:60]}"


def audit(row, n=3):
    try:
        found = F.fetch_source(row, {})
    except Exception as e:  # noqa: BLE001
        return row, [], f"feed failed: {type(e).__name__}"
    links = []
    for f in found:
        if f["link"] not in links and not F.blocked_link(f["link"]):
            links.append(f["link"])
    res = []
    for link in links[:n]:
        res.append((link,) + classify(link))
        if row["kind"] == "gnews":
            time.sleep(3)  # be gentle with Google News
    return row, res, ""


def verdict(results):
    c = Counter(r for _, r, _ in results if r != "blocked")
    if not c:
        return "unknown"
    if c["hard"] and c["hard"] >= c["free"]:
        return "hard"
    if c["soft"] + c["hard"] > c["free"]:
        return "soft"
    if c["soft"] + c["hard"]:
        return "mixed"
    return "free"


MATCH = {"no": {"free"}, "metered": {"soft", "mixed"}, "partial": {"mixed", "soft", "free"}, "yes": {"hard"}}


def main():
    want = sys.argv[1].lower() if len(sys.argv) > 1 else ""
    rows = [r for r in csv.DictReader(open(HERE / "sources.csv", encoding="utf-8-sig"))
            if r["kind"] != "youtube" and want in r["name"].lower()]
    plain = [r for r in rows if r["kind"] != "gnews"]
    gnews = [r for r in rows if r["kind"] == "gnews"]
    with ThreadPoolExecutor(10) as ex:
        out = list(ex.map(audit, plain))
    for r in gnews:  # one at a time: Google News rate-limits bursts
        out.append(audit(r, n=2))
        time.sleep(4)
    report = []
    for row, res, err in out:
        v = verdict(res) if not err else "unknown"
        ok = v == "unknown" or v in MATCH.get(row["paywall"], set())
        report.append({"name": row["name"], "kind": row["kind"], "label": row["paywall"], "verdict": v,
                       "agrees": "yes" if ok else "NO", "tested": len(res),
                       "results": " | ".join(f"{r}: {d}" for _, r, d in res) or err})
    report.sort(key=lambda x: (x["agrees"] != "NO", x["verdict"] == "unknown", x["name"]))
    path = HERE / "data" / "paywall-audit.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(report[0].keys()))
        w.writeheader(); w.writerows(report)
    c = Counter(r["agrees"] for r in report)
    print(f"{len(report)} sources tested · labels agree: {c['yes']} · disagree: {c['NO']} · written to {path}")
    for r in report:
        if r["agrees"] == "NO" or r["verdict"] == "unknown":
            print(f"  {r['agrees']:3} {r['name'][:40]:40} label={r['label']:8} test={r['verdict']:8} {r['results'][:150]}")


if __name__ == "__main__":
    main()
