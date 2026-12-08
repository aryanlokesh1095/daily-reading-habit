"""Micky's reading scorecard: the numbers behind the weekly and monthly reviews.

Input:  data/db/reading/*.json (synced with db_query + save_db.py), data/day-*.json,
        data/db/books + data/db/book_progress (Lucky's Bookshelf, read-only mirror; 6 Dec 2026)
Output: data/scorecard.json, printed summary
Usage:  python scorecard.py --week 2026-11-23   (a Monday)   and/or   --month 2026-11
The page computes the live numbers itself; this script gives Claude the same numbers plus context
(what Micky picked each day, what got finished or skipped) so the review can explain the low days.

Two goals since 6 Dec 2026 (the user's): 30 minutes of news and 10 book pages a day, counted apart and together.
Overall day score = min(news/30, 1)*50 + min(pages/10, 1)*50, the same formula as the board's Scorecard.
"total"/"benchmark"/"days_met" stay news minutes (unchanged meaning); book and overall fields are added beside them.
"""
import argparse, json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

DATA = Path(__file__).parent / "data"
GOAL = 30
BOOK_GOAL = 10


def load_col(name):
    out = {}
    for f in (DATA / "db" / name).glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8-sig"))
        out[f.stem] = d.get("data", d)
    return out


def load_books():
    """Per day: pages read and book minutes (reader time when recorded, else pages x the book's minutes per page)."""
    books, prog = load_col("books"), load_col("book_progress")
    days = defaultdict(lambda: {"pages": 0, "mins": 0.0, "books": defaultdict(int)})
    events = []
    for bid, p in prog.items():
        b = books.get(bid, {})
        rate = (b.get("minutes") / b.get("pages")) if b.get("minutes") and b.get("pages") else 1.3
        mins = p.get("mins") or {}
        for d, n in (p.get("days") or {}).items():
            days[d]["pages"] += int(n or 0); days[d]["books"][b.get("title", bid)] += int(n or 0)
            if d not in mins: days[d]["mins"] += (n or 0) * rate
        for d, m in mins.items():
            days[d]["mins"] += m or 0
        for k, what in (("started_at", "started"), ("finished_at", "finished" if p.get("status") == "finished" else "set aside")):
            if p.get(k): events.append({"day": p[k][:10], "event": what, "title": b.get("title", bid), "page": p.get("page"), "pages": b.get("pages")})
    return days, events


def day_score(n, p):
    return round(min(n / GOAL, 1) * 50 + min(p / BOOK_GOAL, 1) * 50)


def load_reading():
    out = {}
    sc_p = DATA / "saved-checks.json"
    checks = json.loads(sc_p.read_text(encoding="utf-8-sig")).get("checks", {}) if sc_p.exists() else {}
    for f in (DATA / "db" / "reading").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8-sig"))
        d = d.get("data", d)
        if d.get("origin") == "user" and not d.get("topic"):  # saved link: Micky's check gives the topic
            d["topic"] = checks.get(f.stem, {}).get("topic", "") or "saved"
        out[f.stem] = d
    return out


def load_reactions():
    out = {}
    for f in (DATA / "db" / "reactions").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8-sig"))
        out[f.stem] = d.get("data", d)
    return out


def days_in(start, n):
    return [(start + timedelta(days=i)).isoformat() for i in range(n)]


