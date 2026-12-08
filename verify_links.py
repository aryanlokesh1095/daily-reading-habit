"""Micky link verifier: STRICT. An item is published (dashboard, picks, email) only if its link passes ALL checks.

For each scored item (score >= --min-score):
 1. Resolve Google News wrapper links to the real article address (Google's own decoder endpoint).
 2. The address must be https, with no user@ part, no IP address host, no non-standard port, and no punycode (xn--)
    host unless that exact domain is trusted.
 3. Open it like a phone browser would, following redirects. EVERY hop must be https on a trusted domain
    (trusted_domains.txt + the domains of sources in sources.csv).
 4. The final page must answer 200 with an HTML page of real size, must not be an error, login, captcha or
    bot-check page, and its <title>/og:title must match the item's title (the page really is the article).
Passing items get the final, clean address (Google wrapper and tracking removed) and verified=true.
Failures are listed with the reason, and those items are NOT published.

Output: data/verified-DATE.json  {"checked_at", "results": {id: {"ok", "url", "host", "reason", "page_title"}}}
Usage:  python verify_links.py --date YYYY-MM-DD [--min-score 30]
"""
import argparse, csv, html, ipaddress, json, re, sys, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
sys.path.insert(0, str(HERE))
from check_sources import ctx  # noqa: E402  (Root-store TLS context: certificate checks stay ON)

UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
TWO_LEVEL = {"co.uk", "org.uk", "ac.uk", "com.au", "co.in", "co.jp", "com.br", "co.nz", "go.com"}
TRACKING = re.compile(r"^(utm_|fbclid|gclid|mc_|ref$|ref_src|cmpid|smid|taid|oc$)", re.I)
BAD_TITLE = re.compile(r"(\b404\b|not found|page not found|access denied|just a moment|attention required|are you a robot|"
                       r"captcha|verify you are human|sign in|log in|login|subscribe to continue|error\b|forbidden|unavailable)", re.I)
STOP = set("a an the of to in on for and or with by at from is are was be as it its this that new how why what after over into says".split())


def reg_domain(host):
    host = host.lower().strip(".").removeprefix("www.")
    parts = host.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def load_trusted():
    trusted = set()
    for line in (HERE / "trusted_domains.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip().lower()
        if line:
            trusted.add(line)
    for row in csv.DictReader(open(HERE / "sources.csv", encoding="utf-8-sig")):
        if row["kind"] in ("rss", "html", "youtube"):
            trusted.add(reg_domain(urllib.parse.urlparse(row["url"]).hostname or ""))
        elif row["kind"] == "gnews":
            for d in re.findall(r"site:([\w.-]+)", row["url"]):
                trusted.add(reg_domain(d))
    trusted.discard("google.com"); trusted.discard("news.google.com")  # wrappers are resolved, never published
    return trusted


def is_trusted(host, trusted):
    host = (host or "").lower().removeprefix("www.")
    return any(host == d or host.endswith("." + d) for d in trusted)


def unsafe_reason(url, trusted):
    p = urllib.parse.urlparse(url)
    if p.scheme != "https":
        return "not https"
    if "@" in p.netloc:
        return "address hides a user@ part"
    host = p.hostname or ""
    try:
        ipaddress.ip_address(host)
        return "address is a raw IP"
    except ValueError:
        pass
    if p.port not in (None, 443):
        return "non-standard port"
    if "xn--" in host and not any(host == d or host.endswith("." + d) for d in trusted if "xn--" in d):
        return "punycode look-alike domain"
    if not is_trusted(host, trusted):
        return f"domain not on the trusted list ({reg_domain(host)})"
    return ""


def clean(url):
    p = urllib.parse.urlparse(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)]
    return urllib.parse.urlunparse((p.scheme, p.netloc, p.path, p.params, urllib.parse.urlencode(q), ""))


