"""Network helpers for the bookshelf agent. Standard library only, no API keys.

Every request goes through get(): full TLS verification (on Windows, against the trusted Root
store only, because an expired cross-cert in the CurrentUser store can break Let's Encrypt chains),
one retry, and a polite User-Agent.
"""
import gzip
import json
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
UA = "bookshelf-agent/1.0 (personal reading app; standard-library Python)"

# Only these hosts are ever downloaded from. Adding a host is the user's call.
ALLOWED_HOSTS = {
    "standardebooks.org",
    "www.gutenberg.org",
    "gutenberg.pglaf.org",
    "gutendex.com",
    "openstax.org",
    "assets.openstax.org",
}

_CTX = None


def ctx():
    global _CTX
    if _CTX is None:
        if hasattr(ssl, "enum_certificates"):
            _CTX = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            for der, enc, _ in ssl.enum_certificates("ROOT"):
                if enc == "x509_asn":
                    try:
                        _CTX.load_verify_locations(cadata=der)
                    except ssl.SSLError:
                        pass
        else:
            _CTX = ssl.create_default_context()
    return _CTX


def host_ok(url, hosts=None):
    p = urllib.parse.urlparse(url)
    return p.scheme == "https" and p.hostname in (hosts or ALLOWED_HOSTS) and not p.username and p.port in (None, 443)


def get(url, timeout=60, retries=1, binary=True, hosts=None):
    """Fetch url and return (final_url, content_type, bytes). Raises on failure.
    `hosts` swaps in another allow-list (buy_links.py uses the official store lookup APIs);
    book downloads always use ALLOWED_HOSTS."""
    if not host_ok(url, hosts):
        raise ValueError(f"host not on the allowed list: {url}")
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=timeout, context=ctx()) as r:
                final = r.geturl()
                if not host_ok(final, hosts):
                    raise ValueError(f"redirected off the allowed list: {final}")
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                return final, (r.headers.get("Content-Type") or ""), body
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (403, 404, 410):
                break
        except Exception as e:  # timeouts, resets
            last = e
        if attempt < retries:
            time.sleep(3)
    raise RuntimeError(f"{url}: {last}")


def get_text(url, **kw):
    return get(url, **kw)[2].decode("utf-8", "replace")


def get_json(url, **kw):
    return json.loads(get(url, **kw)[2])