def summarize(keys, reading, reactions, bdays=None, bevents=()):
    bdays = bdays or {}
    per_day = {k: {"minutes": 0, "topics": defaultdict(int), "picks": [], "picked_topics": defaultdict(int),
                   "picks_finished": 0, "skips": 0, "reacted": 0} for k in keys}
    for r in reading.values():
        for s in r.get("sessions", []):
            if s.get("day") in per_day:
                m = int(s.get("minutes") or 0)
                per_day[s["day"]]["minutes"] += m
                per_day[s["day"]]["topics"][r.get("topic", "other")] += m
    for k in keys:
        f = DATA / f"day-{k}.json"
        if not f.exists():
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        by = {i["id"]: i for i in d["items"]}
        for pid in d.get("picks", []) + ([d["bonus"]] if d.get("bonus") else []):
            it = by.get(pid)
            if not it:
                continue
            per_day[k]["picks"].append({"title": it["title"][:90], "topic": it["topic"], "score": it["score"], "minutes": it["minutes"],
                                        "status": reading.get(pid, {}).get("status", ""), "reaction": reactions.get(pid, {}).get("action", "")})
            per_day[k]["picked_topics"][it["topic"]] += 1
            if reading.get(pid, {}).get("status") in ("completed", "archived"):
                per_day[k]["picks_finished"] += 1
        for iid, r in reactions.items():
            if r.get("date") == k:
                per_day[k]["reacted"] += 1
                per_day[k]["skips"] += r.get("action") == "skip"
    topics = defaultdict(int)
    for v in per_day.values():
        for t, m in v["topics"].items():
            topics[t] += m
    for k, v in per_day.items():
        b = bdays.get(k, {})
        v["pages"] = b.get("pages", 0); v["book_minutes"] = round(b.get("mins", 0)); v["books"] = dict(b.get("books", {}))
        v["score"] = day_score(v["minutes"], v["pages"])
    total = sum(v["minutes"] for v in per_day.values())
    past = [k for k in keys if date.fromisoformat(k) <= date.today()]
    low = [{"day": k, "weekday": date.fromisoformat(k).strftime("%a"), "minutes": v["minutes"], "pages": v["pages"], "score": v["score"],
            "short": [g for g, miss in (("news", v["minutes"] < GOAL), ("book", v["pages"] < BOOK_GOAL)) if miss],
            "picked_topics": dict(v["picked_topics"]), "picks_finished": v["picks_finished"], "picks": len(v["picks"]),
            "skips": v["skips"], "reacted": v["reacted"], "books": v["books"]}
           for k, v in per_day.items() if (v["minutes"] < GOAL or v["pages"] < BOOK_GOAL) and k in past]
    for v in per_day.values():
        v["topics"] = dict(v["topics"]); v["picked_topics"] = dict(v["picked_topics"])
    pages = sum(v["pages"] for v in per_day.values())
    book_min = sum(v["book_minutes"] for v in per_day.values())
    return {"total": total, "benchmark": GOAL * len(keys), "days_met": sum(v["minutes"] >= GOAL for v in per_day.values()),
            "book_pages": pages, "book_benchmark": BOOK_GOAL * len(keys), "book_days_met": sum(v["pages"] >= BOOK_GOAL for v in per_day.values()),
            "book_minutes": book_min, "reading_minutes": total + book_min,
            "overall_avg": round(sum(per_day[k]["score"] for k in past) / len(past)) if past else 0,
            "both_met": sum(per_day[k]["minutes"] >= GOAL and per_day[k]["pages"] >= BOOK_GOAL for k in past), "days_counted": len(past),
            "book_events": [e for e in bevents if e["day"] in per_day],
            "topics": dict(sorted(topics.items(), key=lambda kv: -kv[1])), "low_days": low, "per_day": per_day}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--week", help="Monday, YYYY-MM-DD")
    ap.add_argument("--month", help="YYYY-MM")
    a = ap.parse_args()
    reading, reactions = load_reading(), load_reactions()
    bdays, bevents = load_books()
    out = {}
    if a.week:
        start = date.fromisoformat(a.week)
        out["week"] = {"start": a.week, "end": (start + timedelta(days=6)).isoformat(), **summarize(days_in(start, 7), reading, reactions, bdays, bevents)}
        prev = summarize(days_in(start - timedelta(days=7), 7), reading, reactions, bdays, bevents)
        out["week"]["prev_total"], out["week"]["prev_topics"] = prev["total"], prev["topics"]
        out["week"]["prev_book_pages"], out["week"]["prev_overall_avg"] = prev["book_pages"], prev["overall_avg"]
    if a.month:
        y, m = map(int, a.month.split("-"))
        start = date(y, m, 1)
        n = ((date(y + m // 12, m % 12 + 1, 1)) - start).days
        out["month"] = {"month": a.month, **summarize(days_in(start, n), reading, reactions, bdays, bevents)}
    (DATA / "scorecard.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    for k, v in out.items():
        print(f"{k}: news {v['total']}/{v['benchmark']} min (goal met {v['days_met']} days); book {v['book_pages']}/{v['book_benchmark']} pages "
              f"(goal met {v['book_days_met']} days, ~{v['book_minutes']} min); overall avg {v['overall_avg']}%, both goals {v['both_met']}/{v['days_counted']} days; "
              f"short days {len(v['low_days'])}; top topics {list(v['topics'].items())[:4]}")


if __name__ == "__main__":
    main()
