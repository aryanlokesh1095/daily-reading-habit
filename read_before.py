"""Already-read filter (the user's request, 13 Dec 2026): never suggest again what they already read.

Built from the local copy of the board's `reading` and `reactions` collections (data/db/, refreshed in run step 1):
  - pieces marked Completed or Archived, and pieces in Currently reading with logged time (read in part);
  - pieces they marked Not for me;
  - links they saved or logged by hand (their address and title count too).
A new candidate is "already read" when its id or cleaned address matches one of those, or its title is
the same piece (word overlap of 60% or more: the same article reached through a Google News link or another
address). A different article on the same story is NOT dropped here: the editor sees the recent reading
list (editor_view.py) and keeps follow-ups out of the picks.
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(__file__).parent / "data"
DONE = {"completed", "archived"}
STOP = set("a an the of to in on for and or with by at from is are was be as it its this that new how why what after over into says".split())
TITLE_MATCH = 0.6


def tokens(title):
    return {w for w in re.findall(r"[a-z0-9']+", (title or "").lower()) if w not in STOP and len(w) > 2}


def _docs(coll):
    out = []
    for p in (DATA / "db" / coll).glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        d = d.get("data", d)
        d.setdefault("id", p.stem)
        out.append(d)
    return out


def load(canon):
    """Everything the user has read or turned down: {'ids', 'urls', 'titles': [(tokens, title, date)]}."""
    ids, urls, titles = set(), set(), []

    def add(did, title, date, *addrs):
        if did and not str(did).startswith(("manual-", "saved-")):
            ids.add(str(did))
        for u in addrs:
            if u and str(u).startswith("http"):
                try:
                    urls.add(canon(str(u)))
                except Exception:  # noqa: BLE001
                    pass
        tk = tokens(title)
        if len(tk) >= 3:
            titles.append((tk, title, date or ""))

    for r in _docs("reading"):
        sess = sum(float(s.get("minutes") or 0) for s in r.get("sessions") or [])
        if r.get("status") in DONE or (r.get("status") == "reading" and sess > 0):
            add(r["id"], r.get("title"), (r.get("completed_at") or r.get("updated") or "")[:10], r.get("url"), r.get("submitted_url"))
    for r in _docs("reactions"):
        if r.get("action") == "skip":
            add(r["id"], r.get("title"), (r.get("at") or "")[:10], r.get("url"))
    return {"ids": ids, "urls": urls, "titles": titles}


def seen_before(known, iid, url, title, canon):
    """True when this candidate is a piece the user already read or turned down."""
    if iid in known["ids"]:
        return True
    try:
        if canon(url) in known["urls"]:
            return True
    except Exception:  # noqa: BLE001
        pass
    tk = tokens(title)
    if len(tk) < 3:
        return False
    return any(len(tk & k) / len(tk | k) >= TITLE_MATCH for k, _, _ in known["titles"])


def recent_reads(days=14):
    """Titles the user finished in the last `days` days (for the editor: same-story follow-ups stay out of the picks)."""
    cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = []
    for r in _docs("reading"):
        if r.get("status") in DONE:
            day = (r.get("completed_at") or r.get("updated") or "")[:10]
            if day >= cut and r.get("title"):
                rows.append((day, r.get("source") or "", r["title"]))
    return sorted(rows, reverse=True)
