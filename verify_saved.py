"""Verify links the user saved on the board ("Save a link"). STRICT LINK RULE: a saved link only becomes
clickable after this check passes. Until then the board shows it locked ("Micky checks it at 7:00").

Saved links are reading docs with origin == "user" (the user's collection; Micky never edits them).
Results go to the meta/saved_checks doc, which the board merges in.

Checks for each saved link (the user chose the link, so the trusted-domain list is NOT required, but
everything else is, and nothing is assumed):
 1. https only (an http link is tried once as https), no user@ part, no raw IP, no odd port, no punycode
    look-alike, not on a public phishing/malware feed.
 2. Short links (t.co, lnkd.in, bit.ly, ...) are followed; EVERY redirect hop must pass rule 1.
 3. The final site must present a valid, unexpired certificate for its exact host.
 4. Level "article": the page loads (200, real HTML, a title that isn't an error/login/bot-check page).
 5. Level "post": X, YouTube, Reddit and TikTok posts that hide behind a login are confirmed through the
    platform's own free public embed endpoint (oEmbed, no key) - it only answers for posts that exist.
 6. Level "site": a login-walled post on a known platform (LinkedIn, Instagram, Threads, Facebook, ...) or
    a page on a trusted publisher that blocks scripts: safe address, valid certificate, post/article-style
    path (not a login page), not threat-listed. The post text itself was not read.
 Anything else stays unverified, with the reason shown on the board. Blocked links go to a browser to-do.

Input:  data/db/reading/*.json (synced with db_query + save_db.py)
Output: data/saved-checks.json  -> db_write set meta/saved_checks
        data/browser-todo-saved.json (blocked links Micky can open in the built-in browser)
Usage:  python verify_saved.py            check new links (and retry failures, up to 3 runs)
        python verify_saved.py --merge-browser   fold in data/browser-checks-saved.json
"""
import argparse, html, ipaddress, json, re, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
sys.path.insert(0, str(HERE))
from check_sources import ctx  # noqa: E402
import verify_links as V  # noqa: E402  (threat feeds, TLS check, titles, cleaning)

MAX_TRIES = 3
# Platforms the user saves from. Used only to pick the right check, never to skip one.
PLATFORM_PATHS = {
    "x.com": r"^/[A-Za-z0-9_]{1,15}/status/\d+", "twitter.com": r"^/[A-Za-z0-9_]{1,15}/status/\d+",
    "linkedin.com": r"^/(posts|feed/update|pulse|events)/", "reddit.com": r"^/(r/[\w]+/(comments|s)/|comments/|user/[\w-]+/comments/)",
    "youtube.com": r"^/(watch|shorts/|live/|playlist)", "youtu.be": r"^/[\w-]{6,}",
    "instagram.com": r"^/(p|reel|reels|tv)/", "threads.net": r"^/@[\w.]+/post/", "threads.com": r"^/@[\w.]+/post/",
    "facebook.com": r"^/(share/|watch|reel/|[\w.]+/(posts|videos)/|story\.php|permalink\.php)", "tiktok.com": r"^/@[\w.]+/video/\d+",
    "substack.com": r"^/.{6,}", "medium.com": r"^/.{6,}",
}
OEMBED = {
    "x.com": "https://publish.twitter.com/oembed?omit_script=1&url=", "twitter.com": "https://publish.twitter.com/oembed?omit_script=1&url=",
    "youtube.com": "https://www.youtube.com/oembed?format=json&url=", "youtu.be": "https://www.youtube.com/oembed?format=json&url=",
    "reddit.com": "https://www.reddit.com/oembed?url=", "tiktok.com": "https://www.tiktok.com/oembed?url=",
}
FORMAT = {"youtube.com": "video", "youtu.be": "video", "tiktok.com": "video", "x.com": "post", "twitter.com": "post", "linkedin.com": "post",
          "reddit.com": "post", "instagram.com": "post", "threads.net": "post", "threads.com": "post", "facebook.com": "post"}


GENERIC = set("youtube reddit instagram linkedin facebook tiktok threads twitter x top content on log in sign up login the front page of "
              "internet dive into anything watch explore home feed".split())
BLOCKED = re.compile(r"answered (401|403|405|429)|Timeout|timed out")


def specific(title):
    """A real post or article title, not a platform's generic page title ('YouTube', 'Top Content on LinkedIn')."""
    return len([w for w in re.findall(r"[a-z0-9']+", title.lower()) if w not in GENERIC]) >= 2


def platform(host):
    host = (host or "").lower().removeprefix("www.").removeprefix("m.").removeprefix("mobile.").removeprefix("old.")
    return next((p for p in PLATFORM_PATHS if host == p or host.endswith("." + p)), "")


def unsafe(url):
    p = urllib.parse.urlparse(url)
    if p.scheme != "https":
        return "not https"
    if "@" in p.netloc:
        return "address hides a user@ part"
    host = p.hostname or ""
    if not host or "." not in host:
        return "not a real web address"
    try:
        ipaddress.ip_address(host)
        return "address is a raw IP"
    except ValueError:
        pass
    if p.port not in (None, 443):
        return "non-standard port"
    if "xn--" in host:
        return "punycode look-alike domain"
    if V.threat_listed(url):
        return "listed on a public phishing/malware feed"
    return ""


