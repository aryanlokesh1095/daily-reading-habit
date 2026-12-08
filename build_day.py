"""Micky stage 4: merge Claude's scores into the day's candidates, choose picks, write the dashboard doc.

Input:  data/candidates-DATE.json and data/scored-DATE.json
        scored = {"items": [{"id", "s": [interest, hook, quality, ease], "why", "int", "hook", "min", "lean"}],
                  "picks": [ids, optional: Claude's override], "calibrate": [ids, optional], "note": "optional day note"}
Output: data/day-DATE.json  (board_payload.py turns it into the compact doc written to the dashboard's `days/DATE`)
Usage:  python build_day.py --date YYYY-MM-DD
"""
import argparse, json
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).parent / "data"


# The user's daily reading time. Picks never add up to more than this (1 Dec 2026: was 35, so days ran over the 30 minutes).
BUDGET = 30

def verdict(score):
    return "must" if score >= 85 else "worth" if score >= 70 else "skim" if score >= 50 else "skip"


def choose_picks(items, taste):
    """Top items within ~30 minutes, at most 3 per topic, plus the useful/video/wildcard rules from profile.md."""
    ranked = sorted(items, key=lambda x: -x["score"])
    picks, per_topic, minutes = [], {}, 0
    for it in ranked:
        if it["score"] < 60 or len(picks) >= 9:
            break
        if per_topic.get(it["topic"], 0) >= 3 or minutes + it["minutes"] > BUDGET:
            continue
        picks.append(it); per_topic[it["topic"]] = per_topic.get(it["topic"], 0) + 1; minutes += it["minutes"]

    def add_if(cond, floor):
        if any(cond(p) for p in picks):
            return
        cand = next((x for x in ranked if cond(x) and x["score"] >= floor and x not in picks), None)
        if cand:
            picks.append(cand)

    add_if(lambda x: x["hook"] == "useful", 60)
    add_if(lambda x: x["format"] == "video", 80)  # default: videos only when exceptional (edit in profile.md)
    # Wildcard: the best piece from the topic the user has reacted to least.
    reacted = taste.get("topic_reactions", {})
    topics = sorted({x["topic"] for x in items}, key=lambda t: reacted.get(t, 0))
    for t in topics:
        cand = next((x for x in ranked if x["topic"] == t and x["score"] >= 60 and x not in picks), None)
        if cand:
            cand["wildcard"] = True
            picks.append(cand)
            break
    return [p["id"] for p in picks[:11]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    a = ap.parse_args()
    cand = json.loads((DATA / f"candidates-{a.date}.json").read_text(encoding="utf-8"))
    scored = json.loads((DATA / f"scored-{a.date}.json").read_text(encoding="utf-8"))
    taste_p = DATA / "taste.json"
    taste = json.loads(taste_p.read_text(encoding="utf-8")) if taste_p.exists() else {}
    sc = {s["id"]: s for s in scored["items"]}
    # STRICT LINK RULE: only items whose link verify_links.py verified are published. No verification file = no digest.
    vfile = DATA / f"verified-{a.date}.json"
    if not vfile.exists():
        raise SystemExit(f"Refusing to build: {vfile.name} is missing. Run verify_links.py first (strict link rule).")
    vres = json.loads(vfile.read_text(encoding="utf-8"))
    ver = vres["results"]

    items, unscored, unverified = [], 0, 0
    for c in cand["items"]:
        s = sc.get(c["id"])
        if not s:
            unscored += 1
            continue
        v = ver.get(c["id"])
        if not v or not v.get("ok") or not str(v.get("url", "")).startswith("https://"):
            unverified += 1
            continue
        parts = [int(x) for x in s["s"]]
        score = max(0, min(100, sum(parts)))
        items.append(dict(
            id=c["id"], title=c["title"], url=v["url"], verified=True, host=v.get("host", ""), verify_method=v.get("method", "script"),
            verify_level=v.get("level") or "article", cert_issuer=v.get("cert_issuer", ""),
            verified_at=vres.get("checked_at", ""), source=c["source"], topic=c["topic"], format=c["format"],
            paywall=c["paywall"], author=c["author"], published=c["published"], summary=c["summary"][:220],
            # Other outlets' copies aren't verified, so only their names are kept, never their links.
            also_in=[{"source": x["source"]} for x in c["also_in"][:4]], score=score, parts=parts, verdict=verdict(score), why=s.get("why", ""),
            interesting=s.get("int", "") if score >= 50 else "", hook=s.get("hook", "none"),
            minutes=int(s.get("min", 5)), lean=s.get("lean", ""),
        ))
    items.sort(key=lambda x: -x["score"])
    # Claude's override picks that survived verification come first; the next-best verified items top up
    # the list (the budget step below trims it back to ~30 minutes in score order).
    # FREE ONLY (the user's rule, 28 Nov 2026): hard-paywalled pieces never become picks, the bonus, or the email.
    # Metered/partial sites (a few free articles a month) are still allowed.
    pickable = [i for i in items if i.get("paywall") != "yes"]
    published = {i["id"] for i in pickable}
    override = [p for p in (scored.get("picks") or []) if p in published]
    # "skip_picks" (optional): ids Claude keeps out of the picks, e.g. a second write-up of the same story
    # (added 1 Dec 2026, when the top-up re-added a duplicate Anthropic story the override had dropped).
    skip = set(scored.get("skip_picks") or [])
    # New topics to try (the user's request, 6 Dec 2026): topics on trial get their own small daily slot outside the
    # 30 minutes, so the topics the user likes keep every pick. Kept topics compete for picks like any other.
    from explore import slot, labels, trial_topics
    trials = trial_topics()
    explore_ids = slot([i for i in pickable if i["id"] not in skip], datetime.strptime(a.date, "%Y-%m-%d").date())
    pickable_main = [i for i in pickable if i["topic"] not in trials and i["id"] not in explore_ids]
    override = [p for p in override if p not in explore_ids]
    picks = override + [p for p in choose_picks([i for i in pickable_main if i["id"] not in skip], taste) if p not in override]
    wildcards = [it["id"] for it in items if it.pop("wildcard", False) and it["id"] in picks]
    if scored.get("picks") and scored.get("wildcards"):  # Claude's override names its own wildcard
        wildcards = [w for w in scored["wildcards"] if w in picks]

    # Enforce the 30-minute budget, overrides included. One long piece (over 20 min) may ride along
    # as the day's "bonus" long read/listen, outside the budget; picks themselves stay within BUDGET minutes.
    by_id = {i["id"]: i for i in items}
    long_ones = sorted((p for p in picks if by_id.get(p, {}).get("minutes", 0) > 20), key=lambda p: -by_id[p]["score"])
    bonus = scored.get("bonus") if scored.get("bonus") in published else (long_ones[0] if long_ones else "")
    picks = [p for p in picks if p in by_id and p != bonus and by_id[p]["minutes"] <= 20]
    kept, total = [], 0
    # Override picks claim the budget first (in score order), then the top-up fills what's left
    # (1 Dec 2026: a top-up item scoring higher was squeezing out an override wildcard).
    for p in sorted(picks, key=lambda p: (p not in override, -by_id[p]["score"])):
        if total + by_id[p]["minutes"] <= BUDGET:
            kept.append(p); total += by_id[p]["minutes"]
    picks = [p for p in picks if p in kept]
    wildcards = [w for w in wildcards if w in picks]

    stats = dict(cand["stats"])
    stats.pop("source_errors", None)
    stats.update(scored=len(items), unscored=unscored, unverified_dropped=unverified,
                 must=sum(i["verdict"] == "must" for i in items), worth=sum(i["verdict"] == "worth" for i in items),
                 skim=sum(i["verdict"] == "skim" for i in items), skip=sum(i["verdict"] == "skip" for i in items),
                 pick_minutes=sum(i["minutes"] for i in items if i["id"] in picks),
                 source_errors=len(cand["stats"].get("source_errors", [])))
    doc = dict(date=a.date, generated_at=datetime.now().astimezone().isoformat(timespec="minutes"),
               note=scored.get("note", ""), picks=picks, wildcards=wildcards, bonus=bonus, calibrate=scored.get("calibrate", []),
               explore=explore_ids, explore_topics=labels(), stats=stats, items=items)
    # The dashboard database refuses documents over 256 KB (262144 bytes). On a big day (1 Dec 2026: 388
    # verified items, 342 KB), slim the doc: per-item fields the board and email never read go first
    # (the run's verification time moves to stats), then summaries are cut to 120 characters.
    LIMIT = 240_000  # ~22 KB of headroom under the database's 262,144-byte cap
    size = lambda: len(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if size() > LIMIT:
        stats["verified_at"] = vres.get("checked_at", "")
        for it in items:
            for k in ("verified_at", "author", "published"):
                it.pop(k, None)
            if it.get("verify_method") == "script":
                it.pop("verify_method")
            if it.get("verify_level") != "site":
                it.pop("cert_issuer", None)
    if size() > LIMIT:
        for it in items:
            it["summary"] = it["summary"][:120]
    if size() > LIMIT:
        for it in items:
            if it["verdict"] == "skip":
                it["summary"] = ""
    # Still too big (1 Dec 2026 ended at ~258 KB, right at the edge): guarantee a fit.
    # Low verdicts are slimmed to what a list row shows, then the lowest-scoring ones are left off the board
    # (the count goes in stats so the board can say so). Picks, bonus, wildcards and calibration items are never touched.
    keep_full = set(picks) | set(wildcards) | set(doc["calibrate"]) | set(explore_ids) | ({bonus} if bonus else set())
    ROW = ("id", "title", "url", "host", "source", "topic", "format", "minutes", "paywall", "lean", "score",
           "verdict", "why", "hook", "verified", "verify_level")
    for level in ("skip", "skim"):
        if size() <= LIMIT:
            break
        for it in items:
            if it["verdict"] == level and it["id"] not in keep_full:
                for k in [k for k in it if k not in ROW]:
                    it.pop(k)
        hidden = 0
        while size() > LIMIT:
            low = [i for i in items if i["verdict"] == level and i["id"] not in keep_full]
            if not low:
                break
            drop = min(low, key=lambda i: i["score"])
            items.remove(drop); hidden += 1
        if hidden:
            stats[f"{level}_hidden"] = hidden
    out = DATA / f"day-{a.date}.json"
    # Written compact, so the file Micky publishes is exactly the size measured above.
    out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if size() > 262_144:
        print(f"WARNING: day doc is {size()} bytes, over the database's 262144-byte limit")
    print(f"{len(items)} items, {len(picks)} picks ({stats['pick_minutes']} min), {len(explore_ids)} new-topic piece(s), {unscored} unscored, {out.stat().st_size // 1024} KB -> {out}")


if __name__ == "__main__":
    main()