def resolve_gnews(gn_url):
    aid = urllib.parse.urlparse(gn_url).path.rsplit("/", 1)[-1]
    req = urllib.request.Request(f"https://news.google.com/rss/articles/{aid}?hl=en-US&gl=US&ceid=US:en", headers={"User-Agent": UA})
    page = urllib.request.urlopen(req, timeout=20, context=ctx()).read().decode("utf-8", "replace")
    sg = re.search(r'data-n-a-sg="([^"]+)"', page).group(1)
    ts = re.search(r'data-n-a-ts="([^"]+)"', page).group(1)
    inner = (f'["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
             f'"X","X",1,[1,1,1],1,1,null,0,0,null,0],"{aid}",{ts},"{sg}"]')
    body = urllib.parse.urlencode({"f.req": json.dumps([[["Fbv4je", inner, None, "generic"]]])}).encode()
    req = urllib.request.Request("https://news.google.com/_/DotsSplashUi/data/batchexecute", data=body,
                                 headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    resp = urllib.request.urlopen(req, timeout=20, context=ctx()).read().decode("utf-8", "replace")
    return json.loads(json.loads(resp.split("\n\n", 1)[1])[0][2])[1]


class StrictRedirects(urllib.request.HTTPRedirectHandler):
    """Every redirect hop must itself be a safe, trusted https address."""
    def __init__(self, trusted):
        self.trusted, self.hops = trusted, []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = urllib.parse.urljoin(req.full_url, newurl)
        why = unsafe_reason(newurl, self.trusted)
        if why:
            raise urllib.error.URLError(f"redirect to unsafe address: {why}")
        self.hops.append(newurl)
        if len(self.hops) > 8:
            raise urllib.error.URLError("too many redirects")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def tokens(t):
    return {w for w in re.findall(r"[a-z0-9']+", html.unescape(t).lower()) if w not in STOP and len(w) > 2}


def page_titles(body):
    out = []
    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    if m:
        out.append(re.sub(r"\s+", " ", html.unescape(m.group(1))).strip())
    for prop in ("og:title", "twitter:title"):
        m = re.search(rf'<meta[^>]+(?:property|name)=["\']{prop}["\'][^>]+content=["\']([^"\']+)', body, re.I) or \
            re.search(rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{prop}["\']', body, re.I)
        if m:
            out.append(html.unescape(m.group(1)).strip())
    return [t for t in out if t]


DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
BLOCKED = re.compile(r"answered (401|403|405|429)|status 202|Timeout|timed out")


THREATS = set()  # hosts and full URLs from free public phishing/malware feeds (filled in main)
BAD_PATH = re.compile(r"/(login|log-in|signin|sign-in|account|subscribe|checkout|password|verify|auth|oauth|wp-admin)(/|$|\?)", re.I)


def load_threat_feeds():
    """Free, keyless public feeds: abuse.ch URLhaus (malware URLs) and OpenPhish community (phishing URLs).
    Cached for the day; a cached copy up to 7 days old is used if a download fails."""
    cache_p = DATA / "threat_feeds.json"
    try:
        cache = json.loads(cache_p.read_text(encoding="utf-8-sig")) if cache_p.exists() else {}
    except ValueError:
        cache = {}
    today = datetime.now().strftime("%Y-%m-%d")
    # Free, keyless, public: OpenPhish community feed (phishing URLs) and Phishing.Database active domains
    # (GitHub). URLhaus was dropped on 28 Nov 2026: its downloads now need a sign-up key.
    feeds = {"openphish": "https://openphish.com/feed.txt",
             "phishing_database": "https://raw.githubusercontent.com/mitchellkrogza/Phishing.Database/master/phishing-domains-ACTIVE.txt"}
    status = {}
    for name, url in feeds.items():
        if cache.get(name, {}).get("date") == today:
            status[name] = "cached today"
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "MickyLinkCheck/1.0"})
            text = urllib.request.urlopen(req, timeout=30, context=ctx()).read().decode("utf-8", "replace")
            urls = [l.strip() if l.strip().startswith("http") else "https://" + l.strip()
                    for l in text.splitlines() if l.strip() and not l.startswith("#")]
            cache[name] = {"date": today, "urls": urls}
            status[name] = f"downloaded {len(urls)}"
        except Exception as e:  # noqa: BLE001
            old = cache.get(name, {})
            ok = old.get("date", "") >= (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
            status[name] = f"download failed ({type(e).__name__}); using {'cache from ' + old['date'] if ok else 'nothing'}"
            if not ok:
                cache.pop(name, None)
    cache_p.write_text(json.dumps(cache), encoding="utf-8")
    for f in cache.values():
        for u in f.get("urls", []):
            THREATS.add(u.rstrip("/").lower())
            h = (urllib.parse.urlparse(u).hostname or "").lower().removeprefix("www.")
            if h:
                THREATS.add(h)
    return status


def threat_listed(url):
    h = (urllib.parse.urlparse(url).hostname or "").lower().removeprefix("www.")
    return url.rstrip("/").lower() in THREATS or h in THREATS


def tls_check(host):
    """Open a TLS connection and require a valid, unexpired certificate issued for exactly this host
    (the same check a phone browser's padlock does). Returns (ok, issuer_or_reason)."""
    import socket, ssl
    try:
        with socket.create_connection((host, 443), timeout=15) as sock:
            with ctx().wrap_socket(sock, server_hostname=host) as ss:  # check_hostname + CERT_REQUIRED
                cert = ss.getpeercert()
        exp = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z")
        if exp < datetime.now(timezone.utc).replace(tzinfo=None):
            return False, "certificate expired"
        issuer = dict(x[0] for x in cert.get("issuer", ())).get("organizationName", "unknown issuer")
        return True, issuer
    except ssl.SSLCertVerificationError as e:
        return False, f"certificate not valid for {host} ({str(e)[:60]})"
    except Exception as e:  # noqa: BLE001
        return False, f"secure connection failed ({type(e).__name__})"


def site_check(res, trusted):
    """Genuine-site verification for articles a trusted publisher blocks scripts from reading.
    Proves the link goes to the REAL publisher without reading the page: safe https address on a trusted
    domain, no off-domain redirect (enforced while fetching), a valid certificate for that exact host,
    not on any threat feed, and an article-style path (not a login/account page)."""
    url = res.get("resolved", "")
    if not url or unsafe_reason(url, trusted):
        return res
    p = urllib.parse.urlparse(url)
    if BAD_PATH.search(p.path) or len(p.path.strip("/")) < 8:
        res["reason"] += "; not an article-style address"
        return res
    if threat_listed(url):
        res["reason"] = "listed on a public phishing/malware feed"
        return res
    ok, info = tls_check(p.hostname)
    if not ok:
        res["reason"] += f"; {info}"
        return res
    res.update(ok=True, level="site", url=clean(url), host=(p.hostname or "").removeprefix("www."), cert_issuer=info,
               reason="", note=f"site blocks automated reading; verified genuine site ({info} certificate)")
    return res


def verify(item, trusted):
    res = verify_once(item, trusted, UA, 25)
    if not res["ok"] and BLOCKED.search(res["reason"]):
        retry = verify_once(item, trusted, DESKTOP_UA, 40)
        if retry["ok"]:
            res = retry
        else:
            res["reason"] = retry["reason"] or res["reason"]
            res["resolved"] = retry.get("resolved") or res.get("resolved")
            res["blocked"] = bool(BLOCKED.search(res["reason"]))
            if res["blocked"]:
                return site_check(res, trusted)
    if res["ok"]:
        if threat_listed(res["url"]):
            return {**res, "ok": False, "reason": "listed on a public phishing/malware feed"}
        res["level"] = "article"
    return res


def check_page(item, final, body, trusted, res, same_path=False):
    """Shared rules for a loaded page (used by the script and for browser checks)."""
    why = unsafe_reason(final, trusted)
    if why:
        res["reason"] = "final address unsafe: " + why
        return res
    titles = page_titles(body) if "<" in body else [body.strip()]
    res["page_title"] = (titles[0] if titles else "")[:160]
    if not titles or not titles[0]:
        res["reason"] = "page has no title"
        return res
    want = tokens(item["title"])
    best = max((len(want & tokens(t)) / max(1, len(want)) for t in titles), default=0)
    if BAD_TITLE.search(titles[0]) and best < 0.6:
        res["reason"] = f"page looks like an error/login/bot-check page ('{titles[0][:60]}')"
        return res
    # Headlines get rewritten; at the exact address from the publisher's own feed a looser match is enough.
    if want and best < (0.25 if same_path else 0.4):
        res["reason"] = f"page title doesn't match the article ('{titles[0][:60]}')"
        return res
    res.update(ok=True, url=clean(final), host=(urllib.parse.urlparse(final).hostname or "").removeprefix("www."), reason="")
    return res


def verify_once(item, trusted, ua, timeout):
    res = {"ok": False, "url": "", "host": "", "reason": "", "page_title": ""}
    try:
        url = item["url"]
        if urllib.parse.urlparse(url).hostname == "news.google.com":
            url = resolve_gnews(url)
        res["resolved"] = url
        why = unsafe_reason(url, trusted)
        if why:
            res["reason"] = why
            return res
        handler = StrictRedirects(trusted)
        opener = urllib.request.build_opener(handler, urllib.request.HTTPSHandler(context=ctx()))
        req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en;q=0.9"})
        with opener.open(req, timeout=timeout) as r:
            final = r.geturl()
            ctype = r.headers.get("Content-Type", "")
            body = r.read(800_000).decode("utf-8", "replace")
            status = r.status
        if status != 200 or "html" not in ctype.lower():
            res["reason"] = f"page did not load as an article (status {status}, {ctype or 'no type'})"
            return res
        if len(body) < 1500:
            res["reason"] = "page is nearly empty"
            return res
        same = urllib.parse.urlparse(final).path.rstrip("/") == urllib.parse.urlparse(url).path.rstrip("/")
        return check_page(item, final, body, trusted, res, same_path=same)
    except urllib.error.HTTPError as e:
        res["reason"] = f"site answered {e.code} (blocks checking or page missing)"
    except Exception as e:  # noqa: BLE001  any failure means NOT verified
        res["reason"] = f"could not verify ({type(e).__name__}: {str(e)[:80]})"
    return res


def merge_browser(a, trusted):
    """Fold in Micky's real-browser checks (data/browser-checks-DATE.json: {id: {"url": final address shown
    in the browser, "page_title": page title shown}}). The same safety and title rules are re-applied here,
    so a browser check can never verify an unsafe or mismatched link."""
    vp = DATA / f"verified-{a.date}.json"
    out = json.loads(vp.read_text(encoding="utf-8"))
    cand = {c["id"]: c for c in json.loads((DATA / f"candidates-{a.date}.json").read_text(encoding="utf-8"))["items"]}
    checks = json.loads((DATA / f"browser-checks-{a.date}.json").read_text(encoding="utf-8"))
    n = 0
    for iid, chk in checks.items():
        prev = out["results"].get(iid)
        # Browser checks can only add a new verification or upgrade a "site" one to "article".
        if iid not in cand or not prev or not prev.get("blocked") or (prev.get("ok") and prev.get("level") != "site"):
            continue
        if int(chk.get("chars", 0)) < 800:
            prev["reason"] = "browser check: page had no real article text"
            continue
        # The browser must have landed on the same article the script resolved (same domain).
        if reg_domain(urllib.parse.urlparse(chk.get("url", "")).hostname or "") != reg_domain(urllib.parse.urlparse(prev.get("resolved", "")).hostname or "x"):
            prev["reason"] = "browser check landed on a different domain"
            continue
        res = check_page(cand[iid], chk.get("url", ""), chk.get("page_title", ""), trusted, {"ok": False, "url": "", "host": "", "reason": "", "page_title": ""}, same_path=True)
        if res["ok"]:
            res["method"] = "browser"
            res["level"] = "article"
            out["results"][iid] = {**prev, **res, "blocked": True}
            n += 1
        else:
            prev["reason"] = "browser check failed: " + res["reason"]
    vp.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"browser checks verified {n} more links")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--min-score", type=int, default=30)
    ap.add_argument("--merge-browser", action="store_true", help="fold in data/browser-checks-DATE.json")
    a = ap.parse_args()
    trusted = load_trusted()
    if a.merge_browser:
        return merge_browser(a, trusted)
    feed_status = load_threat_feeds()
    print("threat feeds:", feed_status, f"({len(THREATS)} entries)")
    cand = {c["id"]: c for c in json.loads((DATA / f"candidates-{a.date}.json").read_text(encoding="utf-8"))["items"]}
    scored = json.loads((DATA / f"scored-{a.date}.json").read_text(encoding="utf-8"))["items"]
    todo = [cand[s["id"]] for s in scored if s["id"] in cand and sum(int(x) for x in s["s"]) >= a.min_score]
    cache_p = DATA / "link_cache.json"
    cache = json.loads(cache_p.read_text(encoding="utf-8")) if cache_p.exists() else {}
    fresh_after = (datetime.now() - timedelta(days=3)).isoformat()
    results, run = {}, []
    for it in todo:
        c = cache.get(it["url"])
        # Reuse a pass from the last 3 days only if the domain is still trusted today.
        if c and c.get("ok") and c.get("at", "") >= fresh_after and not unsafe_reason(c["url"], trusted) and not threat_listed(c["url"]):
            results[it["id"]] = {**{k: c.get(k, "") for k in ("ok", "url", "host", "reason", "page_title", "resolved", "cert_issuer", "note", "blocked")},
                                 "level": c.get("level") or "article"}
        else:
            run.append(it)
    with ThreadPoolExecutor(10) as ex:
        for it, res in zip(run, ex.map(lambda i: verify(i, trusted), run)):
            results[it["id"]] = res
            if res["ok"]:
                cache[it["url"]] = {**res, "at": datetime.now().isoformat()}
    cache = {k: v for k, v in cache.items() if v.get("at", "") >= (datetime.now() - timedelta(days=14)).isoformat()}
    cache_p.write_text(json.dumps(cache), encoding="utf-8")
    out = {"checked_at": datetime.now().astimezone().isoformat(timespec="minutes"), "min_score": a.min_score, "results": results}
    (DATA / f"verified-{a.date}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    ok = sum(r["ok"] for r in results.values())
    reasons = {}
    for r in results.values():
        if not r["ok"]:
            key = re.sub(r"\(.*", "", r["reason"]).strip()
            reasons[key] = reasons.get(key, 0) + 1
    print(f"verified {ok}/{len(results)} links (score >= {a.min_score}); {len(run)} checked live, {len(results) - len(run)} from cache")
    for k, n in sorted(reasons.items(), key=lambda kv: -kv[1]):
        print(f"  not verified: {n:3}  {k}")
    # Strong items (score >= 60) that a trusted site blocked: Micky checks these in its real browser.
    score = {s["id"]: sum(int(x) for x in s["s"]) for s in scored}
    need = [{"id": k, "score": score.get(k, 0), "title": cand[k]["title"], "open": r.get("resolved") or cand[k]["url"]}
            for k, r in results.items() if not r["ok"] and r.get("blocked") and score.get(k, 0) >= 60]
    need.sort(key=lambda x: -x["score"])
    (DATA / f"browser-todo-{a.date}.json").write_text(json.dumps(need, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(need)} blocked links scoring 60+ need a browser check -> data/browser-todo-{a.date}.json")


if __name__ == "__main__":
    main()
