"""What Micky has learned about the user's reading taste, handed to Lucky for book picks (6 Dec 2026).

The user's design: Micky owns the one Learning section; Lucky (the bookshelf agent on the same board)
shapes book suggestions from what the user gave positive feedback on in the last two weeks.

Only explicit feedback counts (the user's rule from 6 Dec: finishing a piece is not a like):
  interested (and the old "loved" button) = positive; "less" = fine but less; "skip" = not for me.

Usage:
  python lucky_feed.py [--date YYYY-MM-DD] [--days 14]
Reads data/db/reactions/*.json and, if fresh (8 days or less), data/lucky-themes.json written by the
micky-learner on Sundays. Writes data/taste-for-lucky.json, which the run writes to meta/taste_for_lucky.
"""
import argparse, json, sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import micky_config  # noqa: E402

DB = HERE / "data" / "db" / "reactions"
THEMES = HERE / "data" / "lucky-themes.json"
OUT = HERE / "data" / "taste-for-lucky.json"

LABELS = micky_config.topics()
POS, LESS, NEG = {"interested", "loved"}, {"less"}, {"skip"}


def label(k):
    if k in LABELS:
        return LABELS[k]
    try:
        from explore import labels
        lab = labels().get(k)
        if lab:
            return lab
    except Exception:
        pass
    return str(k or "").removeprefix("x-").replace("-", " ").strip() or "Other"


def read_json(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def build(today, days):
    since = (today - timedelta(days=days)).isoformat()
    topics, liked, avoid_titles = {}, [], []
    for f in sorted(DB.glob("*.json")) if DB.exists() else []:
        try:
            r = read_json(f)
        except (OSError, ValueError):
            continue
        a, when = r.get("action"), str(r.get("at") or r.get("date") or "")[:10]
        if not when or when < since or when > today.isoformat():
            continue
        if a not in POS | LESS | NEG:
            continue
        t = r.get("topic") or "other"
        c = topics.setdefault(t, {"topic": t, "label": label(t), "interested": 0, "less": 0, "skip": 0})
        c["interested" if a in POS else "less" if a in LESS else "skip"] += 1
        item = {"title": str(r.get("title") or "")[:160], "topic": label(t), "date": when}
        reasons = [x for x in (r.get("reasons") or []) if isinstance(x, str)][:3]
        if reasons:
            item["reasons"] = reasons
        if a in POS:
            liked.append(item)
        elif a in NEG and r.get("stage") != "before":
            avoid_titles.append(item)
    rows = sorted(topics.values(), key=lambda c: (-(c["interested"] - 0.4 * c["less"] - c["skip"]), -c["interested"], c["label"]))
    for c in rows:
        c["net"] = round(c["interested"] - 0.4 * c["less"] - c["skip"], 1)
    likes = [c for c in rows if c["interested"] >= 2 and c["net"] > 0]
    avoid = [c for c in rows if c["skip"] >= 2 and c["interested"] == 0]
    themes, themes_date = [], None
    if THEMES.exists():
        try:
            t = read_json(THEMES)
            d = date.fromisoformat(str(t.get("date"))[:10])
            if 0 <= (today - d).days <= 8:
                themes = [x for x in t.get("themes", []) if isinstance(x, dict) and x.get("theme")][:5]
                themes_date = d.isoformat()
        except (OSError, ValueError, TypeError):
            pass
    liked.sort(key=lambda x: x["date"], reverse=True)
    n_pos = sum(c["interested"] for c in rows)
    doc = {
        "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "date": today.isoformat(),
        "window_days": days,
        "since": since,
        "feedback_count": sum(c["interested"] + c["less"] + c["skip"] for c in rows),
        "liked_topics": likes,
        "avoid_topics": [{"topic": c["topic"], "label": c["label"], "skip": c["skip"]} for c in avoid],
        "all_topics": rows,
        "themes": themes,
        "themes_date": themes_date,
        "liked_pieces": liked[:15],
        "note": (f"From {n_pos} pieces you marked Interested on Micky in the last {days} days."
                 if n_pos else f"No Interested feedback on Micky in the last {days} days yet, so Lucky leans on its own profile."),
    }
    return doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().isoformat())
    ap.add_argument("--days", type=int, default=14)
    a = ap.parse_args()
    doc = build(date.fromisoformat(a.date), a.days)
    OUT.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"taste for Lucky: {doc['feedback_count']} feedback in {a.days} days; "
          f"likes: {', '.join(c['label'] for c in doc['liked_topics']) or 'none yet'}; "
          f"avoid: {', '.join(c['label'] for c in doc['avoid_topics']) or 'none'}; themes: {len(doc['themes'])} -> {OUT.name} "
          f"({len(json.dumps(doc))} bytes)")


if __name__ == "__main__":
    main()