class Redirects(urllib.request.HTTPRedirectHandler):
    def __init__(self):
        self.hops = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = urllib.parse.urljoin(req.full_url, newurl)
        why = unsafe(newurl)
        if why:
            raise urllib.error.URLError(f"redirect to unsafe address: {why}")
        self.hops.append(newurl)
        if len(self.hops) > 8:
            raise urllib.error.URLError("too many redirects")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, ua, timeout=25):
    h = Redirects()
    opener = urllib.request.build_opener(h, urllib.request.HTTPSHandler(context=ctx()))
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "text/html,application/xhtml+xml,application/json", "Accept-Language": "en-US,en;q=0.9"})
    with opener.open(req, timeout=timeout) as r:
        return r.geturl(), r.status, r.headers.get("Content-Type", ""), r.read(800_000).decode("utf-8", "replace")


def meta_desc(body):
    for prop in ("og:description", "description", "twitter:description"):
        m = re.search(rf'<meta[^>]+(?:property|name)=["\']{prop}["\'][^>]+content=["\']([^"\']+)', body, re.I) or \
            re.search(rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{prop}["\']', body, re.I)
        if m:
            return re.sub(r"\s+", " ", html.unescape(m.group(1))).strip()[:300]
    return ""


def lnkd_target(body):
    """LinkedIn's lnkd.in shows a 'you're leaving LinkedIn' page with the real address on it."""
    m = re.search(r'<a[^>]+data-tracking-control-name="external_url_click"[^>]+href="([^"]+)"', body) or \
        re.search(r'<a[^>]+href="([^"]+)"[^>]+data-tracking-control-name="external_url_click"', body)
    return html.unescape(m.group(1)) if m else ""


def oembed(url, plat):
    if plat == "x.com":
        url = url.replace("://x.com/", "://twitter.com/").replace("://www.x.com/", "://twitter.com/")
    try:
        _, status, _, body = fetch(OEMBED[plat] + urllib.parse.quote(url, safe=""), V.DESKTOP_UA, 20)
        d = json.loads(body)
        if status != 200 or not isinstance(d, dict):
            return None
        text = re.sub(r"<[^>]+>", " ", d.get("html", "")) if plat in ("x.com", "twitter.com") else ""
        text = re.sub(r"\s+", " ", html.unescape(text)).strip()
        text = re.sub(r"pic\.twitter\.com/\S+|— .*$", "", text).strip()
        title = d.get("title") or (f"{d.get('author_name', '')}: {text[:140]}" if text else d.get("author_name", ""))
        return {"title": title.strip()[:200], "author": d.get("author_name", "")} if title else None
    except Exception:  # noqa: BLE001
        return None


def check(url, trusted):
    res = {"ok": False, "url": "", "host": "", "level": "", "title": "", "desc": "", "reason": "", "blocked": False}
    url = url.strip()
    if url.startswith("http://"):
        url = "https://" + url[7:]
    why = unsafe(url)
    if why:
        res["reason"] = why
        return res
    final, body, status, ctype, err = url, "", 0, "", ""
    for ua in (V.UA, V.DESKTOP_UA):
        try:
            final, status, ctype, body = fetch(url, ua)
            if "lnkd.in" in (urllib.parse.urlparse(final).hostname or "") and lnkd_target(body):
                url = lnkd_target(body)
                why = unsafe(url)
                if why:
                    res["reason"] = "short link leads to an unsafe address: " + why
                    return res
                final, status, ctype, body = fetch(url, ua)
            err = ""
            break
        except urllib.error.HTTPError as e:
            err = f"site answered {e.code}"
            final = e.geturl() or final
        except Exception as e:  # noqa: BLE001
            err = f"could not open ({type(e).__name__}: {str(e)[:70]})"
            if "unsafe address" in str(e):
                res["reason"] = str(getattr(e, "reason", e))
                return res
    why = unsafe(final)
    if why:
        res["reason"] = "final address unsafe: " + why
        return res
    p = urllib.parse.urlparse(final)
    host = (p.hostname or "").removeprefix("www.")
    plat = platform(host)
    ok_tls, issuer = V.tls_check(p.hostname)
    if not ok_tls:
        res["reason"] = issuer
        return res
    res.update(host=host, cert_issuer=issuer, format=FORMAT.get(plat, ""))
    titles = V.page_titles(body) if body and "html" in ctype.lower() else []
    title = titles[0] if titles else ""
    path_q = p.path + ("?" + p.query if p.query else "")
    plat_path = bool(plat and re.search(PLATFORM_PATHS[plat], path_q))
    if plat and not plat_path:
        res["reason"] = f"not a post address on {plat} (a profile, search, login or home page)"
        return res
    # X, YouTube, Reddit, TikTok show a generic page even for posts that don't exist, so their own public
    # embed endpoint decides: it only answers for a post that exists and is public.
    if plat in OEMBED:
        o = oembed(V.clean(final), plat)
        if not o:
            res["reason"] = f"{plat} says this post doesn't exist, was deleted or is private"
            return res
        res.update(ok=True, level="post", url=V.clean(final), title=(o["title"] or title)[:200],
                   author=o["author"], desc=meta_desc(body))
        return res
    loaded = (not err and status == 200 and "html" in ctype.lower() and len(body) >= 1500 and title
              and not V.BAD_TITLE.search(title) and not V.BAD_PATH.search(p.path))
    if loaded and specific(title):
        res.update(ok=True, level="article", url=V.clean(final), title=title[:200], desc=meta_desc(body))
        return res
    # Blocked by a bot wall or a login wall (never a 404 or 410: a missing page fails).
    walled = bool(BLOCKED.search(err)) or (not err and status == 200 and (not title or V.BAD_TITLE.search(title) or not specific(title)))
    if walled and not V.BAD_PATH.search(p.path) and (plat_path or (V.is_trusted(host, trusted) and len(p.path.strip("/")) >= 8)):
        res.update(ok=True, level="site", url=V.clean(final), title="",
                   note="genuine address with a valid certificate; the site hides the post or page from automated checks")
        return res
    res["reason"] = err or (f"page didn't load as an article ('{title[:50]}')" if title else "page didn't load as an article")
    res["blocked"] = walled
    res["resolved"] = final
    return res


def load_saved():
    out = {}
    for f in (DATA / "db" / "reading").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8-sig"))
        d = d.get("data", d)
        if d.get("origin") == "user" and d.get("submitted_url"):
            out[f.stem] = d
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--merge-browser", action="store_true")
    a = ap.parse_args()
    out_p = DATA / "saved-checks.json"
    doc = json.loads(out_p.read_text(encoding="utf-8")) if out_p.exists() else {"checks": {}}
    checks = doc.get("checks", {})
    trusted = V.load_trusted()
    print("threat feeds:", V.load_threat_feeds())
    now = datetime.now().astimezone().isoformat(timespec="minutes")
    if a.merge_browser:
        bc_p = DATA / "browser-checks-saved.json"
        bc = json.loads(bc_p.read_text(encoding="utf-8")) if bc_p.exists() else {}
        for sid, chk in bc.items():
            prev = checks.get(sid)
            if not prev or prev.get("ok"):
                continue
            u, t = chk.get("url", ""), chk.get("page_title", "")
            why = unsafe(u)
            same = V.reg_domain(urllib.parse.urlparse(u).hostname or "") == V.reg_domain(urllib.parse.urlparse(prev.get("resolved") or prev.get("submitted", "")).hostname or "x")
            if why or not same or int(chk.get("chars", 0)) < 800 or not t or V.BAD_TITLE.search(t):
                prev["reason"] = "browser check failed: " + (why or ("different site" if not same else "no real page text or an error/login page"))
                continue
            ok_tls, issuer = V.tls_check(urllib.parse.urlparse(u).hostname)
            if not ok_tls:
                prev["reason"] = "browser check: " + issuer
                continue
            prev.update(ok=True, level="article", url=V.clean(u), host=(urllib.parse.urlparse(u).hostname or "").removeprefix("www."),
                        title=t[:200], cert_issuer=issuer, method="browser", reason="", checked_at=now)
    else:
        saved = load_saved()
        todo = []
        for sid, d in saved.items():
            prev = checks.get(sid)
            if prev and prev.get("submitted") == d["submitted_url"] and (prev.get("ok") or prev.get("tries", 0) >= MAX_TRIES):
                continue
            todo.append((sid, d))
        for sid, d in todo:
            prev = checks.get(sid) or {}
            tries = (prev.get("tries", 0) if prev.get("submitted") == d["submitted_url"] else 0) + 1
            res = check(d["submitted_url"], trusted)
            keep = {k: prev[k] for k in ("topic", "minutes", "about") if prev.get(k)}
            checks[sid] = {**keep, **res, "submitted": d["submitted_url"], "tries": tries, "checked_at": now,
                           "format": res.get("format") or d.get("format") or prev.get("format", "")}
            print(("OK   " if res["ok"] else "FAIL ") + f"{sid} [{res.get('level') or '-'}] {res.get('host') or ''} {res['reason']}")
        # Re-check verified links against today's threat feeds; drop checks for links the user removed.
        for sid, c in list(checks.items()):
            if sid not in saved:
                del checks[sid]
            elif c.get("ok") and V.threat_listed(c.get("url", "")):
                c.update(ok=False, reason="now listed on a public phishing/malware feed", checked_at=now)
        need = [{"id": sid, "open": c.get("resolved") or c["submitted"]} for sid, c in checks.items()
                if not c.get("ok") and c.get("blocked") and c.get("tries", 0) <= MAX_TRIES]
        (DATA / "browser-todo-saved.json").write_text(json.dumps(need, indent=1), encoding="utf-8")
        print(f"{len(todo)} checked, {sum(c.get('ok', False) for c in checks.values())}/{len(checks)} saved links verified, {len(need)} need a browser check")
    doc = {"updated": now, "checks": checks}
    out_p.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
