"""Micky stage 5: turn the user's dashboard reactions into taste weights.

Input:  data/db/reactions/*.json  (synced with db_query + save_db.py)
        data/day-*.json           (to look up each reacted item's topic, source, hook, format, score)
Output: data/taste.json           (affinities Claude uses when scoring)
        data/learning-doc.json    (written to the dashboard's meta/learning doc)
Usage:  python learn.py
"""
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).parent / "data"
# reaction -> signal.
# Since 6 Dec 2026 (the user's redesign): before reading, the only choice is "skip" (Not for me, judged from the card).
# After reading, the board asks first: "interested" (a real like), "less" (fine, but don't bring more like it) or
# "skip" (Not for me). Finishing a piece is no longer a like on its own: the user can finish something they
# didn't want more of, so status-only signals are weak ("finished" 0.2, "touched" 0.1).
# Older buttons keep their old weights for history: "loved" = "Glad I saw it, but don't change much",
# "read" and "later". skip_soft = archived without ever starting (from reading status, no reaction).
WEIGHT = {"interested": 1.0, "less": -0.4, "skip": -1.0, "skip_before": -0.7,
          "read": 1.0, "loved": 0.6, "later": 0.5,
          "finished": 0.2, "touched": 0.1, "skip_soft": -0.3}


def main():
    items = {}
    for f in sorted(DATA.glob("day-*.json")):
        for it in json.loads(f.read_text(encoding="utf-8-sig"))["items"]:
            items[it["id"]] = it
    def load(coll):
        out = {}
        for f in (DATA / "db" / coll).glob("*.json"):
            d = json.loads(f.read_text(encoding="utf-8-sig"))
            out[f.stem] = d.get("data", d)
        return out

    sc_p = DATA / "saved-checks.json"
    saved_checks = json.loads(sc_p.read_text(encoding="utf-8-sig")).get("checks", {}) if sc_p.exists() else {}
    reactions = []
    react_docs = load("reactions")
    for rid, r in react_docs.items():
        it = items.get(rid) or (r if r.get("topic") else None)
        if it and r.get("action") in WEIGHT:
            it = {"hook": "none", "format": "", "source": "", "score": 0, "verdict": "", **it}
            # A "Not for me" from the card alone (not read) weighs a little less than one after reading.
            if r.get("action") == "skip" and r.get("stage") == "before":
                r = {**r, "action": "skip_before"}
            reactions.append((it, r))
    # Reading status is a signal too, used only when the user left no reaction on that item.
    for rid, s in load("reading").items():
        if rid in react_docs:
            continue
        hist = {h.get("status") for h in s.get("history", [])}
        st = s.get("status")
        w = ("finished" if st == "completed" else "touched" if st in ("reading", "selected", "not_started")
             else "touched" if "reading" in hist or "completed" in hist else "skip_soft")
        it = items.get(rid) or s
        if s.get("origin") == "user":  # links the user saved: topic/format come from Micky's check
            c = saved_checks.get(rid, {})
            it = {**it, "topic": s.get("topic") or c.get("topic", ""), "format": s.get("format") or c.get("format", ""), "source": c.get("host", "")}
        it = {"hook": "none", "format": "", "source": "", "score": 0, "verdict": "", **it}
        reactions.append((it, {"action": w, "reasons": []}))

    feats = defaultdict(lambda: {"pos": 0.0, "neg": 0.0, "n": 0})
    reasons = defaultdict(int)
    topic_n = defaultdict(int)
    score_pos, score_neg, pick_hits, pick_n = [], [], 0, 0
    for it, r in reactions:
        w = WEIGHT[r["action"]]
        topic_n[it["topic"]] += 1
        for key in (f"topic:{it['topic']}", f"source:{it['source']}", f"hook:{it['hook']}", f"format:{it['format']}"):
            if key.endswith(":") or key.endswith(":None"):
                continue
            feats[key]["n"] += 1
            feats[key]["pos" if w > 0 else "neg"] += abs(w)
        for x in r.get("reasons", []):
            reasons[x] += 1
        (score_pos if w > 0 else score_neg).append(it["score"])
        if it["verdict"] in ("must", "worth"):
            pick_n += 1
            pick_hits += w > 0

    # Smoothed affinity in [-1, 1]; with few reactions it stays near 0.
    aff = {k: round((v["pos"] - v["neg"]) / (v["pos"] + v["neg"] + 3), 2) for k, v in feats.items()}
    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None  # noqa: E731
    explicit = sum(1 for _, r in reactions if r["action"] in ("interested", "less", "skip", "skip_before", "loved", "read"))
    taste = dict(updated=datetime.now().isoformat(timespec="minutes"), reactions=len(reactions), explicit_feedback=explicit,
                 affinity=dict(sorted(aff.items(), key=lambda kv: -abs(kv[1]))),
                 counts={k: v["n"] for k, v in feats.items()}, topic_reactions=dict(topic_n),
                 reasons=dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
                 avg_score_liked=avg(score_pos), avg_score_skipped=avg(score_neg),
                 high_score_hit_rate=round(pick_hits / pick_n, 2) if pick_n else None)
    (DATA / "taste.json").write_text(json.dumps(taste, indent=1, ensure_ascii=False), encoding="utf-8")

    top = lambda sign: [  # noqa: E731
        {"feature": k, "affinity": v, "n": feats[k]["n"]}
        for k, v in taste["affinity"].items() if (v > 0 if sign > 0 else v < 0) and feats[k]["n"] >= 2][:8]
    prev = DATA / "learning-doc.json"
    old = json.loads(prev.read_text(encoding="utf-8")) if prev.exists() else {}
    doc = dict(updated=taste["updated"], reactions=len(reactions), likes=top(1), dislikes=top(-1),
               reasons=taste["reasons"], avg_score_liked=taste["avg_score_liked"],
               avg_score_skipped=taste["avg_score_skipped"], high_score_hit_rate=taste["high_score_hit_rate"],
               learned=old.get("learned", []), changes=old.get("changes", []))
    prev.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(reactions)} reactions -> taste.json; hit rate {taste['high_score_hit_rate']}")


if __name__ == "__main__":
    main()
