"""Lucky's settings: the [bookshelf] section of ../config.toml, with safe defaults. No AI.

    [bookshelf]
    pd_years = 70                 # public domain when every author and translator died more than N years ago
    pd_region = "your country"    # shown in reasons, e.g. "the UK", "India", "Canada"
    store_country = "US"          # two-letter country for Apple Books / Google Play lookups
    amazon_domain = "www.amazon.com"
    currency_symbol = "$"

Copyright terms differ by country (life + 60 in India, life + 70 in the EU and UK, and the US uses
publication dates instead). Set pd_years for where YOU live; if unsure, keep 70 (the stricter choice
for most places). Lucky only downloads from Standard Ebooks, Project Gutenberg and OpenStax either way.
"""
import tomllib
from pathlib import Path

_p = Path(__file__).resolve().parent.parent / "config.toml"
_cfg = tomllib.loads(_p.read_text(encoding="utf-8")).get("bookshelf", {}) if _p.exists() else {}

PD_YEARS = int(_cfg.get("pd_years", 70))
PD_REGION = str(_cfg.get("pd_region", "your country"))
STORE_COUNTRY = str(_cfg.get("store_country", "US")).upper()
AMAZON_DOMAIN = str(_cfg.get("amazon_domain", "www.amazon.com")).lower()
CURRENCY = str(_cfg.get("currency_symbol", "$"))
